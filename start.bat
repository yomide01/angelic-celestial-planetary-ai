@echo off
rem Starts Angelic Celestial Planetary AI (the first time: its setup). If it is already running, its panel opens.
cd /d "%~dp0"
if not exist .venv (
    echo Install it first: Angelic-AI-Setup.exe, or see "From the source" in README.md
    pause
    exit /b 1
)
start "" .venv\Scripts\pythonw.exe -m angelic.hud
