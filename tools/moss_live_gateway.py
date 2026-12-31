# -*- coding: utf-8 -*-
"""独立启动 MOSS 实时通话网关（Django 启动时也会自动带起，一般无需单独运行）。

    py -3.8 tools/moss_live_gateway.py
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from myApp.live_gateway import main  # noqa: E402

if __name__ == "__main__":
    main()
