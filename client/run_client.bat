@echo off
rem Starts the incident management client (creates venv and installs dependencies on first run).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Creating virtual environment...
    python -m venv .venv || goto :error
)
call .venv\Scripts\activate.bat
python -c "import PySide6, psycopg" 2>nul || (
    echo Installing dependencies...
    pip install -r requirements.txt || goto :error
)
python main.py
if errorlevel 1 pause
exit /b 0
:error
echo Failed to prepare the environment.
pause
exit /b 1
