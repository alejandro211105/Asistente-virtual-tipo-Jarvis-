@echo off
REM Jarvis - Quick start script for Windows

echo ========================================
echo   Jarvis - Voice Assistant
echo ========================================
echo.

REM Check if virtual environment exists
if not exist "venv" (
    echo Creating virtual environment...
    python -m venv venv
    echo.
)

REM Activate virtual environment
call venv\Scripts\activate.bat

REM Install/upgrade dependencies
echo Installing dependencies...
pip install --upgrade pip >nul 2>&1
pip install -r requirements.txt

echo.
echo Starting Jarvis...
echo Wake word: "Jarvis"
echo Press Ctrl+C to stop
echo.

python jarvis.py

echo.
echo Jarvis stopped.
pause