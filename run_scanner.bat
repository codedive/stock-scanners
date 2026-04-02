@echo off
:: ============================================================
::  Daily Stock Scanner — Quick Launcher
::  Double-click this file or use it with Windows Task Scheduler
:: ============================================================

title Daily Stock Scanner

:: Change to the scanner's directory (handles running from any location)
cd /d "%~dp0"

echo.
echo  ==========================================
echo   DAILY STOCK SCANNER
echo   %date%  %time%
echo  ==========================================
echo.

:: Use the Python in PATH (or replace "python" with the full path, e.g. C:\Python312\python.exe)
python scanner.py

echo.
echo  Scan finished at %time%
echo.
pause
