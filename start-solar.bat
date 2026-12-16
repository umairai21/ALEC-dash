@echo off
rem Starts the data collector and the dashboard, each in its own window.
cd /d "%~dp0"
start "Solar collector" cmd /k .venv\Scripts\solar run
start "Solar dashboard" cmd /k .venv\Scripts\streamlit run dashboard\app.py
