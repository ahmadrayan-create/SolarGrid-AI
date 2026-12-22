import os
import json
import logging
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from dotenv import load_dotenv

from app.schemas import OptimizeRequest, CrisisRequest, ForecastRequest
from app.ai.solar_forecaster import SolarForecaster
from app.ai.genetic_optimizer import GeneticScheduler
from app.ai.crisis_agent import parse_crisis_prompt

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE_DIR, ".env"))
logger = logging.getLogger(__name__)

CONFIG_PATH = os.path.join(BASE_DIR, "data", "campus_config.json")
STATIC_DIR = os.path.join(BASE_DIR, "app", "static")

with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CAMPUS_CONFIG = json.load(f)

forecaster = SolarForecaster(max_capacity_kw=CAMPUS_CONFIG["solar_capacity_kw"])

app = FastAPI(
    title="SolarGrid-AI API",
    description="Solar-First Campus & Hostel Power-Aware Timetable Optimizer (CS344 - Air University Multan)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

LAST_SCHEDULE_STATE = {"schedule": None, "energy": None}


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    details = [
        {
            "loc": list(error.get("loc", ())),
            "message": error.get("msg", "Invalid value"),
            "type": error.get("type", "validation_error"),
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "code": "VALIDATION_ERROR",
            "message": "Request validation failed",
            "details": jsonable_encoder(details),
        },
    )


@app.exception_handler(Exception)
async def unexpected_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled request error for %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "code": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected server error occurred",
            "details": {"type": type(exc).__name__},
        },
    )


@app.get("/")
def serve_dashboard():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/config")
def get_campus_config():
    return {
        "campus_name": CAMPUS_CONFIG["campus_name"],
        "solar_capacity_kw": CAMPUS_CONFIG["solar_capacity_kw"],
        "generator_capacity_kw": CAMPUS_CONFIG["generator_capacity_kw"],
        "tariffs": CAMPUS_CONFIG["tariffs"],
        "time_slots": CAMPUS_CONFIG["time_slots"],
        "default_outages": CAMPUS_CONFIG["default_outages"],
        "rooms_count": len(CAMPUS_CONFIG["rooms"]),
        "courses_count": len(CAMPUS_CONFIG["courses"]),
        "rooms": CAMPUS_CONFIG["rooms"],
        "batches": sorted(set(c["batch"] for c in CAMPUS_CONFIG["courses"])),
        "instructors": sorted(set(c["instructor"] for c in CAMPUS_CONFIG["courses"])),
    }


@app.get("/api/model-metrics")
def get_model_metrics():
    return forecaster.get_metrics()


@app.post("/api/forecast-solar")
def forecast_solar(req: ForecastRequest):
    hours = [s["hour"] for s in CAMPUS_CONFIG["time_slots"]]
    curve = forecaster.predict_day_curve(
        season=req.season,
        base_temp_c=req.temperature_c,
        cloud_cover_pct=req.cloud_cover_pct,
        humidity_pct=req.humidity_pct,
        solar_multiplier=req.solar_multiplier,
        hours=hours,
    )
    return {
        "season": req.season,
        "hourly_solar_kw": curve,
        "total_available_kwh": round(sum(curve.values()), 2),
    }


