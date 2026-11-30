@echo off
chcp 65001 >nul
echo ========================================
echo 正在启动Django服务器...
echo ========================================
echo.
echo 提示：启动后请查看以下信息：
echo 1. MQTT连接状态
echo 2. 是否有错误信息
echo.
echo 按 Ctrl+C 可以停止服务器
echo ========================================
echo.

cd /d "%~dp0"
python manage.py runserver

pause




