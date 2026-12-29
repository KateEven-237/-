# 同源视频代理：把 /cam/* 转发到本机 go2rtc(127.0.0.1:1984)，支持 HTTP 与 WebSocket
# 同时提供 /ptz 云台接口（公网可用，带简单令牌校验）
import json
import os
import socket
import socketserver
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LISTEN = ("127.0.0.1", 1985)
UPSTREAM = ("127.0.0.1", 1984)
PREFIX = "/cam"
PTZ_TOKEN = "zyptz2026"
ONVIF_URL = "http://169.254.122.130:2020/onvif/service"
CORS = (
    b"Access-Control-Allow-Origin: *\r\n"
    b"Access-Control-Allow-Methods: POST, OPTIONS\r\n"
    b"Access-Control-Allow-Headers: Content-Type, X-PTZ-Token\r\n"
)


def _json_response(client, status, payload, extra=b""):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    head = ("HTTP/1.1 %s\r\nContent-Type: application/json; charset=utf-8\r\n"
            "Content-Length: %d\r\nConnection: close\r\n" % (status, len(body))).encode("latin-1")
    client.sendall(head + CORS + extra + b"\r\n" + body)


def _read_body(client, headers_blob, rest, length):
    data = rest
    while len(data) < length:
        chunk = client.recv(8192)
        if not chunk:
            break
        data += chunk
    return data


def _handle_ptz(client, method, headers, rest):
    if method == "OPTIONS":
        client.sendall(b"HTTP/1.1 204 No Content\r\n" + CORS + b"Content-Length: 0\r\nConnection: close\r\n\r\n")
        return
    if method != "POST":
        _json_response(client, "405 Method Not Allowed", {"success": False, "error": "仅支持 POST"})
        return

    token = ""
    length = 0
    for line in headers:
        name, _, value = line.partition(b":")
        key = name.strip().lower()
        if key == b"x-ptz-token":
            token = value.strip().decode("latin-1")
        elif key == b"content-length":
            try:
                length = int(value.strip())
            except ValueError:
                length = 0
    # 令牌也可以放在 body 里，便于不带自定义头的简单请求
    body = _read_body(client, headers, rest, length).decode("utf-8", "ignore")
    try:
        payload = json.loads(body or "{}")
    except ValueError:
        payload = {}

    if token != PTZ_TOKEN and payload.get("token") != PTZ_TOKEN:
        _json_response(client, "403 Forbidden", {"success": False, "error": "令牌无效"})
        return

    direction = str(payload.get("direction") or "").lower()
    try:
        speed = float(payload.get("speed", 0.45))
        duration = float(payload.get("duration", 0.45))
    except (TypeError, ValueError):
        speed, duration = 0.45, 0.45
    speed = max(0.1, min(speed, 1.0))

    try:
        from myApp import onvif_ptz

        onvif_ptz.move(ONVIF_URL, direction, speed=speed, duration=duration)
    except ValueError:
        _json_response(client, "400 Bad Request", {"success": False, "error": "非法方向"})
        return
    except Exception as exc:
        _json_response(client, "502 Bad Gateway", {"success": False, "error": "云台无响应: %s" % exc})
        return
    _json_response(client, "200 OK", {"success": True, "direction": direction})


def _pump(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    try:
        dst.shutdown(socket.SHUT_WR)
    except OSError:
        pass


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        client = self.request
        client.settimeout(15)
        buf = b""
        try:
            while b"\r\n\r\n" not in buf:
                chunk = client.recv(8192)
                if not chunk:
                    return
                buf += chunk
                if len(buf) > 65536:
                    return
        except OSError:
            return

        head, _, rest = buf.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        try:
            method, path, version = lines[0].decode("latin-1").split(" ")[:3]
        except ValueError:
            return

        if path.rstrip("/") in ("/ptz", PREFIX + "/ptz"):
            _handle_ptz(client, method, lines[1:], rest)
            return

        if not path.startswith(PREFIX + "/") and path != PREFIX:
            client.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return

        path = path[len(PREFIX):] or "/"
        if not path.startswith("/"):
            path = "/" + path

        headers = []
        upgraded = False
        for line in lines[1:]:
            if not line:
                continue
            name = line.split(b":", 1)[0].strip().lower()
            if name == b"host":
                continue
            if name == b"connection":
                continue
            if name in (b"origin", b"referer"):
                continue
            if name == b"upgrade":
                upgraded = True
            headers.append(line)

        try:
            upstream = socket.create_connection(UPSTREAM, timeout=10)
        except OSError:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return

        req = (method + " " + path + " " + version + "\r\n").encode("latin-1")
        req += b"Host: 127.0.0.1:1984\r\n"
        req += b"Connection: " + (b"Upgrade" if upgraded else b"close") + b"\r\n"
        for h in headers:
            req += h + b"\r\n"
        req += b"\r\n"
        try:
            upstream.sendall(req + rest)
        except OSError:
            upstream.close()
            return

        client.settimeout(None)
        back = threading.Thread(target=_pump, args=(client, upstream), daemon=True)
        back.start()
        _pump(upstream, client)
        back.join(timeout=5)
        try:
            upstream.close()
        except OSError:
            pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    Server(LISTEN, Handler).serve_forever()
