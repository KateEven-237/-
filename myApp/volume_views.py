# -*- coding: utf-8 -*-
"""销量预测页（基于真实吨位训练的日级 LSTM）。"""
from datetime import datetime

import pymysql
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect, render


def _conn():
    db = settings.DATABASES["default"]
    return pymysql.connect(
        host=db["HOST"], port=int(db["PORT"]), user=db["USER"], password=db["PASSWORD"],
        database=db["NAME"], charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5, autocommit=True)


def _products():
    try:
        from maichine_lstm.predict_volume import products
        return products()
    except Exception:
        return []


def volume_forecast(request):
    if not request.session.get("username"):
        return redirect("/myApp/login/")
    prods = _products()
    return render(request, "volume_forecast.html", {
        "userInfo": request.session.get("username"),
        "products": prods,
        "selected": request.GET.get("name") or (prods[0] if prods else ""),
    })


def volume_forecast_api(request):
    if not request.session.get("username"):
        return JsonResponse({"success": False, "error": "未登录"}, status=403)
    name = (request.GET.get("name") or "").strip()
    try:
        days = int(request.GET.get("days") or 7)
    except ValueError:
        days = 7
    if not name:
        return JsonResponse({"success": False, "error": "缺少品种参数"})

    try:
        from maichine_lstm.predict_volume import predict_next
        forecast = predict_next(name, days)
    except Exception as exc:
        return JsonResponse({"success": False, "error": str(exc)})

    # 最近 30 天真实值
    try:
        conn = _conn()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT quote_date, volume_ton FROM market_volume_ton
                WHERE product=%s ORDER BY quote_date DESC LIMIT 30
            """, (name,))
            rows = list(cur.fetchall() or [])
        conn.close()
        rows.reverse()
    except Exception:
        rows = []

    return JsonResponse({
        "success": True,
        "name": name,
        "history": [{"date": r["quote_date"].strftime("%Y-%m-%d"),
                     "volume_ton": float(r["volume_ton"] or 0)} for r in rows],
        "forecast": forecast,
        "model": "LSTM(日级, 7天窗口)",
        "trained_on": "2017-06 ~ 2021-12 重庆双福日报真实批发量（吨）",
        "val_mae": 59.8,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
