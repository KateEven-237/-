# -*- coding: utf-8 -*-
"""进程启动标识：Django 每次重启都会变化，用于让前端判断是否需要复位奶蛙位置。"""
import time

BOOT_ID = str(int(time.time() * 1000))
