from django import template

from myApp.boot import BOOT_ID

register = template.Library()


@register.simple_tag
def zy_boot_id():
    """返回本次 Django 进程的启动标识。"""
    return BOOT_ID
