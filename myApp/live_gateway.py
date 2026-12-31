# -*- coding: utf-8 -*-
"""MOSS-Live WebSocket 网关（方案 B）。

浏览器原生 WebSocket 不能设置 Authorization 头，而 API Key 只能留在服务端，
所以由本模块代持 Key：浏览器连本地网关，网关连 MOSS，文本与二进制帧原样双向转发。

两种启动方式：
    1) 随 Django 一起启动：apps.ready() 里调用 maybe_start()，只对 runserver 生效；
    2) 独立进程：python tools/moss_live_gateway.py

    ws://127.0.0.1:8011/live/ws?ticket=<Django签发的短期票据>
        -> wss://api.mosi.cn/v1/realtime?model=moss-live-1.1&user=zhiyun-u<uid>

票据格式：u<uid>.<exp>.<hmac_sha256_hex>，密钥取 MOSS_LIVE_TICKET_KEY，
未配置时回落到 DJANGO_SECRET_KEY（与 Django settings.SECRET_KEY 一致）。
"""
import asyncio
import hashlib
import hmac
import os
import socket
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import websockets

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"
LOG_PATH = BASE_DIR / "logs" / "moss_live_gateway.log"


def _load_env():
    if not ENV_PATH.exists():
        return
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()

# 未配置环境变量时使用内置共享 Key，保证拉取即可用
API_KEY = (os.environ.get("MOSS_API_KEY", "").strip()
           or "sk-09a8462f505b41c5fa5b2eed49f400cf7a7414a766c02693")
API_BASE = os.environ.get("MOSS_API_BASE", "https://api.mosi.cn").rstrip("/")
DEFAULT_MODEL = os.environ.get("MOSS_LIVE_MODEL", "moss-live-1.1").strip()
TICKET_KEY = (os.environ.get("MOSS_LIVE_TICKET_KEY", "").strip()
              or os.environ.get("DJANGO_SECRET_KEY", "").strip()
              or "django-insecure-local-development-only")
WS_HOST = os.environ.get("MOSS_LIVE_WS_HOST", "127.0.0.1").strip()
WS_PORT = int(os.environ.get("MOSS_LIVE_WS_PORT", "8011"))


def log(message):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), message)
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


def upstream_url(model, uid):
    base = API_BASE.replace("https://", "wss://").replace("http://", "ws://")
    return "%s/v1/realtime?model=%s&user=%s" % (
        base, quote(model, safe=""), quote("zhiyun-u%s" % uid, safe=""))


def parse_ticket(ticket):
    """校验票据，返回 uid；失败返回 None。"""
    try:
        payload, sig = ticket.rsplit(".", 1)
        expect = hmac.new(TICKET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expect, sig):
            return None
        uid_part, exp_part = payload.rsplit(".", 1)
        if int(exp_part) < int(time.time()):
            return None
        return uid_part[1:]
    except Exception:
        return None


async def pump_client_to_upstream(client, upstream):
    try:
        async for message in client:
            await upstream.send(message)
    except websockets.ConnectionClosed:
        pass


async def pump_upstream_to_client(client, upstream):
    try:
        async for message in upstream:
            await client.send(message)
    except websockets.ConnectionClosed:
        pass


async def handler(client, path):
    query = parse_qs(urlparse(path).query or "")
    ticket = (query.get("ticket") or [""])[0]
    uid = parse_ticket(ticket)
    if uid is None:
        log("拒绝连接：票据无效或已过期")
        await client.close(1008, "invalid ticket")
        return
    if not API_KEY:
        log("拒绝连接：服务端未配置 MOSS_API_KEY")
        await client.close(1011, "server missing MOSS_API_KEY")
        return

    model = (query.get("model") or [DEFAULT_MODEL])[0]
    url = upstream_url(model, uid)
    log("用户 %s 建立通话连接 model=%s" % (uid, model))

    try:
        upstream = await websockets.connect(
            url,
            extra_headers={"Authorization": "Bearer " + API_KEY},
            max_size=None,
            ping_interval=20,
            ping_timeout=20,
            close_timeout=5,
        )
    except Exception as exc:  # noqa: BLE001
        raw = str(exc)
        if "402" in raw:
            detail = "MOSS 账户额度不足，请到 platform.moss.cn 充值或更换 API Key"
        elif "401" in raw or "403" in raw:
            detail = "MOSS API Key 无效或权限不足"
        else:
            detail = raw[:100]
        log("连接上游失败：%s" % raw[:160])
        await client.close(1011, detail)
        return

    tasks = [
        asyncio.ensure_future(pump_client_to_upstream(client, upstream)),
        asyncio.ensure_future(pump_upstream_to_client(client, upstream)),
    ]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        try:
            await upstream.close()
        except Exception:
            pass
        try:
            await client.close()
        except Exception:
            pass
        log("用户 %s 通话连接结束" % uid)


async def _serve(host, port):
    if not API_KEY:
        log("未配置 MOSS_API_KEY，网关仅监听不转发")
    async with websockets.serve(
        handler, host, port,
        max_size=None,
        max_queue=64,
        ping_interval=20,
        ping_timeout=20,
    ):
        log("MOSS 实时通话网关已启动：ws://%s:%s/live/ws" % (host, port))
        await asyncio.Future()


def port_open(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex((host, port)) == 0


def _run_loop(host, port):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(_serve(host, port))
    except OSError as exc:
        log("网关启动失败（端口 %s 可能已被占用）：%s" % (port, exc))
    except Exception as exc:  # noqa: BLE001
        log("网关运行异常：%s" % exc)


def maybe_start(host=None, port=None):
    """随 Django 启动：端口已被占用就跳过，避免重复监听。"""
    host = host or WS_HOST
    port = int(port or WS_PORT)
    if port_open(host, port):
        log("网关已在运行（%s:%s），跳过重复启动" % (host, port))
        return False
    threading.Thread(target=_run_loop, args=(host, port),
                     name="moss-live-gateway", daemon=True).start()
    return True


def main():
    """独立进程入口，供 tools/moss_live_gateway.py 调用。"""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(_serve(WS_HOST, WS_PORT))
    except KeyboardInterrupt:
        pass
