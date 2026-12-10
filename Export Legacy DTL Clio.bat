@echo off
title FirmXOS - Export Legacy DTL Clio Matters
echo.
echo  Reads every Legacy DTL matter from Clio (read-only) and saves an Excel file
echo  in the "exports" folder: all matters + every field, a field summary, and counts by status.
echo.
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
    echo  Run "Run Case Dashboard.bat" once first so the venv exists.
    pause
    exit /b 1
)
"venv\Scripts\python.exe" -m tools.export_clio_matters CLIO_LEGACY_DTL "Legacy DTL"
if %errorlevel%==0 start "" "%~dp0exports"
echo.
pause
