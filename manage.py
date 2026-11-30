#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    """Run administrative tasks."""
    # Windows 默认控制台是 GBK，部分模块会 print "✓"/emoji，编码失败会中断请求
    # （首页 get_decision_advice_data 就因此抛异常，被 views.home 吞掉后整页空白）。
    # 这里把标准输出/错误改为“无法编码就替换”，保证任何 print 都不会打断业务逻辑。
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(errors="replace")
        except Exception:
            pass

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
