# -*- coding: utf-8 -*-
"""启动公网隧道（供扣子访问本机 Django）。

用法：
    powershell -ExecutionPolicy Bypass -File tools\start_tunnel.ps1
    powershell -ExecutionPolicy Bypass -File tools\start_tunnel.ps1 -Port 8000

前提：本机 Django 已在运行（python manage.py runserver 0.0.0.0:8000）
"""
param(
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

# 1. 找到 cloudflared
$candidates = @(
    (Join-Path $env:TEMP "cloudflared.exe"),
    (Join-Path $PSScriptRoot "..\tools\bin\cloudflared.exe"),
    "$env:ProgramFiles\cloudflared\cloudflared.exe",
    "$env:LOCALAPPDATA\Microsoft\WinGet\Links\cloudflared.exe"
)
$exe = $null
foreach ($c in $candidates) {
    if (Test-Path $c) { $exe = (Resolve-Path $c).Path; break }
}
if (-not $exe) {
    $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($cmd) { $exe = $cmd.Source }
}
if (-not $exe) {
    Write-Host "[错误] 没找到 cloudflared.exe" -ForegroundColor Red
    Write-Host "请先安装：winget install --id Cloudflare.cloudflared" -ForegroundColor Yellow
    Write-Host "或把 cloudflared.exe 放到 tools\bin\ 目录下" -ForegroundColor Yellow
    exit 1
}

# 2. 检查端口
$listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $listening) {
    Write-Host "[警告] 本机 $Port 端口没有服务在监听" -ForegroundColor Yellow
    Write-Host "请先在另一个窗口启动：python manage.py runserver 0.0.0.0:$Port" -ForegroundColor Yellow
}

Write-Host ""
Write-Host " 知耘2.0 公网隧道" -ForegroundColor Green
Write-Host " 本地服务: http://127.0.0.1:$Port" -ForegroundColor Gray
Write-Host " 正在连接 Cloudflare，几秒后会给一个 https 地址…" -ForegroundColor Gray
Write-Host " 复制那个 https://xxxx.trycloudflare.com 填到扣子插件的 SERVER_URL" -ForegroundColor Gray
Write-Host " 按 Ctrl+C 断开隧道" -ForegroundColor Gray
Write-Host ""

# 3. 启动隧道
& $exe tunnel --url "http://127.0.0.1:$Port" --no-autoupdate
