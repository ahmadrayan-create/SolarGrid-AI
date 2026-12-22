# SolarGrid-AI

SolarGrid-AI is a solar-first campus timetable optimizer and dashboard for Air University Multan. It combines a solar forecast, a constraint-satisfaction scheduler, a genetic optimizer, and a natural-language crisis parser.

## One-command Windows launch

From the project folder, open PowerShell and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

The launcher creates `.venv` if needed, installs the project requirements using that environment's Python, installs Starlette's missing test transport (`httpx` or `httpx2`) only if needed, runs the verification script, and starts Uvicorn. Open **http://127.0.0.1:8000**. Press **Ctrl+C** in the PowerShell window to stop the server.

## Manual setup and run

Python 3.11 is recommended. From the repository root:

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -c "from fastapi.testclient import TestClient"
python tests\test_engine.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

If PowerShell blocks virtual-environment activation, use `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` for that window, or invoke `.venv\Scripts\python.exe` directly instead.

### macOS / Linux

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -c "from fastapi.testclient import TestClient"
python tests/test_engine.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The API's interactive documentation is at **http://127.0.0.1:8000/docs**. The dashboard and API are served by the same process.

## Optional model training

The repository includes a solar model, metrics, and dataset. The app uses the saved scikit-learn model when its runtime dependencies are available; otherwise it uses a dataset-calibrated physics fallback without rewriting model files. To explicitly retrain the ML model and overwrite the saved model and metrics, run:

```sh
python scripts/train_solar_model.py
```

## Crisis parser settings

No API key is required. With no key, crisis messages use the built-in local NLP fallback. To use a hosted parser, create a local `.env` in the repository root and set `GEMINI_API_KEY` or `OPENAI_API_KEY`; optional model names are `GEMINI_MODEL` and `OPENAI_MODEL`. Keep `.env` private and never commit or share its credentials.

## Windows AppLocker and OneDrive notes

- The launcher invokes Python as `python.exe -m pip` and `python.exe -m uvicorn`; it does not call `pip.exe` or `uvicorn.exe` directly. If Windows AppLocker blocks Python itself, use an administrator-approved Python installation/location; do not disable or bypass organizational application controls.
- OneDrive synchronization can lock or delay environment and model files. If setup or startup behaves inconsistently, place the project in a local, non-synced folder (for example, `%USERPROFILE%\Source\SolarGrid-AI`) and run the launcher there.
- If script execution is restricted, use an approved PowerShell process-scoped policy or the manual Python commands permitted by your organization.

## Verification

`tests/test_engine.py` runs the forecast, CSP/genetic optimizer, crisis parser, crisis re-optimization, and FastAPI endpoint checks. The API checks use FastAPI's `TestClient`. If importing `TestClient` reports a missing `httpx` or `httpx2` package, install the package named in that error with `python -m pip install <package>`; the Windows launcher does this check automatically.
