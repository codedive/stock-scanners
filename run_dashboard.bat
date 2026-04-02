@echo off
:: ============================================================
::  Stock Scanner Dashboard — Web UI Launcher
::  Opens automatically at: http://localhost:5000
:: ============================================================

title Stock Scanner Dashboard

cd /d "%~dp0"

echo.
echo  ==========================================
echo   STOCK SCANNER DASHBOARD
echo   http://localhost:5000
echo  ==========================================
echo.
echo  Starting dashboard... (Ctrl+C to stop)
echo.

:: Open browser after a short delay (runs in background)
start "" /b cmd /c "timeout /t 3 /nobreak >nul && start http://localhost:5000"

:: Start the Flask dashboard using the venv Python
.\.venv\Scripts\python.exe dashboard.py

pause
