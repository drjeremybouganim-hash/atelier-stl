@echo off
cd /d "%~dp0"
if not exist .venv ( python -m venv .venv && .venv\Scripts\pip install -r requirements.txt )
start "" http://localhost:8765
.venv\Scripts\python -m uvicorn server:app --app-dir app --port 8765
