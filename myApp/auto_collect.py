# -*- coding: utf-8 -*-
"""项目运行期自动采集（不依赖 Windows 计划任务）。

行为：
  1. 服务启动后 AUTO_COLLECT_FIRST_DELAY 秒，先跑一轮采集（补上停机期间缺的日报）；
  2. 之后每 AUTO_COLLECT_INTERVAL 秒检查一次源站（重庆双福日报列表页）最新日期；
     比库里新才再跑一轮，避免无谓请求；
  3. 采集器以子进程方式调用（同一个解释器），日志写 logs/auto_collect.log；
  4. 页面直读 MySQL，采集入库后全站数据自动同步，无需刷新缓存。

开关：环境变量 AUTO_COLLECT=1（启动系统.bat 已默认打开）。
"""
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LOG_PATH = BASE_DIR / "logs" / "auto_collect.log"

# 重庆双福国际农贸城日报列表页（与 spider/cqnync_archive.py 同一个源）
LIST_URL = "http://www.cqnync.cn/zt/snhbs/List.aspx?psi=117&ci=4098&pageIndex=0"

FIRST_DELAY = int(os.environ.get("AUTO_COLLECT_FIRST_DELAY", "25"))
CHECK_INTERVAL = int(os.environ.get("AUTO_COLLECT_INTERVAL", "600"))

_started = False
_lock = threading.Lock()
_last_cnhnb = 0.0          # 上次采惠农网重庆行情的时间戳
_last_synced_date = None   # 上一次同步到公共库时的最新日期


def _log(msg):
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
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


def _db_max_date(source=None):
    """库里最新行情日期（可按来源过滤；没有数据返回 None）。"""
    from django.db import connection
    sql = "SELECT MAX(quote_date) FROM market_quote"
    params = []
    if source:
        sql += " WHERE source=%s"
        params.append(source)
    try:
        with connection.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            return row[0] if row and row[0] else None
    except Exception as exc:
        _log("读取库最新日期失败: %s" % exc)
        return None


