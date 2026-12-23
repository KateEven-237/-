# -*- coding: utf-8 -*-
"""知耘智农移动端页面。

单独一套窄屏模板，复用桌面端的数据加载函数与预测接口：
  /m/          移动端首页（KPI + 均价走势 + 种植推荐）
  /m/table/    实时行情列表（搜索 / 品类筛选 / 分页）
  /m/predict/  销量预测（iTransformer 接口）
  /m/market/   行情分析（iTransformer 接口）
  /m/realtime/ 重庆实时报价
  /m/more/     更多入口（大屏 / 设备控制 / 个人中心）
"""
import os

import pandas as pd
from django.shortcuts import redirect, render

from myApp import agri_pages
from myApp.models import User
from myApp.views import REMEMBER_AGE, REMEMBER_COOKIE, _remember_value, _saved_credentials
from utils import liveData

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE_SIZE = 20


def _user(request):
    """当前登录用户；未登录返回 None。"""
    username = request.session.get("username")
    if not username:
        return None
    return User.objects.filter(username=username).first()


def _safe_next(request, default="/m/"):
    """只接受站内相对地址，避免开放重定向。"""
    nxt = request.GET.get("next") or request.POST.get("next") or ""
    if nxt.startswith("/") and not nxt.startswith("//"):
        return nxt
    return default


def _veg_image(name):
    path = os.path.join(ROOT, "static", "vegImg", "%s.jpg" % name)
    return ("/static/vegImg/%s.jpg" % name) if os.path.exists(path) else ""


def _delta_class(text):
    if text and text.startswith("+"):
        return "up"
    if text and text.startswith("-"):
        return "down"
    return ""


def login_view(request):
    """移动端登录页，登录态与桌面端共用 session / 记住我 Cookie。"""
    if _user(request):
        return redirect(_safe_next(request))

    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        remember = bool(request.POST.get("remember"))
        user = User.objects.filter(username=username, password=password).first()
        if not user:
            return render(request, "mobileWeb/login.html", {
                "saved_username": username,
                "saved_password": "",
                "remember_checked": remember,
                "error": "用户名或密码错误",
                "next": _safe_next(request),
            })

        request.session["username"] = username
        request.session["user_id"] = user.id
        request.session.set_expiry(0)

        response = redirect(_safe_next(request))
        if remember:
            response.set_cookie(
                REMEMBER_COOKIE, _remember_value(username, password),
                max_age=REMEMBER_AGE, httponly=True, samesite="Lax")
        else:
            response.delete_cookie(REMEMBER_COOKIE)
        return response

    saved_user, saved_pwd = _saved_credentials(request)
    return render(request, "mobileWeb/login.html", {
        "saved_username": saved_user,
        "saved_password": saved_pwd,
        "remember_checked": bool(saved_user),
        "next": _safe_next(request),
    })


def home(request):
    user = _user(request)
    if not user:
        return redirect("/m/login/?next=/m/")

    df = agri_pages._dataset()
    latest_ym = df["ym"].max()
    latest = df[df["ym"] == latest_ym]
    prev = df[df["ym"] == latest_ym - pd.DateOffset(months=1)]

    p_now = latest.set_index("name")["avgPrice"]
    p_prev = prev.set_index("name")["avgPrice"]
    common = p_now.index.intersection(p_prev.index)
    up_count = int((p_now[common] > p_prev[common]).sum()) if len(common) else 0
    up_total = int(len(common))

    avg_price = round(float(latest["avgPrice"].mean()), 2)
    volume_ton = round(float(latest["volume"].sum()) / 1e7, 1)
    price_mom = agri_pages._metric_text(latest["avgPrice"].mean(), prev["avgPrice"].mean())
    volume_mom = agri_pages._metric_text(latest["volume"].sum(), prev["volume"].sum())

    kpis = {
        "upCount": up_count,
        "upTotal": up_total,
        "upPct": round(up_count / up_total * 100, 1) if up_total else 0,
        "avgPrice": avg_price,
        "priceMoM": price_mom,
        "priceMoMClass": _delta_class(price_mom),
        "volumeWanTon": volume_ton,
        "volumeMoM": volume_mom,
        "volumeMoMClass": _delta_class(volume_mom),
    }

    # 近 12 个月实际均价 + 未来 6 个月预测均价（全部品种平均）
    monthly = df.groupby("ym").agg(price=("avgPrice", "mean")).reset_index().tail(12)
    labels = [d.strftime("%Y-%m") for d in monthly["ym"]]
    actual = [round(float(v), 2) for v in monthly["price"]]
    fc = agri_pages._forecasts()
    fc_series = list(fc["series"].values())
    horizon = 6
    price_fc = [0.0] * horizon
    for item in fc_series:
        for i, row in enumerate(item.get("priceForecast", [])[:horizon]):
            price_fc[i] += row["value"]
    price_fc = [round(v / max(len(fc_series), 1), 2) for v in price_fc]
    fc_labels = [r["ym"] for r in fc_series[0]["priceForecast"][:horizon]] if fc_series else []
    chart = {
        "labels": labels + fc_labels,
        "actual": actual + [None] * horizon,
        "forecast": [None] * (len(actual) - 1) + ([actual[-1]] if actual else []) + price_fc,
    }

    # 首页推荐只保留重点推荐 / 稳产保供
    recs = []
    for item in agri_pages._recommendations()["items"]:
        if item["level"] not in ("重点推荐", "稳产保供"):
            continue
        recs.append(dict(
            item,
            img=_veg_image(item["name"]),
            scorePct="%.0f" % (float(item["score"]) * 100),
        ))
        if len(recs) >= 6:
            break

    try:
        summary = liveData.summary("cq")
        live = {
            "total": summary.get("total") or 0,
            "newToday": summary.get("new_today") or 0,
            "avgPrice": ("%.2f" % summary["avg_price_jin"]) if summary.get("avg_price_jin") else "-",
            "lastCollected": summary.get("last_collected") or "-",
        }
    except Exception:
        live = None

    return render(request, "mobileWeb/home.html", {
        "userInfo": user,
        "active": "home",
        "page_title": "知耘智农",
        "page_sub": "%s · 重庆蔬菜产销数据" % latest_ym.strftime("%Y-%m"),
        "dataMonth": latest_ym.strftime("%Y-%m"),
        "kpis": kpis,
        "chart": chart,
        "recs": recs,
        "recTotal": len(recs),
        "live": live,
    })


