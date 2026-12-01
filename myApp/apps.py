import os
import sys

from django.apps import AppConfig


class MyappConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "myApp"

    def ready(self):
        """Django 启动时自动拉起 MQTT 客户端，接收 STM32 上传的环境监测数据。"""
        if os.getenv("MQTT_AUTOSTART", "1") == "0":
            return
        # 只在 runserver 下自启，migrate/check 等命令不连 broker
        if "runserver" not in sys.argv:
            return
        # 带自动重载时，父进程（RUN_MAIN 未设置）不连，避免重复订阅
        if "--noreload" not in sys.argv and os.getenv("RUN_MAIN") != "true":
            return
        try:
            from myApp import mqtt_service
            mqtt_service.start_mqtt_client()
        except ImportError as exc:
            print("[MQTT] 未启动（依赖缺失）：%s" % exc, flush=True)
        except Exception as exc:
            print("[MQTT] 启动失败：%s" % exc, flush=True)
