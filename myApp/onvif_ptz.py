# ONVIF 云台控制：以 ContinuousMove + Stop 实现单步转动
import base64
import hashlib
import os
import time
import urllib.request

USER = "admin"
PASSWORD = "abc123456"

# 方向 -> (PanTilt x, y)，速度由前端传入，范围 0.1~1.0
VECTORS = {
    "up": (0.0, 1.0),
    "down": (0.0, -1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
}


def _wsse():
    nonce = os.urandom(16)
    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + PASSWORD.encode()).digest()).decode()
    return (
        '<s:Header><Security s:mustUnderstand="1" '
        'xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
        "<UsernameToken><Username>%s</Username>"
        '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">%s</Password>'
        '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">%s</Nonce>'
        '<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">%s</Created>'
        "</UsernameToken></Security></s:Header>" % (USER, digest, base64.b64encode(nonce).decode(), created)
    )


def _call(service_url, body, timeout=6):
    soap = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">'
        + _wsse() + "<s:Body>" + body + "</s:Body></s:Envelope>"
    )
    req = urllib.request.Request(
        service_url, data=soap.encode(), headers={"Content-Type": "application/soap+xml; charset=utf-8"}
    )
    # 摄像头在链路本地网段，必须绕过系统代理
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "ignore")


def _profile_token(service_url):
    xml = _call(service_url, '<GetProfiles xmlns="http://www.onvif.org/ver10/media/wsdl"/>')
    marker = 'token="'
    idx = xml.find(marker)
    if idx < 0:
        return "profile_1"
    start = idx + len(marker)
    return xml[start:xml.find('"', start)]


def move(service_url, direction, speed=0.4, duration=0.45):
    """按方向转动一次并立即停止，返回是否成功。"""
    vector = VECTORS.get(direction)
    if not vector:
        raise ValueError("invalid direction")
    x = vector[0] * speed
    y = vector[1] * speed
    token = _profile_token(service_url)
    try:
        _call(
            service_url,
            '<ContinuousMove xmlns="http://www.onvif.org/ver20/ptz/wsdl">'
            "<ProfileToken>%s</ProfileToken>"
            '<Velocity><PanTilt x="%s" y="%s" xmlns="http://www.onvif.org/ver10/schema"/></Velocity>'
            "</ContinuousMove>" % (token, x, y),
        )
        time.sleep(max(0.1, min(duration, 1.5)))
    finally:
        _call(
            service_url,
            '<Stop xmlns="http://www.onvif.org/ver20/ptz/wsdl">'
            "<ProfileToken>%s</ProfileToken><PanTilt>true</PanTilt><Zoom>true</Zoom></Stop>" % token,
        )
    return True
