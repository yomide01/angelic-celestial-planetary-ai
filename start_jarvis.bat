@echo off
rem Starts AAT Junior. If it is already running, its panel opens.
cd /d "%~dp0"
if not exist .venv (
    echo First run setup.bat
    pause
    exit /b 1
)
start "" .venv\Scripts\pythonw.exe -m jarvis.hud
