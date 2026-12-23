# -*- coding: utf-8 -*-
"""随 runserver 自动建立公网隧道，并把公网地址打印到运行控制台。

优先级：
  1. ~/.cloudflared/config.yml 中已配置的固定域名隧道（如 app.our-zyzn.asia）
  2. Cloudflare 临时 quick tunnel
  3. ssh + localhost.run

manage.py 启动 runserver 时调用；自动重载的子进程不会重复启动。
"""
import atexit
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_URL_RES = (
    re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com"),
    re.compile(r"https://[a-z0-9-]+\.app\.lhr\.life"),
)
_TUNNEL_HOST = "nokey@localhost.run"
_CLOUDFLARED_CONFIG = os.path.join(os.path.expanduser("~"), ".cloudflared", "config.yml")

_proc = None
_lock = threading.Lock()


def extract_port(args):
    """从 runserver 参数中取端口，未指定时用 8000。"""
    for arg in args:
        if arg.startswith("-"):
            continue
        if ":" in arg:
            tail = arg.rsplit(":", 1)[1]
            if tail.isdigit():
                return int(tail)
        if arg.isdigit():
            return int(arg)
    return 8000


def _find_cloudflared():
    candidates = [
        os.path.join(_ROOT, "tools", "bin", "cloudflared.exe"),
        os.path.join(_ROOT, "tools", "cloudflared.exe"),
        os.path.join(os.environ.get("TEMP", ""), "cloudflared.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "cloudflared", "cloudflared.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""),
                     "Microsoft", "WinGet", "Links", "cloudflared.exe"),
    ]
    for path in candidates:
        try:
            # 小于 5MB 视作未下载完成的残缺文件
            if path and os.path.isfile(path) and os.path.getsize(path) > 5 * 1024 * 1024:
                return path
        except OSError:
            continue
    return shutil.which("cloudflared")


def _wait_for_port(port, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.3)
    return False


def _print_banner(url, provider):
    print("", flush=True)
    print("=" * 62, flush=True)
    print("  公网访问已就绪（%s）" % provider, flush=True)
    print("  别人用自己的 Wi-Fi 或流量即可打开：", flush=True)
    print("  移动端：%s/m/" % url, flush=True)
    print("  桌面端：%s/" % url, flush=True)
    print("  硬件控制与后台：仅限局域网访问", flush=True)
    print("=" * 62, flush=True)
    print("", flush=True)


def _named_tunnel(port):
    """读取 ~/.cloudflared/config.yml，生成指向当前端口的临时配置。"""
    if not os.path.isfile(_CLOUDFLARED_CONFIG):
        return None
    try:
        with open(_CLOUDFLARED_CONFIG, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None

    host = re.search(r"hostname:\s*([^\s#]+)", text)
    name = re.search(r"^tunnel:\s*([^\s#]+)", text, re.M)
    if not host or not name:
        return None

    config = re.sub(r"(service:\s*http://127\.0\.0\.1:)\d+",
                    r"\g<1>%d" % port, text)
    temp_path = os.path.join(tempfile.gettempdir(), "zyzn_tunnel_%d.yml" % port)
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(config)
    except OSError:
        return None

    return {
        "name": name.group(1),
        "hostname": host.group(1),
        "config": temp_path,
    }


def _reader(proc, provider, fixed_url=None):
    found = False
    last_url = ""
    tail = []
    for raw in proc.stdout:
        line = _ANSI_RE.sub("", raw).strip()
        if not line:
            continue
        tail = (tail + [line])[-8:]
        lower = line.lower()

        if fixed_url:
            if not found and "registered tunnel connection" in lower:
                found = True
                _print_banner(fixed_url, provider)
            elif not found and ("err" in lower or "failed" in lower):
                print("[公网隧道] %s" % line, flush=True)
            continue

        url = ""
        for pattern in _URL_RES:
            match = pattern.search(line)
            if match:
                url = match.group(0)
                break

        if url and url != last_url:
            last_url = url
            found = True
            _print_banner(url, provider)
            continue

        if not found and ("err" in lower or "failed" in lower) \
                and "permission denied error check" not in lower:
            print("[公网隧道] %s" % line, flush=True)

    try:
        proc.wait(timeout=3)
    except Exception:
        pass
    return found, tail


def _shutdown():
    proc = _proc
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass


def _build_commands(port):
    commands = []
    cloudflared = _find_cloudflared()
    if cloudflared:
        named = _named_tunnel(port)
        if named:
            commands.append((
                [cloudflared, "--config", named["config"], "tunnel", "run", named["name"]],
                "Cloudflare 固定域名 %s" % named["hostname"],
                "https://%s" % named["hostname"],
            ))
        commands.append(([
            cloudflared, "tunnel",
            "--url", "http://127.0.0.1:%d" % port,
            "--no-autoupdate",
            "--protocol", "http2",
        ], "Cloudflare 临时隧道", None))

    ssh = shutil.which("ssh") or "ssh"
    commands.append(([
        ssh, "-T",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=NUL",
        "-o", "ServerAliveInterval=30",
        "-o", "ExitOnForwardFailure=yes",
        "-R", "80:localhost:%d" % port,
        _TUNNEL_HOST,
    ], "localhost.run 隧道", None))
    return commands


def start_public_tunnel(port=8000):
    """后台建立隧道；失败时只打印提示，不影响 Django 正常启动。"""
    global _proc

    with _lock:
        if _proc is not None and _proc.poll() is None:
            return

    def _run():
        global _proc
        print("[公网隧道] 等待 Django 端口 %d 就绪…" % port, flush=True)
        if not _wait_for_port(port):
            print("[公网隧道] 端口未就绪，本次未启动公网访问", flush=True)
            return

        commands = _build_commands(port)
        last_tail = []
        for index, (cmd, provider, fixed_url) in enumerate(commands):
            try:
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception as exc:
                print("[公网隧道] %s 启动失败：%s" % (provider, exc), flush=True)
                continue

            with _lock:
                _proc = proc
            print("[公网隧道] 正在通过 %s 连接，请稍候…" % provider, flush=True)
            found, last_tail = _reader(proc, provider, fixed_url)
            if found:
                return
            if index < len(commands) - 1:
                print("[公网隧道] %s 未就绪，切换备用通道…" % provider, flush=True)

        print("[公网隧道] 所有通道均未建立成功，最近输出：", flush=True)
        for line in last_tail:
            print("[公网隧道] %s" % line, flush=True)

    atexit.register(_shutdown)
    threading.Thread(target=_run, name="public-tunnel", daemon=True).start()
