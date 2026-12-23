@echo off
rem One-time setup: creates a private Python environment and installs everything Jarvis needs.
cd /d "%~dp0"
if not exist .venv (
    py -3.12 -m venv .venv || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env copy .env.example .env
echo.
echo Setup done. Next: open the .env file, paste your free API keys, then double-click start_jarvis.bat (or run install_shortcuts.ps1 to start with Windows)
pause
