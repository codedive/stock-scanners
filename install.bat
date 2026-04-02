@echo off
:: ============================================================
::  Install Python dependencies for Daily Stock Scanner
:: ============================================================

cd /d "%~dp0"

echo Installing required Python packages...
echo.

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

echo.
echo ==========================================
echo  Installation complete!
echo  Run  run_scanner.bat  to start scanning.
echo ==========================================
echo.
pause
