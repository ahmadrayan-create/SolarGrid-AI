import os
import sys
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.ensemble import RandomForestRegressor
from sklearn.svm import SVR
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

DATA_PATH = os.path.join(BASE_DIR, "data", "multan_solar_dataset.csv")
MODEL_PATH = os.path.join(BASE_DIR, "models", "solar_model.joblib")
METRICS_PATH = os.path.join(BASE_DIR, "models", "model_metrics.json")

FEATURES = ["hour", "season", "temperature_c", "cloud_cover_pct", "humidity_pct"]
TARGET = "solar_output_kw"


def train_and_evaluate():
    if not os.path.exists(DATA_PATH):
        from scripts.generate_datasets import generate_multan_solar_data
        generate_multan_solar_data()

    df = pd.read_csv(DATA_PATH).drop_duplicates().dropna()
    X = df[FEATURES]
    y = df[TARGET]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    preprocessor = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore"), ["season"]),
            ("num", StandardScaler(), ["hour", "temperature_c", "cloud_cover_pct", "humidity_pct"]),
        ]
    )

    rf_pipeline = Pipeline(steps=[
        ("prep", preprocessor),
        ("model", RandomForestRegressor(n_estimators=140, max_depth=14, random_state=42, n_jobs=-1)),
    ])

    svr_pipeline = Pipeline(steps=[
        ("prep", preprocessor),
        ("model", TransformedTargetRegressor(
            regressor=SVR(kernel="rbf", C=10.0, epsilon=0.05),
            transformer=StandardScaler(),
        )),
    ])

    models = {
        "RandomForestRegressor": rf_pipeline,
        "SVR_TargetScaled": svr_pipeline,
    }

    results = {}
    best_name = None
    best_r2 = -999.0
    best_model = None

    for name, pipe in models.items():
        pipe.fit(X_train, y_train)
        preds = pipe.predict(X_test)
        mae = float(mean_absolute_error(y_test, preds))
        rmse = float(np.sqrt(mean_squared_error(y_test, preds)))
        r2 = float(r2_score(y_test, preds))

        results[name] = {
            "mae_kw": round(mae, 3),
            "rmse_kw": round(rmse, 3),
            "r2_score": round(r2, 4),
        }

        if r2 > best_r2:
            best_r2 = r2
            best_name = name
            best_model = pipe

    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    joblib.dump(best_model, MODEL_PATH)

    summary = {
        "selected_model": best_name,
        "dataset_rows": int(len(df)),
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "features": FEATURES,
        "comparison": results,
    }

    with open(METRICS_PATH, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print("Solar ML Model Comparison:")
    for name, m in results.items():
        tag = " <-- SELECTED" if name == best_name else ""
        print(f"  {name:24s} | MAE: {m['mae_kw']:.3f} kW | RMSE: {m['rmse_kw']:.3f} kW | R2: {m['r2_score']:.4f}{tag}")

    return best_model, summary


if __name__ == "__main__":
    train_and_evaluate()
