@echo off
setlocal
title ZhiYun Smart Agriculture System
cd /d "%~dp0"

if not exist "manage.py" (
  echo [ERROR] manage.py not found in: %CD%
  echo Please put this file in the project root folder.
  pause
  exit /b 1
)

set "PY_EXE=C:\Users\23729\AppData\Local\Programs\Python\Python38\python.exe"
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
