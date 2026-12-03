@echo off
setlocal
title ZhiYun Smart Agriculture System
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
rem 启动后自动采集一轮，并在运行期间自动检测源站更新（0/未设置 = 关闭）
set "AUTO_COLLECT=1"
cd /d "%~dp0"

if not exist "manage.py" (
  echo [ERROR] manage.py not found in: %CD%
  echo Please put this file in the project root folder.
  pause
  exit /b 1
)

rem Prefer the bundled virtualenv, then fall back to system Python
set "PY_EXE=%~dp0venv\Scripts\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"

if not defined MYSQL_PASSWORD set "MYSQL_PASSWORD=zxcvbnm157"

echo ========================================================
echo   ZhiYun Smart Agriculture Analysis System
echo ========================================================
echo   Local URL : http://127.0.0.1:8000/
echo   Also try  : http://localhost:8000/
echo   Stop      : press Ctrl+C or close this window
echo ========================================================
echo.
echo Starting web server, please wait...
echo.

"%PY_EXE%" manage.py runserver 0.0.0.0:8000

echo.
echo Server stopped.
pause
exit /b 0
