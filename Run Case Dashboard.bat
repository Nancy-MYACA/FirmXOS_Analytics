@echo off
title FirmXOS - Case Dashboard
echo.
echo  ==================================================
echo   FirmXOS - Case Dashboard (reads GHL, never writes)
echo  ==================================================
echo.
cd /d "%~dp0"

if not exist ".env" (
    echo  ERROR: .env is missing. Copy .env.example to .env and fill in the GHL keys.
    pause
    exit /b 1
)

if not exist "venv\Scripts\python.exe" (
    echo  First run: creating the virtual environment...
    py -3 -m venv venv 2>nul || python -m venv venv
    if errorlevel 1 (
        echo  ERROR: could not create the virtual environment. Is Python installed?
        pause
        exit /b 1
    )
)

echo  Installing / checking requirements...
"venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
    echo  ERROR: pip install failed - check the output above.
    pause
    exit /b 1
)

echo.
echo  Starting on http://127.0.0.1:5050  (close this window to stop)
echo  The first page load reads every firm from GHL and can take up to a minute.
echo.
start "" /min cmd /c "timeout /t 3 >nul & start http://127.0.0.1:5050"
"venv\Scripts\python.exe" app.py
pause
