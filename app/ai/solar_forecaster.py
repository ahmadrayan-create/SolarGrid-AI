import csv
import json
import logging
import math
import os
import random


BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_PATH = os.path.join(BASE_DIR, "models", "solar_model.joblib")
METRICS_PATH = os.path.join(BASE_DIR, "models", "model_metrics.json")
DATA_PATH = os.path.join(BASE_DIR, "data", "multan_solar_dataset.csv")

logger = logging.getLogger(__name__)

SEASON_PEAK_FACTORS = {
    "Summer": 1.00,
    "Spring": 0.94,
    "Monsoon": 0.88,
    "Winter": 0.78,
}


def _temperature_derating(temperature_c):
    return 1.0 - 0.004 * max(0.0, temperature_c - 32.0)


def _physics_features(row):
    irradiance = float(row["irradiance_wm2"])
    temperature = float(row["temperature_c"])
    return irradiance * _temperature_derating(temperature)


class SolarForecaster:
    def __init__(self, max_capacity_kw=60.0):
        self.max_capacity_kw = float(max_capacity_kw)
        self.model = None
        self._pandas = None
        self.physics_scale = 0.88 * self.max_capacity_kw / 1000.0
        self.metrics = {}
        self._load_model_or_enable_fallback()

    def _load_model_or_enable_fallback(self):
        try:
            import joblib
            import pandas

            model = joblib.load(MODEL_PATH)
            with open(METRICS_PATH, "r", encoding="utf-8") as metrics_file:
                metrics = json.load(metrics_file)
            if not isinstance(metrics, dict):
                raise ValueError("Solar model metrics must be a JSON object")
            test_frame = pandas.DataFrame([{
                "hour": 12,
                "season": "Summer",
                "temperature_c": 38.0,
                "cloud_cover_pct": 15.0,
                "humidity_pct": 35.0,
            }])
            model.predict(test_frame)
        except Exception as exc:
            logger.warning(
                "Solar ML model unavailable; enabling physics fallback (%s: %s)",
                type(exc).__name__,
                exc,
            )
            self._enable_physics_fallback()
            return

        self.model = model
        self._pandas = pandas
        self.metrics = metrics
        self.metrics["mode"] = "sklearn"

    def _enable_physics_fallback(self):
        rows = []
        try:
            with open(DATA_PATH, "r", encoding="utf-8", newline="") as dataset_file:
                rows = list(csv.DictReader(dataset_file))
        except (OSError, csv.Error) as exc:
            logger.warning(
                "Solar calibration dataset unavailable; using default physics calibration (%s: %s)",
                type(exc).__name__,
                exc,
            )

        valid_rows = []
        for row in rows:
            try:
                feature = _physics_features(row)
                target = float(row["solar_output_kw"])
                if math.isfinite(feature) and math.isfinite(target):
                    valid_rows.append(row)
            except (KeyError, TypeError, ValueError):
                continue
        if len(valid_rows) != len(rows):
            logger.warning(
                "Skipped %s invalid solar calibration rows",
                len(rows) - len(valid_rows),
            )
        rows = valid_rows

        if not rows:
            self.model = None
            self.metrics = {
                "mode": "fallback_physics",
                "selected_model": "FallbackPhysics",
                "dataset_rows": 0,
                "train_rows": 0,
                "test_rows": 0,
                "features": ["hour", "season", "temperature_c", "cloud_cover_pct", "humidity_pct"],
                "comparison": {
                    "FallbackPhysics": {"mae_kw": 0.0, "rmse_kw": 0.0, "r2_score": 0.0}
                },
            }
            return

        indexed_rows = list(enumerate(rows))
        random.Random(42).shuffle(indexed_rows)
        split_index = max(1, int(len(indexed_rows) * 0.8))
        train_rows = [row for _, row in indexed_rows[:split_index]]
        test_rows = [row for _, row in indexed_rows[split_index:]]
        if not test_rows:
            test_rows = train_rows

        train_pairs = [
            (_physics_features(row), float(row["solar_output_kw"]))
            for row in train_rows
        ]
        denominator = sum(feature * feature for feature, _ in train_pairs)
        if denominator > 0:
            self.physics_scale = sum(feature * target for feature, target in train_pairs) / denominator

        targets = [float(row["solar_output_kw"]) for row in test_rows]
        predictions = [self.physics_scale * _physics_features(row) for row in test_rows]
        mean_target = sum(targets) / len(targets)
        squared_error = sum((target - prediction) ** 2 for target, prediction in zip(targets, predictions))
        total_variance = sum((target - mean_target) ** 2 for target in targets)
        mae = sum(abs(target - prediction) for target, prediction in zip(targets, predictions)) / len(targets)
        rmse = math.sqrt(squared_error / len(targets))
        r2 = 1.0 - squared_error / total_variance if total_variance else 0.0

        self.model = None
        self.metrics = {
            "mode": "fallback_physics",
            "selected_model": "FallbackPhysics",
            "dataset_rows": len(rows),
            "train_rows": len(train_rows),
            "test_rows": len(test_rows),
            "features": ["hour", "season", "temperature_c", "cloud_cover_pct", "humidity_pct"],
            "comparison": {
                "FallbackPhysics": {
                    "mae_kw": round(mae, 3),
                    "rmse_kw": round(rmse, 3),
                    "r2_score": round(r2, 4),
                }
            },
        }

    def _predict_physics(self, hour, season, temperature_c, cloud_cover_pct, humidity_pct):
        daylight_angle = max(0.0, math.sin(math.pi * (hour - 6.0) / 12.0))
        season_factor = SEASON_PEAK_FACTORS.get(season, 0.88)
        cloud_attenuation = 1.0 - 0.72 * ((cloud_cover_pct / 100.0) ** 1.35)
        humidity_haze = 1.0 - 0.0012 * max(0.0, humidity_pct - 40.0)
        irradiance = (
            980.0
            * (daylight_angle ** 1.15)
            * season_factor
            * cloud_attenuation
            * humidity_haze
        )
        return (
            self.physics_scale
            * irradiance
            * _temperature_derating(temperature_c)
        )

    def predict_day_curve(
        self,
        season="Summer",
        base_temp_c=38.0,
        cloud_cover_pct=15.0,
        humidity_pct=35.0,
        solar_multiplier=1.0,
        hours=None,
    ):
        if hours is None:
            hours = [8, 9, 10, 11, 12, 13, 14, 15]

        hourly_kw = {}
        if self.model is not None:
            rows = []
            for hour in hours:
                angle = max(0.0, math.sin(math.pi * (hour - 6.0) / 12.0))
                rows.append({
                    "hour": hour,
                    "season": season,
                    "temperature_c": round(base_temp_c + (angle - 0.5) * 5.0, 1),
                    "cloud_cover_pct": float(cloud_cover_pct),
                    "humidity_pct": round(max(10.0, min(95.0, humidity_pct - angle * 6.0)), 1),
                })
            try:
                predictions = self.model.predict(self._pandas.DataFrame(rows))
                for hour, prediction in zip(hours, predictions):
                    adjusted = max(0.0, min(
                        self.max_capacity_kw,
                        float(prediction) * float(solar_multiplier),
                    ))
                    hourly_kw[int(hour)] = round(adjusted, 2)
                return hourly_kw
            except Exception as exc:
                logger.warning(
                    "Solar ML prediction failed; switching to physics fallback (%s: %s)",
                    type(exc).__name__,
                    exc,
                )
                self._enable_physics_fallback()

        for hour in hours:
            angle = max(0.0, math.sin(math.pi * (hour - 6.0) / 12.0))
            temperature = round(base_temp_c + (angle - 0.5) * 5.0, 1)
            humidity = round(max(10.0, min(95.0, humidity_pct - angle * 6.0)), 1)
            prediction = self._predict_physics(
                hour,
                season,
                temperature,
                float(cloud_cover_pct),
                humidity,
            )
            adjusted = max(0.0, min(
                self.max_capacity_kw,
                prediction * float(solar_multiplier),
            ))
            hourly_kw[int(hour)] = round(adjusted, 2)

        return hourly_kw

    def get_metrics(self):
        return self.metrics