def _source_latest_date():
    """源站列表页里出现的最新日期。"""
    import requests
    r = requests.get(LIST_URL, timeout=20,
                     headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    r.encoding = r.apparent_encoding or "utf-8"
    found = []
    for m in re.findall(r"(20\d{2}-\d{2}-\d{2})", r.text):
        try:
            found.append(datetime.strptime(m, "%Y-%m-%d").date())
        except ValueError:
            continue
    return max(found) if found else None


CHILD_LOG_DIR = BASE_DIR / "logs" / "collector"


def _tail_lines(path, n=3):
    """取子进程日志最后 n 行非空内容（UTF-8 优先，兼容旧日志的 GBK）。"""
    try:
        with open(path, "rb") as f:
            raw = f.read()
        text = None
        for enc in ("utf-8", "gbk"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = raw.decode("utf-8", "replace")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return lines[-n:]
    except Exception:
        return []


def _kill_tree(pid):
    """结束子进程及其派生出的整棵进程树（venv 的 python.exe 会再拉起真正的解释器）。"""
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    except Exception:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=30)
        except Exception:
            pass


def _run(cmd, timeout):
    """跑一个采集子进程，成功返回 True，失败/超时返回 False。

    加固（2026-12-24）：原来的 capture_output=True 让子进程输出走管道，且继承
    Django 控制台的 stdin；控制台被选中/暂停或句柄异常时，子进程会整段卡住直到超时。
    现在改为：
      - stdout/stderr 直接写入 logs/collector/<脚本>_<时间>.log（不走管道、不依赖控制台）
      - stdin=DEVNULL，不继承控制台的输入句柄
      - CREATE_NO_WINDOW：不新开黑窗，也不影响桌面
      - 超时后用 taskkill /T 结束整棵进程树，避免留下孤儿进程
    """
    _log("执行: %s" % " ".join(str(c) for c in cmd[1:]))
    try:
        CHILD_LOG_DIR.mkdir(parents=True, exist_ok=True)
        script = next((str(c) for c in cmd[1:] if str(c).lower().endswith(".py")), "child")
        name = Path(script).stem
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = CHILD_LOG_DIR / ("%s_%s.log" % (name, stamp))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with open(log_file, "w", encoding="utf-8", errors="replace") as out:
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"      # 子进程输出统一 UTF-8，日志不再乱码
            p = subprocess.Popen(cmd, cwd=str(BASE_DIR), stdin=subprocess.DEVNULL,
                                 stdout=out, stderr=subprocess.STDOUT,
                                 creationflags=flags, env=env)
            try:
                rc = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_tree(p.pid)
                try:
                    p.wait(timeout=10)
                except Exception:
                    pass
                _log("采集超时（%ss），已结束子进程，详见 %s" % (timeout, log_file.name))
                return False
        tail = _tail_lines(log_file, 3)
        _log("退出码 %s | %s" % (rc, " / ".join(tail)))
        return rc == 0
    except Exception as exc:
        _log("采集异常: %s" % exc)
        return False


def collect_cqnync(reason):
    """双福日报归档补采（重庆本地行情）。"""
    last = _db_max_date("cqnync")
    stop = (last - timedelta(days=5)).strftime("%Y-%m-%d") if last else "2000-01-01"
    _log("开始采集双福日报（%s），库里最新 %s，补采起点 %s" % (reason, last, stop))
    _run([sys.executable, "-u", "spider/cqnync_archive.py",
          "--start-page", "0", "--pages", "2", "--stop-date", stop], 300)
    new = _db_max_date("cqnync")
    _log("双福日报完成，最新日期 %s -> %s" % (last, new))
    return new


def collect_pfsc(reason):
    """农业农村部每日均价（全国口径，补价格趋势）。"""
    last = _db_max_date("pfsc")
    _log("开始采集全国每日均价（%s），库里最新 %s" % (reason, last))
    _run([sys.executable, "-u", "spider/pfsc_collector.py", "--days", "4"], 300)
    new = _db_max_date("pfsc")
    _log("全国每日均价完成，最新日期 %s -> %s" % (last, new))
    return new


def collect_volume(reason):
    """惠农网供应「成交额 / 成交笔数」（全国口径，写入 market_volume）。"""
    from django.db import connection
    try:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*), MAX(updated_at) FROM market_volume WHERE quote_date=CURDATE()"
            )
            row = cur.fetchone() or (0, None)
        today_rows, last = row[0] or 0, row[1]
    except Exception:
        today_rows, last = 0, None          # 表还没建

    # 成交额当天会累积，6 小时内不重复采，避免给源站压力
    if today_rows and last and (datetime.now() - last).total_seconds() < 6 * 3600:
        _log("成交量今日已有 %d 条（%s 更新过），跳过" % (today_rows, last))
        return
    _log("开始采集成交量（%s）" % reason)
    _run([sys.executable, "-u", "spider/volume_collector.py",
          "--pages", "10", "--detail", "5"], 420)


def collect_orders(reason):
    """惠农网「在线成交」逐笔记录（真实成交量，12 小时内不重复采）。"""
    from django.db import connection
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT MAX(collected_at) FROM item_order")
            last = (cur.fetchone() or [None])[0]
    except Exception:
        last = None
    if last and (datetime.now() - last).total_seconds() < 12 * 3600:
        _log("逐笔成交 %s 采过（12 小时内），跳过" % last)
        return
    _log("开始采集逐笔成交（%s）" % reason)
    _run([sys.executable, "-u", "spider/order_collector.py",
          "--pages", "10", "--max-items", "200"], 900)


def collect_cnhnb_cq(reason):
    """惠农网重庆产地行情（区县级明细，来源标记 cnhnb_cq）。"""
    last = _db_max_date("cnhnb_cq")
    _log("开始采集惠农网重庆行情（%s），库里最新 %s" % (reason, last))
    _run([sys.executable, "-u", "spider/cnhnb_hq_collector.py",
          "--region", "45084", "--source", "cnhnb_cq",
          "--category", "2003192",
          "--start", "1", "--pages", "8", "--delay", "9"], 1200)
    new = _db_max_date("cnhnb_cq")
    _log("惠农网重庆行情完成，最新日期 %s -> %s" % (last, new))
    return new