@app.post("/api/optimize")
def optimize_schedule(req: OptimizeRequest):
    hours = [s["hour"] for s in CAMPUS_CONFIG["time_slots"]]
    solar_curve = forecaster.predict_day_curve(
        season=req.season,
        base_temp_c=req.temperature_c,
        cloud_cover_pct=req.cloud_cover_pct,
        humidity_pct=req.humidity_pct,
        solar_multiplier=req.solar_multiplier,
        hours=hours,
    )

    outages = {
        "F1": sorted(set(int(h) for h in req.f1_outages if 8 <= int(h) <= 15)),
        "F2": sorted(set(int(h) for h in req.f2_outages if 8 <= int(h) <= 15)),
    }

    ga = GeneticScheduler(
        config=CAMPUS_CONFIG,
        solar_by_hour=solar_curve,
        outages_by_feeder=outages,
        unavailable_instructors=req.unavailable_instructors,
        population_size=req.population_size,
        generations=req.generations,
        seed=req.seed,
    )
    result = ga.optimize()

    LAST_SCHEDULE_STATE["schedule"] = result["schedule"]
    LAST_SCHEDULE_STATE["energy"] = result["energy_summary"]

    return {
        "weather": {
            "season": req.season,
            "temperature_c": req.temperature_c,
            "cloud_cover_pct": req.cloud_cover_pct,
            "humidity_pct": req.humidity_pct,
            "solar_multiplier": req.solar_multiplier,
        },
        "outages": outages,
        "solar_curve": solar_curve,
        "result": result,
    }


@app.post("/api/simulate-crisis")
def simulate_crisis(req: CrisisRequest):
    base_outages = {
        "F1": sorted(set(int(h) for h in req.f1_outages if 8 <= int(h) <= 15)),
        "F2": sorted(set(int(h) for h in req.f2_outages if 8 <= int(h) <= 15)),
    }
    instructors = sorted(set(c["instructor"] for c in CAMPUS_CONFIG["courses"]))

    parsed = parse_crisis_prompt(req.message, base_outages, instructors)
    eff_cloud = parsed["cloud_cover_override"] if parsed["cloud_cover_override"] is not None else req.cloud_cover_pct
    eff_mult = parsed["solar_multiplier"]
    eff_outages = parsed["outages_override"]
    eff_unavail = parsed["unavailable_instructors"]

    hours = [s["hour"] for s in CAMPUS_CONFIG["time_slots"]]
    solar_curve = forecaster.predict_day_curve(
        season=req.season,
        base_temp_c=req.temperature_c,
        cloud_cover_pct=eff_cloud,
        humidity_pct=req.humidity_pct,
        solar_multiplier=eff_mult,
        hours=hours,
    )

    previous_state = LAST_SCHEDULE_STATE.copy()
    prev_schedule = previous_state.get("schedule") or []
    prev_energy = previous_state.get("energy")

    ga = GeneticScheduler(
        config=CAMPUS_CONFIG,
        solar_by_hour=solar_curve,
        outages_by_feeder=eff_outages,
        unavailable_instructors=eff_unavail,
        population_size=44,
        generations=req.generations,
        seed=req.seed,
    )
    result = ga.optimize()

    shifted_courses = []
    if prev_schedule and isinstance(prev_schedule, list):
        prev_map = {item["course_id"]: item for item in prev_schedule}
        for new_item in result["schedule"]:
            old_item = prev_map.get(new_item["course_id"])
            if old_item and (old_item["hour"] != new_item["hour"] or old_item["room_id"] != new_item["room_id"]):
                shifted_courses.append({
                    "course": f"{new_item['code']} ({new_item['batch']})",
                    "from": f"{old_item['time_label']} @ {old_item['room_id']}",
                    "to": f"{new_item['time_label']} @ {new_item['room_id']}",
                    "new_source": new_item["power_source"],
                })

    LAST_SCHEDULE_STATE["schedule"] = result["schedule"]
    LAST_SCHEDULE_STATE["energy"] = result["energy_summary"]

    return {
        "crisis_parsed": parsed,
        "weather": {
            "season": req.season,
            "temperature_c": req.temperature_c,
            "cloud_cover_pct": eff_cloud,
            "humidity_pct": req.humidity_pct,
            "solar_multiplier": eff_mult,
        },
        "outages": eff_outages,
        "solar_curve": solar_curve,
        "shifted_courses": shifted_courses,
        "previous_cost_pkr": (
            prev_energy.get("total_cost_pkr")
            if isinstance(prev_energy, dict)
            else None
        ),
        "result": result,
    }
