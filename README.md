# SolarGrid-AI: Solar-First Campus & Hostel Power-Aware Timetable Optimizer

**Course:** CS344 – Artificial Intelligence (Fall 2026)  
**Institution:** Department of Computer Science, Air University Multan Campus  
**Instructor:** Abdul Qadeer Mudasar  
**Group Members:**
- Ahmad Rayan Qasim (Reg ID: 243557)
- Muzayyab Rehman (Reg ID: 243591)

## Overview
SolarGrid-AI combines four core AI modules from CS344 to schedule university courses and high-wattage computer labs around rooftop solar generation and WAPDA feeder outages:
1. **Supervised ML Regression (Week 14):** Compares `RandomForestRegressor` and target-scaled `SVR` to forecast hourly campus solar kW from Multan weather conditions (`scripts/train_solar_model.py`, `app/ai/solar_forecaster.py`).
2. **Constraint Satisfaction Problem (Week 5):** Backtracking CSP solver with MRV heuristic enforcing zero instructor, batch, or room clashes and respecting feeder power limits (`app/ai/csp_solver.py`).
3. **Genetic Algorithm (Week 8):** Multi-objective GA evolving valid schedules over generations to maximize solar self-consumption and reduce diesel/WAPDA costs (`app/ai/genetic_optimizer.py`).
4. **Generative AI Crisis Parser (Weeks 12–13):** Converts plain-text disruption alerts into structured JSON constraints using Gemini/OpenAI APIs with an automatic local NLP fallback (`app/ai/crisis_agent.py`).

## Quick Start
```bash
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# Install dependencies:
pip install -r requirements.txt
# Train solar regression model:
python scripts/train_solar_model.py
# Run verification suite:
python tests/test_engine.py
# Start the web dashboard & API:
python run.py
```
Open `http://127.0.0.1:8000` in your browser (Swagger API docs at `http://127.0.0.1:8000/docs`).
