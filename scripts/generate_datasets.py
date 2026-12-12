import os
import math
import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(BASE_DIR, "data", "multan_solar_dataset.csv")


def generate_multan_solar_data(n_rows=1800, seed=42):
    rng = np.random.default_rng(seed)

    seasons = ["Summer", "Spring", "Monsoon", "Winter"]
    season_cfg = {
        "Summer":  {"temp": (34, 46), "hum": (18, 42), "cloud": (0, 28),  "peak_factor": 1.00},
        "Spring":  {"temp": (23, 35), "hum": (28, 55), "cloud": (5, 40),  "peak_factor": 0.94},
        "Monsoon": {"temp": (30, 40), "hum": (55, 88), "cloud": (20, 85), "peak_factor": 0.88},
        "Winter":  {"temp": (10, 24), "hum": (38, 75), "cloud": (10, 65), "peak_factor": 0.78},
    }

    rows = []
    capacity_kw = 60.0

    for _ in range(n_rows):
        season = rng.choice(seasons, p=[0.35, 0.20, 0.20, 0.25])
        cfg = season_cfg[season]
        hour = int(rng.integers(7, 18))

        solar_angle = max(0.0, math.sin(math.pi * (hour - 6.0) / 12.0))
        base_temp = rng.uniform(*cfg["temp"])
        temp_c = round(base_temp + (solar_angle - 0.5) * 6.0, 1)
        humidity_pct = round(np.clip(rng.uniform(*cfg["hum"]) - solar_angle * 8.0, 10, 95), 1)
        cloud_cover_pct = round(rng.uniform(*cfg["cloud"]), 1)

        cloud_attenuation = 1.0 - 0.72 * ((cloud_cover_pct / 100.0) ** 1.35)
        humidity_haze = 1.0 - 0.0012 * max(0.0, humidity_pct - 40.0)
        irradiance = max(0.0, 980.0 * (solar_angle ** 1.15) * cfg["peak_factor"] * cloud_attenuation * humidity_haze)
        irradiance = round(max(0.0, irradiance + rng.normal(0, 18)), 1)

        temp_derating = 1.0 - 0.004 * max(0.0, temp_c - 32.0)
        inverter_eff = 0.88

        solar_kw = capacity_kw * (irradiance / 1000.0) * temp_derating * inverter_eff
        solar_kw += rng.normal(0, 0.85)
        solar_kw = round(float(np.clip(solar_kw, 0.0, capacity_kw)), 2)

        rows.append({
            "hour": hour,
            "season": season,
            "temperature_c": temp_c,
            "cloud_cover_pct": cloud_cover_pct,
            "humidity_pct": humidity_pct,
            "irradiance_wm2": irradiance,
            "solar_output_kw": solar_kw,
        })

    df = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(DATA_PATH), exist_ok=True)
    df.to_csv(DATA_PATH, index=False)
    print(f"Saved {len(df)} rows to {DATA_PATH}")
    return df


if __name__ == "__main__":
    generate_multan_solar_data()
