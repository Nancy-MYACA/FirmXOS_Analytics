@echo off
title FirmXOS - Check Legacy Zentory Clio
echo.
echo  Reads Legacy Zentory from Clio (read-only) and writes clio_check_result.txt
echo  (field names, counts and top values - no client names, no keys).
echo.
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
    echo  Run "Run Case Dashboard.bat" once first so the venv exists.
    pause
    exit /b 1
)
"venv\Scripts\python.exe" -m tools.check_clio
echo.
pause
