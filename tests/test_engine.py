import os
import sys
import json

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app.ai.solar_forecaster import SolarForecaster
from app.ai.genetic_optimizer import GeneticScheduler
from app.ai.crisis_agent import parse_crisis_prompt


def run_all_tests():
    with open(os.path.join(BASE_DIR, "data", "campus_config.json"), "r", encoding="utf-8") as f:
        config = json.load(f)

    # 1. Verify ML Solar Forecaster accuracy and prediction curve
    forecaster = SolarForecaster(max_capacity_kw=config["solar_capacity_kw"])
    metrics = forecaster.get_metrics()
    selected = metrics["selected_model"]
    r2 = metrics["comparison"][selected]["r2_score"]
    assert r2 > 0.90, f"Expected R2 > 0.90, got {r2}"

    solar_curve = forecaster.predict_day_curve(season="Summer", base_temp_c=38.0, cloud_cover_pct=15.0, humidity_pct=35.0)
    assert solar_curve[12] > solar_curve[8], "Noon solar output should exceed 8 AM solar output"
    print(f"[PASS] ML Solar Forecaster ({selected}) R2 = {r2:.4f}, 12:00 PM output = {solar_curve[12]} kW")

    # 2. Verify CSP + GA produces zero hard violations and beats static baseline
    ga = GeneticScheduler(
        config=config,
        solar_by_hour=solar_curve,
        outages_by_feeder=config["default_outages"],
        population_size=36,
        generations=80,
        seed=42,
    )
    res = ga.optimize()
    assert res["hard_violations"] == 0, f"Expected 0 CSP violations, got {res['hard_violations']}"
    assert len(res["schedule"]) == len(config["courses"]), "All courses must be scheduled"
    assert res["baseline_comparison"]["optimized_cost_pkr"] <= res["baseline_comparison"]["baseline_cost_pkr"], (
        "GA optimized schedule should not cost more than naive static baseline"
    )
    print(
        f"[PASS] CSP + GA Optimizer: 0 hard clashes | Solar = {res['energy_summary']['solar_utilization_pct']}% | "
        f"Saved PKR {res['baseline_comparison']['cost_saved_pkr']}"
    )

    # 3. Verify Crisis Parser extracts structured constraints cleanly
    instructors = sorted(set(c["instructor"] for c in config["courses"]))
    parsed = parse_crisis_prompt(
        "Dust storm hit Multan, solar dropped by 60% and Feeder 2 tripped from 12 PM to 3 PM",
        config["default_outages"],
        instructors,
    )
    assert parsed["solar_multiplier"] <= 0.5, f"Expected solar_multiplier <= 0.5, got {parsed['solar_multiplier']}"
    assert 12 in parsed["outages_override"]["F2"] and 13 in parsed["outages_override"]["F2"]
    print(f"[PASS] Crisis Parser: {parsed['crisis_title']} | multiplier={parsed['solar_multiplier']} | F2={parsed['outages_override']['F2']}")

    # 4. Verify re-optimization under crisis conditions keeps 0 clashes
    crisis_solar = forecaster.predict_day_curve(
        season="Summer",
        base_temp_c=38.0,
        cloud_cover_pct=parsed["cloud_cover_override"] or 65.0,
        humidity_pct=35.0,
        solar_multiplier=parsed["solar_multiplier"],
    )
    ga_crisis = GeneticScheduler(
        config=config,
        solar_by_hour=crisis_solar,
        outages_by_feeder=parsed["outages_override"],
        unavailable_instructors=parsed["unavailable_instructors"],
        population_size=36,
        generations=70,
        seed=42,
    )
    crisis_res = ga_crisis.optimize()
    assert crisis_res["hard_violations"] == 0, f"Crisis re-optimization had violations: {crisis_res['violation_details']}"
    print(
        f"[PASS] Crisis Re-Optimization: 0 hard clashes | Solar = {crisis_res['energy_summary']['solar_utilization_pct']}% | "
        f"Cost = PKR {crisis_res['energy_summary']['total_cost_pkr']}"
    )
    run_api_integration_tests()
    print("All SolarGrid-AI tests passed successfully.")


def run_api_integration_tests():
    from unittest.mock import patch

    try:
        from fastapi.testclient import TestClient
    except (ImportError, RuntimeError) as exc:
        raise RuntimeError(
            "API integration tests require Starlette's test transport. "
            "Install the package named in the TestClient error (httpx or httpx2) "
            "with: python -m pip install <package>"
        ) from exc

    from app.main import app

    with TestClient(app) as client:
        dashboard = client.get("/")
        assert dashboard.status_code == 200
        assert "text/html" in dashboard.headers["content-type"]
        for asset_path in ("/static/styles.css", "/static/app.js"):
            asset_response = client.get(asset_path)
            assert asset_response.status_code == 200

        config_response = client.get("/api/config")
        assert config_response.status_code == 200
        assert config_response.json()["courses_count"] > 0

        metrics_response = client.get("/api/model-metrics")
        assert metrics_response.status_code == 200
        assert metrics_response.json()["selected_model"]

        forecast_response = client.post("/api/forecast-solar", json={})
        assert forecast_response.status_code == 200
        assert len(forecast_response.json()["hourly_solar_kw"]) == 8

        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}):
            crisis_response = client.post(
                "/api/simulate-crisis",
                json={
                    "message": "Dust storm and Feeder 2 outage from 12 PM to 3 PM",
                    "generations": 20,
                    "seed": 42,
                },
            )
        assert crisis_response.status_code == 200
        assert "crisis_parsed" in crisis_response.json()
        assert crisis_response.json()["previous_cost_pkr"] is None

        optimize_response = client.post(
            "/api/optimize",
            json={"population_size": 16, "generations": 20, "seed": 42},
        )
        assert optimize_response.status_code == 200
        assert len(optimize_response.json()["result"]["schedule"]) == config_response.json()["courses_count"]

        invalid_response = client.post(
            "/api/forecast-solar",
            json={"temperature_c": 100},
        )
        assert invalid_response.status_code == 422
        invalid_body = invalid_response.json()
        assert set(invalid_body) == {"code", "message", "details"}
        assert invalid_body["code"] == "VALIDATION_ERROR"
        assert isinstance(invalid_body["details"], list)

    print("[PASS] FastAPI integration: dashboard, config, metrics, forecast, optimize, crisis, and structured 422")


if __name__ == "__main__":
    run_all_tests()
