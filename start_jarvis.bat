@echo off
cd /d "%~dp0"
if not exist .venv (
    echo First run setup.bat
    pause
    exit /b 1
)
call .venv\Scripts\activate.bat
python -m jarvis
pause
