@echo off
setlocal
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
  echo [ERROR] venv not found. Please run this file in the project root.
  pause
  exit /b 1
)

echo ========================================================
echo   Realtime collector - cnhnb vegetable supply
echo   Interval : 120 seconds
echo   Pages    : 3 per cycle (60 items)
echo   Stop     : press Ctrl+C
echo ========================================================
echo.

"%~dp0venv\Scripts\python.exe" -u spider\realtime_collector.py --interval 120 --pages 3

pause
