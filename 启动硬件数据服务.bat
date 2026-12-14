@echo off
chcp 65001 >nul
echo ========================================
echo 启动硬件数据服务
echo ========================================
echo.

echo [1/2] 启动Django服务器（单进程，无自动重载）...
REM 硬件主题已在固件固定为 sub131562（FIXED_TOPIC_SUFFIX），服务端默认精确匹配该主题
REM 如需改用其他主题，两边必须同时修改：固件宏 + 环境变量 MQTT_ALLOWED_TOPICS
REM 如需静默控制台输出，设置 MQTT_SILENT=1
start "Django服务器" cmd /k "set MQTT_SILENT=1 && python manage.py runserver 0.0.0.0:8000 --noreload"
timeout /t 3 /nobreak >nul

echo [2/2] MQTT数据接收服务已由Django自动启动...
echo      (无需单独启动，已在Django启动时自动初始化)

echo.
echo ========================================
echo 服务启动完成！
echo ========================================
echo.
echo 已启动两个服务窗口：
echo   - Django服务器（端口8000）
echo   - MQTT数据更新服务
echo.
echo 请保持这两个窗口运行，不要关闭。
echo.
pause

