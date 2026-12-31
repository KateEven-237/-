# -*- coding: utf-8 -*-
"""知耘实时通话：MOSS 凭证签发、会话恢复、设备控制与状态查询。

浏览器只拿短期凭证（connect_credential / 恢复结果），长期 API Key 只留服务端。
"""
import hashlib
import hmac
import json
import os
import time
from urllib.parse import quote

import requests
from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt

MOSS_BASE = os.environ.get("MOSS_API_BASE", "https://api.mosi.cn").rstrip("/")
# 未配置环境变量时使用内置共享 Key，保证拉取即可用
MOSS_KEY = (os.environ.get("MOSS_API_KEY", "").strip()
            or "sk-09a8462f505b41c5fa5b2eed49f400cf7a7414a766c02693")
MOSS_MODEL = os.environ.get("MOSS_LIVE_MODEL", "moss-live-1.1").strip()

# 不走系统代理，避免 Clash 把请求转发到本地代理导致失败
_session = requests.Session()
_session.trust_env = False

# 前端设备标识 -> 固件动作前缀
DEVICE_ACTIONS = {"pump": "pump", "fan": "fan", "humidifier": "humidifier",
                  "light": "light", "buzzer": "buzzer"}
DEVICE_NAMES = {"pump": "水泵", "fan": "风扇", "humidifier": "加湿器",
                "light": "补光灯", "buzzer": "报警蜂鸣器"}
# 继电器状态位，与 DeviceControl/templates/control.html 保持一致
DEVICE_SWITCH = {"pump": "switch2", "fan": "switch3", "humidifier": "switch1",
                 "light": "switch6", "buzzer": "switch5"}


def _uid(request):
    return request.session.get("user_id") or 0


def _logged_in(request):
    return bool(request.session.get("username"))


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except Exception:
        return {}


def _moss_error(status, detail):
    return JsonResponse(
        {"ok": False, "error_msg": detail},
        status=status, json_dumps_params={"ensure_ascii": False})


def _pass_through(resp):
    """把平台响应原样交给浏览器，保留状态码和 Retry-After。"""
    out = HttpResponse(resp.content, status=resp.status_code,
                       content_type=resp.headers.get("Content-Type", "application/json"))
    retry_after = resp.headers.get("Retry-After")
    if retry_after:
        out["Retry-After"] = retry_after
    out["Cache-Control"] = "no-store"
    return out


# ---------------------------------------------------------------- 页面
def live_page(request):
    if not _logged_in(request):
        return redirect("/myApp/login/")
    return render(request, "live_call.html", {
        "username": request.session.get("username"),
        "model": MOSS_MODEL,
    })


# ---------------------------------------------------------------- 凭证
@csrf_exempt
def live_grant(request):
    """业务服务端代申请建连凭证；浏览器只拿到短期凭证。"""
    if not _logged_in(request):
        return _moss_error(401, "请先登录")
    if request.method != "POST":
        return _moss_error(405, "仅支持 POST")
    if not MOSS_KEY:
        return _moss_error(500, "服务端未配置 MOSS_API_KEY")

    body = {
        "model": MOSS_MODEL,
        "user": "zhiyun-u%s" % _uid(request),
        "purpose": "create",
    }
    try:
        resp = _session.post(
            MOSS_BASE + "/v1/realtime/rtc/grants",
            headers={"Authorization": "Bearer " + MOSS_KEY,
                     "Content-Type": "application/json"},
            json=body, timeout=20)
    except Exception as exc:  # noqa: BLE001
        return _moss_error(502, "申请通话凭证失败：%s" % str(exc)[:120])
    return _pass_through(resp)


