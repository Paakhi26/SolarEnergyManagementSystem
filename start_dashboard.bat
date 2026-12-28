@echo off
cd /d "%~dp0"
if not exist .venv ( py -m venv .venv )
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
REM Optional: set SOLARSURE_ENABLE_CONTROL=1 to allow relay switching from the dashboard
REM set SOLARSURE_ENABLE_CONTROL=1
REM Optional: set SOLARSURE_API_TOKEN=yourSecret   (then put the same value in the firmware)
python backend\app.py
pause
