import os
import json
import math
import joblib
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_PATH = os.path.join(BASE_DIR, "models", "solar_model.joblib")
METRICS_PATH = os.path.join(BASE_DIR, "models", "model_metrics.json")


class SolarForecaster:
    def __init__(self, max_capacity_kw=60.0):
        self.max_capacity_kw = max_capacity_kw
        self.model = None
        self.metrics = {}
        self._load_or_train()

    def _load_or_train(self):
        loaded = False
        if os.path.exists(MODEL_PATH) and os.path.exists(METRICS_PATH):
            try:
                self.model = joblib.load(MODEL_PATH)
                with open(METRICS_PATH, "r", encoding="utf-8") as f:
                    self.metrics = json.load(f)
                test_df = pd.DataFrame([{
                    "hour": 12,
                    "season": "Summer",
                    "temperature_c": 38.0,
                    "cloud_cover_pct": 15.0,
                    "humidity_pct": 35.0,
                }])
                _ = self.model.predict(test_df)
                loaded = True
            except Exception:
                loaded = False

        if not loaded:
            from scripts.train_solar_model import train_and_evaluate
            self.model, self.metrics = train_and_evaluate()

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

        rows = []
        for h in hours:
            angle = max(0.0, math.sin(math.pi * (h - 6.0) / 12.0))
            temp_h = round(base_temp_c + (angle - 0.5) * 5.0, 1)
            hum_h = round(max(10.0, min(95.0, humidity_pct - angle * 6.0)), 1)
            rows.append({
                "hour": h,
                "season": season,
                "temperature_c": temp_h,
                "cloud_cover_pct": float(cloud_cover_pct),
                "humidity_pct": hum_h,
            })

        df_in = pd.DataFrame(rows)
        raw_preds = self.model.predict(df_in)

        hourly_kw = {}
        for h, val in zip(hours, raw_preds):
            adjusted = max(0.0, min(self.max_capacity_kw, float(val) * float(solar_multiplier)))
            hourly_kw[int(h)] = round(adjusted, 2)

        return hourly_kw

    def get_metrics(self):
        return self.metrics
