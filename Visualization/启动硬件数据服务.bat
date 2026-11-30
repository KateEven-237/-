@echo off
chcp 65001 >nul
echo ========================================
echo 启动硬件数据服务
echo ========================================
echo.

echo [1/2] 启动Django服务器（单进程，无自动重载）...
REM 如需修改订阅的硬件主题，可设置环境变�?MQTT_ALLOWED_TOPICS，例如：
REM set MQTT_ALLOWED_TOPICS=sub555554
REM 如需静默控制台输出，设置 MQTT_SILENT=1
start "Django服务�? cmd /k "set MQTT_ALLOWED_TOPICS=sub555554 && set MQTT_SILENT=1 && python manage.py runserver 0.0.0.0:8000 --noreload"
timeout /t 3 /nobreak >nul

echo [2/2] MQTT数据接收服务已由Django自动启动...
echo      (无需单独启动，已在Django启动时自动初始化)

echo.
echo ========================================
echo 服务启动完成�?echo ========================================
echo.
echo 已启动两个服务窗口：
echo   - Django服务器（端口8000�?echo   - MQTT数据更新服务
echo.
echo 请保持这两个窗口运行，不要关闭�?echo.
pause

