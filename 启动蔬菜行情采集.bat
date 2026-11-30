@echo off
setlocal
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
  echo [ERROR] venv not found. Run this file in the project root.
  pause
  exit /b 1
)

echo ==========================================================
echo   cnhnb vegetable market crawler
echo   Region : 0 = all China, 45084 = Chongqing
echo   Pages  : 375  Delay: 30s per page
echo   Cookie : spider\cnhnb_cookie.txt
echo   Resume : change --start to continue from a page
echo ==========================================================
echo.

"%~dp0venv\Scripts\python.exe" -u spider\cnhnb_hq_collector.py --region 0 --start 1 --pages 375 --delay 30

pause
