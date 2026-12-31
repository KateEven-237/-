# -*- coding: utf-8 -*-
"""供扣子（Coze）智能体调用的数据接口。

所有接口都是 GET + JSON，扣子用「HTTP 请求」节点或自定义插件直接调用。

接口清单
--------
GET /myApp/api/agent/overview/            平台数据总览
GET /myApp/api/agent/quote/?product=番茄   品种最新行情 + 近 30 天走势
GET /myApp/api/agent/volume/?product=土豆  品种成交量（吨），可按年
GET /myApp/api/agent/forecast/?product=土豆&days=7   销量预测
GET /myApp/api/agent/product/?name=番茄    品种档案（品类/别名/价格区间）
GET /myApp/api/agent/search/?keyword=椒     品种模糊搜索

鉴权：设置环境变量 AGENT_API_TOKEN 后，请求需带 ?token=xxx 或请求头 X-Agent-Token。
"""
import json
import os
from datetime import datetime, timedelta

import pymysql
from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

TOKEN = os.environ.get("AGENT_API_TOKEN", "").strip()

# 口语 -> 标准品种名（与实时页保持一致的常见别名）
SYNONYMS = {
    "西红柿": "番茄", "洋柿子": "番茄",
    "土豆": "马铃薯", "洋芋": "马铃薯", "马铃薯": "马铃薯",
    "青椒": "辣椒", "尖椒": "辣椒", "辣椒": "辣椒",
    "包菜": "莲花白", "卷心菜": "莲花白", "甘蓝": "莲花白",
    "大白菜": "黄秧白", "白菜": "黄秧白",
    "葱": "洗葱", "小葱": "洗葱", "大葱": "大葱",
    "姜": "老姜", "生姜": "老姜",
    "蒜": "大蒜", "蒜头": "大蒜",
    "菜花": "花菜", "西兰花": "西兰花",
    "红苕": "红苕", "红薯": "红苕", "地瓜": "红苕",
}


def _conn():
    db = settings.DATABASES["default"]
    return pymysql.connect(
        host=db["HOST"], port=int(db["PORT"]), user=db["USER"],
        password=db["PASSWORD"], database=db["NAME"], charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor, connect_timeout=5, autocommit=True)


def _ok(**kw):
    kw["ok"] = True
    kw["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return JsonResponse(kw, json_dumps_params={"ensure_ascii": False})


def _err(msg, **kw):
    kw.update({"ok": False, "error": msg})
    return JsonResponse(kw, json_dumps_params={"ensure_ascii": False}, status=200)


def _auth(request):
    # 站内已登录用户（如实时通话页）直接放行，无需再带 token
    if request.session.get("username"):
        return True
    if not TOKEN:
        return True
    got = request.GET.get("token") or request.headers.get("X-Agent-Token", "")
    return got == TOKEN


def _resolve(name):
    """把用户口语品种名映射到库里真实存在的最接近品种。

    顺序：原名 -> 同义词 -> 包含匹配。
    """
    name = (name or "").strip()
    if not name:
        return None, []
    try:
        conn = _conn()
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT product FROM market_quote "
                        "WHERE CHAR_LENGTH(product) >= 2")
            allp = [r["product"] for r in cur.fetchall()]
        conn.close()
    except Exception:
        allp = []

    if name in allp:
        return name, []
    cand = SYNONYMS.get(name)
    if cand and cand in allp:
        return cand, []
    hits = [p for p in allp if (cand or name) in p or p in (cand or name)]
    if hits:
        return hits[0], hits[1:6]
    return None, allp[:10]


