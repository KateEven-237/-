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
echo 局域网访问（手机 / 另一台电脑，需与本机同一网络）：
echo   移动端 http://本机IP:8000/m/
echo   桌面端 http://本机IP:8000/myApp/login/
echo   本机IP可在命令行执行 ipconfig 查看 IPv4 地址
echo ========================================
echo.

cd /d "%~dp0"
python manage.py runserver 0.0.0.0:8000

pause




