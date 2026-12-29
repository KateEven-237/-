# -*- coding: utf-8 -*-
"""实时采集行情（重庆专区）展示。

数据口径与「蔬菜简览 / 首页」保持一致，只取重庆：
  market_quote  source='cnhnb_cq'（惠农网重庆）或 place LIKE '重庆%'
                （重庆双福国际农贸城日报 cqnync、农业农村部每日均价 pfsc 的重庆市场）

界面外壳与其它页面统一（侧边栏 / 顶栏 / 卡片），支持关键词全量检索。
"""
import json
import socket
import time
import urllib.request
from datetime import datetime

import pymysql
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect, render

from utils.liveData import classify

# 重庆数据的统一过滤条件（table_live / 首页 / 实时页共用同一口径）
_CQ_WHERE = "(source=%s OR place LIKE %s)"
_CQ_PARAMS = ["cnhnb_cq", "重庆%"]

# 用户口语 -> 库里官方品种名（双向映射，避免「西红柿」搜不到「番茄」）
SYNONYMS = {
    "西红柿": ["番茄"], "洋柿子": ["番茄"], "番茄": ["西红柿"],
    "土豆": ["马铃薯"], "马铃薯": ["土豆"],
    "藕": ["莲藕"], "莲藕": ["藕"],
    "姜": ["老姜", "生姜", "大黄姜"], "老姜": ["生姜", "姜"], "生姜": ["老姜", "姜"],
    "蒜": ["大蒜", "蒜苗", "蒜薹"], "大蒜": ["蒜"], "蒜苗": ["蒜"],
    "葱": ["洗葱", "大葱", "小葱"], "洗葱": ["葱", "大葱"], "大葱": ["葱", "洗葱"],
    "白菜": ["大白菜", "小白菜", "娃娃菜"], "大白菜": ["白菜"], "娃娃菜": ["白菜"],
    "青椒": ["辣椒", "尖椒", "螺丝椒"], "辣椒": ["青椒", "尖椒", "小米辣", "红小米辣"],
    "小米椒": ["红小米辣", "小米辣"], "尖椒": ["辣椒", "青椒"],
    "空心菜": ["藤藤菜"], "藤藤菜": ["空心菜"],
    "红薯": ["红苕"], "红苕": ["红薯"], "甘蓝": ["莲花白", "包菜"], "莲花白": ["甘蓝"],
    "花菜": ["西兰花"], "西兰花": ["花菜"],
    "豇豆": ["豆角", "四季豆"], "豆角": ["豇豆", "四季豆"], "四季豆": ["豆角", "豇豆"],
    "玉米": ["菜玉米", "鲜玉米"], "萝卜": ["白萝卜", "胡萝卜"],
    "香菇": ["菇"], "平菇": ["菇"], "金针菇": ["菇"],
    "笋": ["竹笋", "春笋", "冬笋", "莴笋"], "竹笋": ["笋"],
}


