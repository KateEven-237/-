import os
import sys

from django.apps import AppConfig


class MyappConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "myApp"

    def ready(self):
        """按需启动后台自动采集（AUTO_COLLECT=1 且当前是 runserver）。"""
        if os.environ.get("AUTO_COLLECT") != "1":
            return
        if "runserver" not in sys.argv:
            return
        # runserver 自动重载时，父进程只做监视；等子进程（RUN_MAIN=true）再启动，
        # 否则会启动两份采集线程。用 --noreload 时没有子进程，直接启动。
        if os.environ.get("RUN_MAIN") != "true" and "--noreload" not in sys.argv:
            return
        try:
            from . import auto_collect
            auto_collect.start()
        except Exception as exc:  # 采集失败不能影响 Web 启动
            try:
                from . import auto_collect as _ac
                _ac._log("启动自动采集失败: %s" % exc)
            except Exception:
                pass
