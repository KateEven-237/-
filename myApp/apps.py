import os
import sys

from django.apps import AppConfig


class MyappConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "myApp"

    def ready(self):
        if "runserver" not in sys.argv:
            return
        # 自动重载时父进程只做监视，等子进程（RUN_MAIN=true）再启动，避免重复
        is_child = os.environ.get("RUN_MAIN") == "true"
        no_reload = "--noreload" in sys.argv
        if not is_child and not no_reload:
            return

        # 1) 舆情/行情自动采集（AUTO_COLLECT=1 时启用）
        if os.environ.get("AUTO_COLLECT") == "1":
            try:
                from . import auto_collect
                auto_collect.start()
            except Exception as exc:  # 采集失败不能影响 Web 启动
                try:
                    from . import auto_collect as _ac
                    _ac._log("启动自动采集失败: %s" % exc)
                except Exception:
                    pass

        # 2) MQTT 环境监测（STM32 上传），MQTT_AUTOSTART=0 可关闭
        if os.getenv("MQTT_AUTOSTART", "1") != "0":
            try:
                from myApp import mqtt_service
                mqtt_service.start_mqtt_client()
            except ImportError as exc:
                print("[MQTT] 未启动（依赖缺失）：%s" % exc, flush=True)
            except Exception as exc:
                print("[MQTT] 启动失败：%s" % exc, flush=True)

        # 3) 实时通话网关（MOSS-Live WS 代理），MOSS_LIVE_WS_AUTOSTART=0 可关闭
        if os.getenv("MOSS_LIVE_WS_AUTOSTART", "1") != "0":
            try:
                from myApp import live_gateway
                live_gateway.maybe_start()
            except ImportError as exc:
                print("[LiveGateway] 未启动（依赖缺失）：%s" % exc, flush=True)
            except Exception as exc:
                print("[LiveGateway] 启动失败：%s" % exc, flush=True)
