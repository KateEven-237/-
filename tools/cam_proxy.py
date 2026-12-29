# 同源视频代理：把 /cam/* 转发到本机 go2rtc(127.0.0.1:1984)，支持 HTTP 与 WebSocket
import socket
import socketserver
import threading

LISTEN = ("127.0.0.1", 1985)
UPSTREAM = ("127.0.0.1", 1984)
PREFIX = "/cam"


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