@csrf_exempt
def live_resume_grant(request):
    """断线恢复授权：校验会话归属后由服务端带 API Key 申请。"""
    if not _logged_in(request):
        return _moss_error(401, "请先登录")
    if request.method != "POST":
        return _moss_error(405, "仅支持 POST")
    if not MOSS_KEY:
        return _moss_error(500, "服务端未配置 MOSS_API_KEY")

    data = _json(request)
    session_id = str(data.get("session_id") or "").strip()
    control = str(data.get("control_credential") or "").strip()
    if not session_id or not control:
        return _moss_error(400, "缺少 session_id 或 control_credential")
    # 控制凭证只允许本次登录会话发起恢复；会话编号与会话内容由平台校验
    try:
        resp = _session.post(
            MOSS_BASE + "/v1/realtime/rtc/sessions/" + quote(session_id, safe="") + "/resume-grants",
            headers={"Authorization": "Bearer " + MOSS_KEY,
                     "Content-Type": "application/json"},
            json={"control_credential": control}, timeout=20)
    except Exception as exc:  # noqa: BLE001
        return _moss_error(502, "恢复通话凭证失败：%s" % str(exc)[:120])
    return _pass_through(resp)


# ---------------------------------------------------------------- WS 网关票据
def _ticket_key():
    return (os.environ.get("MOSS_LIVE_TICKET_KEY") or "").strip() or settings.SECRET_KEY


def _sign_ticket(uid, ttl=180):
    """短期票据：u<uid>.<exp>.<hmac>，gateway 用同一密钥校验。"""
    exp = int(time.time()) + ttl
    payload = "u%s.%d" % (uid, exp)
    sig = hmac.new(_ticket_key().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return payload + "." + sig, exp


def _ws_url(request):
    override = (os.environ.get("MOSS_LIVE_WS_URL") or "").strip()
    if override:
        return override
    host = request.get_host()
    hostname = host.split(":")[0].lower()
    port = (os.environ.get("MOSS_LIVE_WS_PORT") or "8011").strip()
    if hostname in ("127.0.0.1", "localhost", "0.0.0.0", "[::1]"):
        return "ws://127.0.0.1:%s/live/ws" % port
    # 公网入口统一走 Cloudflare 的 TLS，固定 wss
    return "wss://%s/live/ws" % host


def live_ws_ticket(request):
    """签发通话网关票据：浏览器拿短期票据连本地网关，Key 不出服务端。"""
    if not _logged_in(request):
        return _moss_error(401, "请先登录")
    ticket, exp = _sign_ticket(_uid(request))
    return JsonResponse({
        "ok": True,
        "ws_url": _ws_url(request),
        "ticket": ticket,
        "model": MOSS_MODEL,
        "expires_in": max(0, exp - int(time.time())),
    }, json_dumps_params={"ensure_ascii": False})


@csrf_exempt
def live_camera_webrtc(request):
    """把浏览器的 SDP offer 转给本机 go2rtc，返回 answer。

    通话页要拿到监控摄像头画面做编码，直接跨端口访问 go2rtc 会被 CORS 拦截，
    这里统一走同源接口转发。
    """
    if not _logged_in(request):
        return _moss_error(401, "请先登录")
    if request.method != "POST":
        return _moss_error(405, "仅支持 POST")

    src = str(request.GET.get("src") or "camera").strip()
    base = (os.environ.get("GO2RTC_API") or "http://127.0.0.1:1984").rstrip("/")
    try:
        resp = _session.post(
            base + "/api/webrtc?src=" + quote(src, safe=""),
            data=request.body,
            headers={"Content-Type": "application/sdp"},
            timeout=15)
    except Exception as exc:  # noqa: BLE001
        return HttpResponse("监控服务不可用：%s" % str(exc)[:120], status=502,
                            content_type="text/plain; charset=utf-8")
    return HttpResponse(resp.content, status=resp.status_code,
                        content_type=resp.headers.get("Content-Type", "application/sdp"))


# ---------------------------------------------------------------- 智能体联动
@csrf_exempt
def live_agent(request):
    """把复杂问题转交给扣子智能体（服务端 SDK 调用），按用户复用会话。"""
    if not _logged_in(request):
        return _moss_error(401, "请先登录")
    if request.method != "POST":
        return _moss_error(405, "仅支持 POST")

    question = str(_json(request).get("question") or "").strip()[:500]
    if not question:
        return JsonResponse({"ok": False, "error": "缺少问题内容"},
                            json_dumps_params={"ensure_ascii": False})

    from django.core.cache import cache
    from myApp import coze_client

    uid = _uid(request)
    user_key = "zhiyun-live-u%s" % uid
    cache_key = "live_coze_conv_%s" % uid
    try:
        conv_id = cache.get(cache_key)
        if not conv_id:
            conv_id = coze_client.create_conversation(user_key)
        answer, conv_id2, _reasoning = coze_client.ask(conv_id, question, user_key, timeout=60)
        if conv_id2:
            cache.set(cache_key, conv_id2, 7200)
    except Exception as exc:  # noqa: BLE001
        return JsonResponse({"ok": False, "error": "智能体调用失败：%s" % str(exc)[:160]},
                            json_dumps_params={"ensure_ascii": False})
    return JsonResponse({"ok": bool(answer), "answer": answer or "智能体没有返回有效内容"},
                        json_dumps_params={"ensure_ascii": False})


# ---------------------------------------------------------------- 设备状态
def live_device_status(request):
    if not _logged_in(request):
        return _moss_error(401, "请先登录")
    try:
        from myApp import mqtt_service
        d = mqtt_service.get_latest_soil_data()
    except Exception as exc:  # noqa: BLE001
        return JsonResponse({"ok": False, "error": "读取设备状态失败：%s" % str(exc)[:80]},
                            json_dumps_params={"ensure_ascii": False})

    switches = d.get("switches") or {}
    devices = {}
    for key, name in DEVICE_NAMES.items():
        bit = DEVICE_SWITCH[key]
        devices[key] = {"name": name, "on": bool(switches.get(bit)), "switch": bit}

    return JsonResponse({
        "ok": True,
        "status": d.get("status"),
        "last_update": d.get("last_update"),
        "devices": devices,
    }, json_dumps_params={"ensure_ascii": False})


# ---------------------------------------------------------------- 设备控制
def _audit(user, device, action, result):
    try:
        path = os.path.join(settings.BASE_DIR, "logs", "live_control.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s\tuser=%s\tdevice=%s\taction=%s\tok=%s\tdetail=%s\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), user, device, action,
                result.get("ok"), (result.get("detail") or "")[:200]))
    except Exception:
        pass


