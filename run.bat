@echo off
title VibeTunes — Music Web Player
cd /d "%~dp0"

echo ====================================================
echo  Starting VibeTunes Web Player...
echo  Location: %CD%
echo ====================================================

if not exist "venv\Scripts\python.exe" (
    echo [!] Creating virtual environment...
    python -m venv venv
    venv\Scripts\pip install -r repo\requirements.txt pyDes flask-cors
)

echo Opening http://127.0.0.1:5000 in your browser...
start "" http://127.0.0.1:5000
venv\Scripts\python.exe server.py
pause
