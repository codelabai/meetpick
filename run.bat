@echo off
rem meetpick: start auth server (8031), API (8030) and UI (8501)
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  echo [setup] creating .venv ...
  py -3.11 -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
if not exist eval\report.json .venv\Scripts\python -m eval.run_eval
start "meetpick AUTH" cmd /k ".venv\Scripts\python -m uvicorn app.security.aserver:app --port 8031"
start "meetpick API" cmd /k ".venv\Scripts\python -m uvicorn app.main:app --port 8030"
timeout /t 4 >nul
start "meetpick UI" cmd /k ".venv\Scripts\python -m streamlit run ui\app.py --server.port 8501"
timeout /t 4 >nul
start http://localhost:8501
