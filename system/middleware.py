# -*- coding: utf-8 -*-
"""公网隧道访问保护。

通过 localhost.run / ngrok 等隧道把站点暴露到公网时，请求的 Host 是公网域名；
硬件控制与后台管理只允许局域网（热点 / 本机）访问，避免公网链接被他人直接操作设备。
"""
import ipaddress

from django.http import HttpResponseForbidden

PROTECTED_PREFIXES = ("/device/", "/admin/")


class PublicTunnelGuardMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(PROTECTED_PREFIXES) and not self._is_local(request):
            return HttpResponseForbidden("该功能仅限局域网访问，请连接本机热点后使用。")
        return self.get_response(request)

    @staticmethod
    def _is_local(request):
        host = request.get_host().split(":")[0].strip("[]").lower()
        if host in ("localhost", "127.0.0.1", "::1"):
            return True
        try:
            return ipaddress.ip_address(host).is_private
        except ValueError:
            return False
