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
    print("All SolarGrid-AI tests passed successfully.")


if __name__ == "__main__":
    run_all_tests()