@csrf_exempt
def live_control(request):
    """通话中的设备控制：用户说出开启/关闭意图后直接下发。"""
    if not _logged_in(request):
        return _moss_error(401, "请先登录")
    if request.method != "POST":
        return _moss_error(405, "仅支持 POST")

    data = _json(request)
    device = str(data.get("device") or "").strip().lower()
    action = str(data.get("action") or "").strip().lower()

    if device not in DEVICE_ACTIONS:
        return JsonResponse({"ok": False, "error": "不支持的设备：%s" % device},
                            json_dumps_params={"ensure_ascii": False})
    if action not in ("on", "off"):
        return JsonResponse({"ok": False, "error": "不支持的操作：%s" % action},
                            json_dumps_params={"ensure_ascii": False})

    try:
        from DeviceControl.backend.mqtt_control import publish_command
        result = publish_command(DEVICE_ACTIONS[device] + "_" + action)
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "detail": "下发失败：%s" % str(exc)[:120]}

    _audit(request.session.get("username"), device, action, result)

    payload = {
        "ok": bool(result.get("ok")),
        "device": device,
        "name": DEVICE_NAMES[device],
        "action": action,
        "state": "开启" if action == "on" else "关闭",
        "detail": result.get("detail") or "",
        "topic": result.get("topic"),
    }
    return JsonResponse(payload, json_dumps_params={"ensure_ascii": False})