def _expand(keyword):
    """把口语关键词扩成若干个库内检索项（含同义词/别名）。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    terms = [keyword] + [t for t in SYNONYMS.get(keyword, []) if t != keyword]
    out = []
    for t in terms:
        if t and t not in out:
            out.append(t)
    return out[:4]


def _conn():
    db = settings.DATABASES["default"]
    return pymysql.connect(
        host=db["HOST"],
        port=int(db["PORT"]),
        user=db["USER"],
        password=db["PASSWORD"],
        database=db["NAME"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5,
        autocommit=True,
    )


def _is_logged_in(request):
    return bool(request.session.get("username"))


def realtime_page(request):
    if not _is_logged_in(request):
        return redirect("/myApp/login/")
    return render(request, "realtime_new.html", {
        "userInfo": request.session.get("username"),
    })


def live_summary_api(request):
    """首页/大屏用的实时行情摘要（供各页面嵌入实时数据条）。"""
    if not _is_logged_in(request):
        return JsonResponse({"success": False, "error": "未登录"}, status=403)

    from utils import liveData
    scope = request.GET.get("scope", "cq")   # 平台以重庆为主，默认展示重庆专区
    data = liveData.summary(scope)
    data["success"] = True
    data["latest"] = [
        {
            "title": r["title"], "name": r["name"], "category": r["category"],
            "price": r["price"], "unit": r["unit"], "shop": r["shop"],
            "region": r["region"], "url": r["url"],
            "last_seen": r["last_seen"].strftime("%m-%d %H:%M") if r["last_seen"] else "",
        }
        for r in (data.get("latest") or [])
    ]
    return JsonResponse(data)


# 摄像头接入参数：TL-IPC44AW 连在电脑的 Windows 移动热点上，由 ICS 分配地址
CAMERA_HOST = "169.254.122.130"
CAMERA_RTSP_PORT = 554
CAMERA_ONVIF_URL = "http://%s:2020/onvif/service" % CAMERA_HOST
GO2RTC_STREAMS_API = "http://127.0.0.1:1984/api/streams"


def camera_status(request):
    """园区摄像头状态：探测 RTSP 端口，并从 go2rtc 取编码/观看信息。"""
    if not _is_logged_in(request):
        return JsonResponse({"success": False, "error": "未登录"}, status=403)

    online = False
    try:
        with socket.create_connection((CAMERA_HOST, CAMERA_RTSP_PORT), timeout=1.5):
            online = True
    except OSError:
        online = False

    payload = {
        "success": True, "online": online, "host": CAMERA_HOST,
        "checkedAt": time.strftime("%H:%M:%S"),
        "video": "", "audio": "", "viewers": 0,
    }
    if online:
        try:
            with urllib.request.urlopen(GO2RTC_STREAMS_API, timeout=2) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for stream in data.values():
                for producer in stream.get("producers") or []:
                    for receiver in producer.get("receivers") or []:
                        codec = receiver.get("codec") or {}
                        kind = codec.get("codec_type")
                        if kind == "video" and not payload["video"]:
                            payload["video"] = (
                                str(codec.get("codec_name", "")).upper()
                                + (" " + codec["profile"] if codec.get("profile") else "")
                            ).strip()
                        if kind == "audio" and not payload["audio"]:
                            rate = codec.get("sample_rate")
                            payload["audio"] = str(codec.get("codec_name", "")).upper() + (
                                (" %sHz" % rate) if rate else ""
                            )
                payload["viewers"] += len(stream.get("consumers") or [])
        except Exception:
            pass
    return JsonResponse(payload)


def camera_ptz(request):
    """云台控制：direction = up/down/left/right，speed 0.1~1.0，duration 秒。"""
    if not _is_logged_in(request):
        return JsonResponse({"success": False, "error": "未登录"}, status=403)
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "仅支持 POST"}, status=405)

    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except ValueError:
        body = {}

    direction = (body.get("direction") or "").lower()
    try:
        speed = float(body.get("speed", 0.4))
        duration = float(body.get("duration", 0.45))
    except (TypeError, ValueError):
        speed, duration = 0.4, 0.45
    speed = max(0.1, min(speed, 1.0))

    try:
        from myApp import onvif_ptz

        onvif_ptz.move(CAMERA_ONVIF_URL, direction, speed=speed, duration=duration)
    except ValueError:
        return JsonResponse({"success": False, "error": "非法方向"}, status=400)
    except Exception as exc:
        return JsonResponse({"success": False, "error": "云台无响应: %s" % exc}, status=502)
    return JsonResponse({"success": True, "direction": direction})


def realtime_api(request):
    """重庆专区实时报价：统计 + 近 14 天趋势 + 明细（支持 q 关键词检索）。"""
    if not _is_logged_in(request):
        return JsonResponse({"success": False, "error": "未登录"}, status=403)

    keyword = (request.GET.get("q") or "").strip()
    try:
        limit = int(request.GET.get("limit") or 300)
    except ValueError:
        limit = 300
    limit = max(1, min(limit, 1000))

    payload = {
        "success": True, "scope": "cq",
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "last_collected": None, "last_date": None,
        "total": 0, "products": 0, "markets": 0,
        "avg_price": None, "min_price": None, "max_price": None,
        "trend": {"labels": [], "count": [], "avg": []},
        "rows": [], "matched": 0, "hint": "",
        "keywords": [], "product_names": [],
    }

    terms = _expand(keyword)
    payload["keywords"] = terms

    where, params = _CQ_WHERE, list(_CQ_PARAMS)
    if terms:
        clause = " OR ".join(["product LIKE %s OR place LIKE %s"] * len(terms))
        where += " AND (" + clause + ")"
        for t in terms:
            params += ["%" + t + "%"] * 2

    try:
        conn = _conn()
    except Exception as exc:
        payload["success"] = False
        payload["hint"] = "数据库不可用：%s" % exc
        return JsonResponse(payload)

    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS c, COUNT(DISTINCT product) AS p, "
                "COUNT(DISTINCT place) AS m, MAX(quote_date) AS d, "
                "MAX(last_seen) AS ls FROM market_quote WHERE " + where, params
            )
            head = cur.fetchone() or {}
            payload["total"] = head.get("c") or 0
            payload["products"] = head.get("p") or 0
            payload["markets"] = head.get("m") or 0
            if head.get("d"):
                payload["last_date"] = head["d"].strftime("%Y-%m-%d")
            if head.get("ls"):
                payload["last_collected"] = head["ls"].strftime("%Y-%m-%d %H:%M:%S")

            # 全部品种名，供前端下拉提示（输入框 datalist）
            cur.execute(
                "SELECT DISTINCT product FROM market_quote WHERE " + _CQ_WHERE +
                " ORDER BY product", list(_CQ_PARAMS)
            )
            payload["product_names"] = [
                r["product"] for r in (cur.fetchall() or [])
                if r["product"] and len(str(r["product"]).strip()) >= 2
            ]

            # 均价只取「元/斤」口径，避免公斤/斤混算。
            # 另：2021-2022 年有 707 条「土豆」价格被采成 100~738（源页解析错位，
            # 明显不是元/斤），会把均价从 3.5 拉到 12.5，这里按 0<价格<100 过滤掉。
            cur.execute(
                "SELECT AVG(price) AS a, MIN(price) AS mi, MAX(price) AS ma "
                "FROM market_quote WHERE " + where + " AND unit LIKE %s "
                "AND price > 0 AND price < 100",
                params + ["%斤%"],
            )
            st = cur.fetchone() or {}
            if st.get("a") is not None:
                payload["avg_price"] = round(float(st["a"]), 2)
                payload["min_price"] = float(st["mi"])
                payload["max_price"] = float(st["ma"])

            cur.execute(
                "SELECT quote_date, COUNT(*) AS c, AVG(price) AS a FROM market_quote "
                "WHERE " + where + " GROUP BY quote_date ORDER BY quote_date DESC LIMIT 14",
                params,
            )
            for r in reversed(cur.fetchall() or []):
                payload["trend"]["labels"].append(r["quote_date"].strftime("%m-%d"))
                payload["trend"]["count"].append(r["c"])
                payload["trend"]["avg"].append(
                    round(float(r["a"]), 2) if r["a"] is not None else None
                )

            cur.execute(
                "SELECT product, place, price, unit, change_text, quote_date, "
                "url, source FROM market_quote WHERE " + where +
                " ORDER BY quote_date DESC, id DESC LIMIT %s",
                params + [limit],
            )
            for r in cur.fetchall() or []:
                name, category = classify(r["product"])
                payload["rows"].append({
                    "date": r["quote_date"].strftime("%Y-%m-%d") if r["quote_date"] else "",
                    "product": r["product"],
                    "name": name,
                    "category": category,
                    "price": float(r["price"]) if r["price"] is not None else None,
                    "unit": r["unit"] or "",
                    "change": (r["change_text"] or "").strip() or "-",
                    "place": r["place"] or "",
                    "url": r["url"] or "",
                    "source": r["source"] or "",
                })

        payload["matched"] = len(payload["rows"])
        if not payload["total"]:
            if keyword:
                payload["hint"] = "重庆专区没有匹配「%s」的行情" % keyword
                if len(payload["keywords"]) > 1:
                    payload["hint"] += "（已按别名尝试：%s）" % "、".join(payload["keywords"][1:])
                names = payload["product_names"][:12]
                if names:
                    payload["hint"] += "。可试试这些品种：" + "、".join(names)
            else:
                payload["hint"] = "重庆专区暂无数据，可运行 spider/cqnync_collector.py 补采"
    except Exception as exc:
        payload["success"] = False
        payload["hint"] = "查询失败：%s" % exc
    finally:
        conn.close()

    return JsonResponse(payload)
