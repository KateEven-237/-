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

set "PY_CMD=py -3.8"
%PY_CMD% -c "import django" >nul 2>nul
if errorlevel 1 set "PY_CMD=python"
%PY_CMD% -c "import django" >nul 2>nul
if errorlevel 1 (
  echo [ERROR] No usable Python with Django found.
  echo Install Python 3.8 and run: py -3.8 -m pip install django mysqlclient pandas numpy Pillow wordcloud pyhive thrift
  pause
  exit /b 1
)

if not defined MYSQL_PASSWORD set "MYSQL_PASSWORD=123456"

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

rem 实时通话网关会随 Django 自动启动（myApp/apps.py），无需单独运行
%PY_CMD% manage.py runserver 0.0.0.0:8000

echo.
echo Server stopped.
pause
exit /b 0
