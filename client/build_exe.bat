@echo off
rem Builds dist\IncidentClient.exe (Windows app with bundled Qt libraries) with PyInstaller.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Creating virtual environment...
    python -m venv .venv || goto :error
)
call .venv\Scripts\activate.bat
pip install -r requirements.txt pyinstaller || goto :error
pyinstaller --noconfirm --clean --onedir --windowed --distpath dist_fixed --name IncidentClient main.py || goto :error
echo.
echo Done: %~dp0dist_fixed\IncidentClient\IncidentClient.exe
pause
exit /b 0
:error
echo Build failed.
pause
exit /b 1
