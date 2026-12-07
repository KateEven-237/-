@echo off
setlocal
chcp 65001 >nul
title ZhiYun Tunnel

set "CLOUDFLARED=%LOCALAPPDATA%\cloudflared\cloudflared.exe"
set "PROJECT_DIR=%~dp0"
set "LOG_DIR=%PROJECT_DIR%logs"

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%" >nul 2>nul

echo ========================================
echo   知耘 · 公网隧道启动
echo ========================================

if not exist "%CLOUDFLARED%" (
  echo [ERROR] 未找到 cloudflared：%CLOUDFLARED%
  echo         请先安装 cloudflared，或修改本脚本里的路径。
  ping -n 9 127.0.0.1 >nul
  exit /b 1
)

rem ---- 1. 已在运行则不重复启动 ----
tasklist /FI "IMAGENAME eq cloudflared.exe" 2>nul | find /I "cloudflared.exe" >nul
if not errorlevel 1 (
  echo [INFO] 隧道已在运行，无需重复启动。
  echo        地址：https://soil.our-zyzn.asia
  ping -n 4 127.0.0.1 >nul
  exit /b 0
)

rem ---- 2. 检查 Django 是否在监听 8000 ----
netstat -ano | findstr /C:":8000" | findstr /C:"LISTENING" >nul
if errorlevel 1 (
  echo [WARN] 8000 端口未监听，Django 可能还没启动。
  echo        隧道仍会启动，但公网访问会返回 502。
  echo.
)

rem ---- 3. 启动隧道（最小化窗口，保持后台运行）----
echo [1/2] 正在启动 cloudflared ...
start "Cloudflare Tunnel" /min "%CLOUDFLARED%" tunnel --logfile "%LOG_DIR%\cloudflared.log" run

rem ---- 4. 等待连接并自检 ----
echo [2/2] 等待连接建立 ...
ping -n 7 127.0.0.1 >nul
echo.
echo 正在验证：https://soil.our-zyzn.asia/myApp/api/soil-data/
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-WebRequest -Uri 'https://soil.our-zyzn.asia/myApp/api/soil-data/' -UseBasicParsing -TimeoutSec 15; Write-Host ('[OK] HTTP ' + $r.StatusCode); Write-Host $r.Content } catch { Write-Host ('[FAIL] ' + $_.Exception.Message); Write-Host '请查看 logs\cloudflared.log' }"

echo.
echo ----------------------------------------
echo 隧道窗口已最小化，关闭该窗口即停止隧道。
echo 日志：%LOG_DIR%\cloudflared.log
echo ----------------------------------------
ping -n 9 127.0.0.1 >nul
exit /b 0