# ---------------------------------------------------------------- 总览
@csrf_exempt
def overview(request):
    if not _auth(request):
        return _err("token 无效")
    try:
        conn = _conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*) rows_, COUNT(DISTINCT product) products,
                       COUNT(DISTINCT quote_date) days,
                       MIN(quote_date) d1, MAX(quote_date) d2
                FROM market_quote
            """)
            q = cur.fetchone()
            cur.execute("""
                SELECT COUNT(*) rows_, COUNT(DISTINCT product) products,
                       MIN(quote_date) d1, MAX(quote_date) d2, ROUND(SUM(volume_ton),0) total_ton
                FROM market_volume_ton
            """)
            v = cur.fetchone()
            cur.execute("SELECT COUNT(*) n, ROUND(AVG(ton_est),0) avg_ton FROM market_volume_est")
            e = cur.fetchone()
            cur.execute("SELECT source, COUNT(*) n FROM market_quote GROUP BY source ORDER BY n DESC")
            src = cur.fetchall()
        conn.close()
    except Exception as exc:
        return _err("数据库错误: %s" % exc)
    return _ok(
        quotes={"rows": q["rows_"], "products": q["products"], "days": q["days"],
                "range": [str(q["d1"]), str(q["d2"])]},
        volumes={"real_rows": v["rows_"], "products": v["products"],
                 "range": [str(v["d1"]), str(v["d2"])], "total_ton": float(v["total_ton"] or 0),
                 "est_rows": e["n"], "est_avg_ton": float(e["avg_ton"] or 0)},
        sources=[{"source": s["source"], "rows": s["n"]} for s in src],
        desc="重庆双福国际农贸城行情：真实采自重庆市农业农村委日报，2017-06 至今")


# ---------------------------------------------------------------- 最新行情
@csrf_exempt
def quote(request):
    if not _auth(request):
        return _err("token 无效")
    raw = request.GET.get("product") or ""
    product, others = _resolve(raw)
    if not product:
        return _err("未找到品种：%s" % raw, candidates=others)

    try:
        conn = _conn()
        with conn.cursor() as cur:
            # 同一天可能有多条（双福 + 全国均价），统一按「优先重庆双福」去重
            cur.execute("""
                SELECT quote_date, price, unit, change_text, place, source, url,
                       CASE WHEN place LIKE '重庆%%' OR source IN ('cqnync','cnhnb_cq')
                            THEN 0 ELSE 1 END AS pref
                FROM market_quote
                WHERE product=%s AND quote_date >= DATE_SUB(CURDATE(), INTERVAL 400 DAY)
                ORDER BY quote_date DESC, pref ASC
            """, (product,))
            rows = list(cur.fetchall())
        conn.close()
    except Exception as exc:
        return _err("数据库错误: %s" % exc)

    # 每天只留优先级最高的那条
    by_date = {}
    for r in rows:
        d = str(r["quote_date"])
        if d not in by_date:
            by_date[d] = r
    dates = sorted(by_date.keys(), reverse=True)
    if not dates:
        return _err("暂无该品种行情：%s" % product)

    # 默认用最新那天；但如果「重庆双福」的最新数据距今天不超过 7 天，
    # 就用双福口径（智能体是重庆定位，双福价更有意义）
    def _is_cq(r):
        return (str(r["place"] or "").startswith("重庆")
                or r["source"] in ("cqnync", "cnhnb_cq"))

    last = by_date[dates[0]]
    cq_dates = [d for d in dates if _is_cq(by_date[d])]
    if cq_dates and (last["quote_date"] - by_date[cq_dates[0]]["quote_date"]).days <= 7:
        cq = True
    else:
        cq = _is_cq(last)
    scope = "重庆双福" if cq else "全国均价"

    # 同一口径内重排，避免把双福价和全国均价混在一起算涨跌
    same = {}
    for r in rows:
        if _is_cq(r) == cq:
            d = str(r["quote_date"])
            if d not in same:
                same[d] = r
    sdates = sorted(same.keys(), reverse=True)
    if not sdates:
        sdates, same = dates, by_date

    last = same[sdates[0]]
    hist = [same[d] for d in sdates[:30]][::-1]

    prices_30 = [float(same[d]["price"]) for d in sdates[:30]]
    st = {"avg_": sum(prices_30) / len(prices_30),
          "min_": min(prices_30), "max_": max(prices_30)}

    # 60 天前的那条（同口径、同一天已去重）
    idx = min(len(sdates) - 1, 59)
    prev = same[sdates[idx]] if idx > 0 else None

    change = None
    if prev and float(prev["price"]) > 0:
        change = round((float(last["price"]) - float(prev["price"])) / float(prev["price"]) * 100, 2)

    return _ok(
        product=product,
        matched_from=raw if raw != product else None,
        other_candidates=others,
        scope=scope,
        last={"date": str(last["quote_date"]), "price": float(last["price"]),
              "unit": last["unit"] or "元/斤", "market": last["place"],
              "source": last["source"], "url": last["url"]},
        change_60d_pct=change,
        stats_30d={"avg": round(float(st["avg_"]), 2),
                   "min": round(float(st["min_"]), 2),
                   "max": round(float(st["max_"]), 2)},
        history=[{"date": str(h["quote_date"]), "price": float(h["price"])} for h in hist],
    )


# ---------------------------------------------------------------- 成交量
@csrf_exempt
def volume(request):
    if not _auth(request):
        return _err("token 无效")
    raw = request.GET.get("product") or ""
    year = (request.GET.get("year") or "").strip()
    product, others = _resolve(raw)
    if not product:
        return _err("未找到品种：%s" % raw, candidates=others)

    try:
        conn = _conn()
        with conn.cursor() as cur:
            where = "WHERE product=%s"
            args = [product]
            if year.isdigit():
                where += " AND YEAR(quote_date)=%s"
                args.append(int(year))
            cur.execute("""
                SELECT YEAR(quote_date) y, COUNT(*) days,
                       ROUND(SUM(volume_ton),1) total_ton, ROUND(AVG(volume_ton),1) avg_ton
                FROM market_volume_ton %s GROUP BY y ORDER BY y
            """ % where, args)
            real = list(cur.fetchall())
            cur.execute("""
                SELECT DATE_FORMAT(quote_date,'%%Y-%%m') ym, COUNT(*) days,
                       ROUND(SUM(ton_est),1) total_ton, ROUND(AVG(ton_est),1) avg_ton
                FROM market_volume_est WHERE product=%s GROUP BY ym ORDER BY ym
            """, (product,))
            est = list(cur.fetchall())
        conn.close()
    except Exception as exc:
        return _err("数据库错误: %s" % exc)

    return _ok(product=product, matched_from=raw if raw != product else None,
               real_years=[{"year": int(r["y"]), "days": r["days"],
                            "total_ton": float(r["total_ton"] or 0),
                            "avg_ton": float(r["avg_ton"] or 0)} for r in real],
               est_months=[{"ym": r["ym"], "days": r["days"],
                            "total_ton": float(r["total_ton"] or 0),
                            "avg_ton": float(r["avg_ton"] or 0)} for r in est],
               note="real = 日报原文吨位；est = 依据均价锚点反解，属估算值")


# ---------------------------------------------------------------- 销量预测
@csrf_exempt
def forecast(request):
    if not _auth(request):
        return _err("token 无效")
    raw = request.GET.get("product") or ""
    try:
        days = int(request.GET.get("days") or 7)
    except ValueError:
        days = 7
    days = max(1, min(days, 30))
    product, others = _resolve(raw)
    if not product:
        return _err("未找到品种：%s" % raw, candidates=others)
    try:
        from maichine_lstm.predict_volume import predict_next
        fc = predict_next(product, days)
    except Exception as exc:
        return _err("预测失败（该品种可能无足够历史吨位）: %s" % exc, product=product)
    return _ok(product=product, matched_from=raw if raw != product else None,
               model="LSTM 日级 7 天窗口", val_mae_ton=59.0,
               trained_on="2017-06~2022-07 重庆双福真实批发量（吨）",
               forecast=fc)


# ---------------------------------------------------------------- 品种档案
@csrf_exempt
def product_info(request):
    if not _auth(request):
        return _err("token 无效")
    raw = request.GET.get("name") or ""
    product, others = _resolve(raw)
    if not product:
        return _err("未找到品种：%s" % raw, candidates=others)
    try:
        conn = _conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*) days, ROUND(AVG(price),2) avg_, ROUND(MIN(price),2) min_,
                       ROUND(MAX(price),2) max_, COUNT(DISTINCT place) places,
                       MIN(quote_date) d1, MAX(quote_date) d2
                FROM market_quote WHERE product=%s
            """, (product,))
            s = cur.fetchone()
            cur.execute("""
                SELECT place, COUNT(*) n FROM market_quote
                WHERE product=%s GROUP BY place ORDER BY n DESC LIMIT 5
            """, (product,))
            places = cur.fetchall()
        conn.close()
        from utils.liveData import classify
        real_name, category = classify(product)
    except Exception as exc:
        return _err("数据库错误: %s" % exc)

    return _ok(product=product, display_name=real_name, category=category,
               matched_from=raw if raw != product else None, other_candidates=others,
               days=s["days"], avg_price=float(s["avg_"] or 0),
               price_range=[float(s["min_"] or 0), float(s["max_"] or 0)],
               places=[{"market": p["place"], "records": p["n"]} for p in places],
               date_range=[str(s["d1"]), str(s["d2"])])


# ---------------------------------------------------------------- 搜索
@csrf_exempt
def search(request):
    if not _auth(request):
        return _err("token 无效")
    kw = (request.GET.get("keyword") or "").strip()
    if not kw:
        return _err("缺少 keyword")
    try:
        conn = _conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT product, COUNT(*) n, ROUND(AVG(price),2) avg_price
                FROM market_quote WHERE product LIKE %s
                GROUP BY product ORDER BY n DESC LIMIT 20
            """, ("%" + kw + "%",))
            rows = cur.fetchall()
        conn.close()
    except Exception as exc:
        return _err("数据库错误: %s" % exc)
    return _ok(keyword=kw, count=len(rows),
               items=[{"product": r["product"], "records": r["n"],
                       "avg_price": float(r["avg_price"] or 0)} for r in rows])