def sync_quote_serving(reason):
    """把本机行情同步到 node1 公共库，让所有人的行情列表读到同一批数据。

    返回 True/False：只有两步都成功才算完成，失败时调用方不要更新 _last_synced_date，
    下一个检查周期会自动重试。
    """
    _log("开始同步行情到公共库（%s）" % reason)
    ok_prev = _run([sys.executable, "-u", "tools/add_prev_columns.py"], 300)
    ok_sync = _run([sys.executable, "-u", "tools/sync_quote_to_node1.py"], 600)
    if ok_prev and ok_sync:
        _log("行情同步到公共库完成")
        return True
    _log("行情同步到公共库失败（add_prev_columns=%s, sync_quote_to_node1=%s），下个周期重试"
         % (ok_prev, ok_sync))
    return False


def collect_round(reason):
    """跑一轮：三个价格来源 + 逐笔真实成交 + 成交额汇总 + 同步公共库。"""
    global _last_synced_date
    collect_cqnync(reason)
    collect_pfsc(reason)
    collect_cnhnb_cq(reason)
    # 三个价格源采完先同步一次，行情列表不用等逐笔成交跑完
    if sync_quote_serving(reason + "：价格源"):
        _last_synced_date = _db_max_date()
    else:
        return _last_synced_date      # 同步失败：下个周期重试
    collect_orders(reason)
    collect_volume(reason)
    if sync_quote_serving(reason + "：成交数据"):
        _last_synced_date = _db_max_date()
    return _last_synced_date


def _loop():
    time.sleep(FIRST_DELAY)
    try:
        collect_round("启动首轮")
    except Exception as exc:
        _log("首轮采集异常: %s" % exc)

    while True:
        time.sleep(CHECK_INTERVAL)
        # 双福日报：源站出现比库里更新的日期才采
        try:
            src = _source_latest_date()
            db_cq = _db_max_date("cqnync")
            if src and (db_cq is None or src > db_cq):
                collect_cqnync("双福日报源站已更新到 %s" % src)
            else:
                _log("双福日报源站最新 %s，库里 %s，无更新" % (src, db_cq))
        except Exception as exc:
            _log("检查双福日报异常: %s" % exc)
        # 全国均价：库里落后昨天就补（该源每天都有）
        try:
            db_pfsc = _db_max_date("pfsc")
            if db_pfsc is None or db_pfsc < (_today() - timedelta(days=1)):
                collect_pfsc("全国均价落后（库里 %s）" % db_pfsc)
            else:
                _log("全国均价库里 %s，已是最新" % db_pfsc)
        except Exception as exc:
            _log("检查全国均价异常: %s" % exc)
        # 惠农网重庆行情：库里落后昨天就补，3 小时内不重复跑
        try:
            global _last_cnhnb
            db_cqnb = _db_max_date("cnhnb_cq")
            cooled = (time.time() - _last_cnhnb) > 3 * 3600
            if (db_cqnb is None or db_cqnb < (_today() - timedelta(days=1))) and cooled:
                _last_cnhnb = time.time()
                collect_cnhnb_cq("惠农网重庆行情落后（库里 %s）" % db_cqnb)
            else:
                _log("惠农网重庆行情库里 %s，已是最新或无变化" % db_cqnb)
        except Exception as exc:
            _log("检查惠农网重庆行情异常: %s" % exc)
        # 成交量：当天没采过就采（内部有 6 小时节流）
        try:
            collect_volume("定时检查")
        except Exception as exc:
            _log("检查成交量异常: %s" % exc)
        # 逐笔成交：12 小时一次
        try:
            collect_orders("定时检查")
        except Exception as exc:
            _log("检查逐笔成交异常: %s" % exc)

        # 定时循环里采到新数据时，也要同步到公共库
        try:
            global _last_synced_date
            cur_max = _db_max_date()
            if cur_max is not None and cur_max != _last_synced_date:
                if sync_quote_serving("定时检查发现新数据 %s" % cur_max):
                    _last_synced_date = _db_max_date()
        except Exception as exc:
            _log("检查同步异常: %s" % exc)


def _today():
    return datetime.now().date()



def start():
    """幂等启动后台采集线程。"""
    global _started
    with _lock:
        if _started:
            return
        _started = True
    t = threading.Thread(target=_loop, name="auto-collect", daemon=True)
    t.start()
    _log("自动采集线程已启动：首轮 %ss 后，之后每 %ss 检查源站" % (FIRST_DELAY, CHECK_INTERVAL))