def table_view(request):
    user = _user(request)
    if not user:
        return redirect("/m/login/?next=/m/table/")

    q = (request.GET.get("q") or "").strip()
    cat = (request.GET.get("cat") or "").strip()
    try:
        page = max(1, int(request.GET.get("page") or 1))
    except (TypeError, ValueError):
        page = 1

    try:
        all_rows = liveData.load_quotes(2000, "cq")
        summary = liveData.summary("cq")
    except Exception:
        all_rows, summary = [], {}

    categories = sorted({r["category"] for r in all_rows if r.get("category")})
    rows = all_rows
    if cat:
        rows = [r for r in rows if r.get("category") == cat]
    if q:
        ql = q.lower()
        rows = [
            r for r in rows
            if ql in (r.get("title") or "").lower()
            or ql in (r.get("name") or "").lower()
            or ql in (r.get("region") or "").lower()
            or ql in (r.get("category") or "").lower()
        ]

    total = len(rows)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    rows = rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
    for r in rows:
        r["img"] = _veg_image(r.get("name") or "")
        change = r.get("change") or "-"
        if change.startswith("+") or change.startswith("↑"):
            r["trend"] = "up"
        elif change.startswith("-") or change.startswith("↓"):
            r["trend"] = "down"
        else:
            r["trend"] = "flat"

    base = request.GET.copy()
    base.pop("page", None)

    def page_url(n):
        params = base.copy()
        params["page"] = n
        return "?" + params.urlencode()

    return render(request, "mobileWeb/table.html", {
        "userInfo": user,
        "active": "table",
        "page_title": "行情列表",
        "page_sub": "重庆专区 · 实时采集报价",
        "rows": rows,
        "categories": categories,
        "q": q,
        "cat": cat,
        "total": total,
        "page": page,
        "pages": pages,
        "prev_url": page_url(page - 1) if page > 1 else "",
        "next_url": page_url(page + 1) if page < pages else "",
        "avg_price": ("%.2f" % summary["avg_price_jin"]) if summary.get("avg_price_jin") else "-",
        "last_collected": summary.get("last_collected") or "-",
    })


def _veg_groups():
    """按品类分组，保持桌面端的排序规则。"""
    groups = []
    for item in agri_pages._veg_options():
        if not groups or groups[-1]["category"] != item["category"]:
            groups.append({"category": item["category"], "items": []})
        groups[-1]["items"].append(item)
    return groups


def _forecast_context(request, mode):
    options = agri_pages._veg_options()
    default_veg = request.GET.get("veg") or (options[0]["name"] if options else "")
    is_sales = mode == "sales"
    return {
        "userInfo": _user(request),
        "active": "predict" if is_sales else "market",
        "mode": mode,
        "page_title": "销量预测" if is_sales else "行情分析",
        "page_sub": "iTransformer · 未来12个月" if is_sales else "iTransformer · 价格走势与建议",
        "veg_groups": _veg_groups(),
        "default_veg": default_veg,
        "api_url": "/myApp/api/sales-forecast/" if is_sales else "/myApp/api/market-forecast/",
        "value_name": "销量" if is_sales else "价格",
        "unit": "公斤" if is_sales else "元/公斤",
        "digits": 0 if is_sales else 2,
        "list_title": "预测明细（%s）" % ("公斤" if is_sales else "元/公斤"),
    }


def predict_view(request):
    if not _user(request):
        return redirect("/m/login/?next=/m/predict/")
    return render(request, "mobileWeb/forecast.html", _forecast_context(request, "sales"))


def market_view(request):
    if not _user(request):
        return redirect("/m/login/?next=/m/market/")
    return render(request, "mobileWeb/forecast.html", _forecast_context(request, "price"))


def realtime_view(request):
    user = _user(request)
    if not user:
        return redirect("/m/login/?next=/m/realtime/")
    return render(request, "mobileWeb/realtime.html", {
        "userInfo": user,
        "active": "realtime",
        "page_title": "实时行情",
        "page_sub": "重庆专区 · 今日采集报价",
        "back_url": "/m/",
    })


def more_view(request):
    user = _user(request)
    if not user:
        return redirect("/m/login/?next=/m/more/")
    return render(request, "mobileWeb/more.html", {
        "userInfo": user,
        "active": "more",
        "page_title": "更多",
        "page_sub": "功能入口与账号",
    })
