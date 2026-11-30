# -*- coding: utf-8 -*-
"""实时采集行情（重庆专区）展示。

数据口径与「蔬菜简览 / 首页」保持一致，只取重庆：
  market_quote  source='cnhnb_cq'（惠农网重庆）或 place LIKE '重庆%'
                （重庆双福国际农贸城日报 cqnync、农业农村部每日均价 pfsc 的重庆市场）

界面外壳与其它页面统一（侧边栏 / 顶栏 / 卡片），支持关键词全量检索。
"""
from datetime import datetime

import pymysql
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect, render

from utils.liveData import classify

# 重庆数据的统一过滤条件（table_live / 首页 / 实时页共用同一口径）
_CQ_WHERE = "(source=%s OR place LIKE %s)"
_CQ_PARAMS = ["cnhnb_cq", "重庆%"]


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
    return render(request, "realtime.html", {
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
    }

    where, params = _CQ_WHERE, list(_CQ_PARAMS)
    if keyword:
        where += " AND (product LIKE %s OR place LIKE %s)"
        params += ["%" + keyword + "%"] * 2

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
            payload["hint"] = ("重庆专区暂无数据，可运行 spider/cqnync_collector.py 补采"
                               if not keyword else "没有匹配「%s」的重庆行情" % keyword)
    except Exception as exc:
        payload["success"] = False
        payload["hint"] = "查询失败：%s" % exc
    finally:
        conn.close()

    return JsonResponse(payload)
