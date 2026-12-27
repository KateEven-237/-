# -*- coding: utf-8 -*-
"""重做后的首页、销量预测、行情分析与词云页面及接口。"""
import json
import math
import os
import random
import re
from datetime import datetime
from urllib.parse import quote

import pandas as pd
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt

from myApp import agronomy
from myApp.models import User

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "localData")

_cache = {}


def _user(request):
    username = request.session.get("username")
    if not username:
        return None
    try:
        return User.objects.get(username=username)
    except User.DoesNotExist:
        return None


def _load(name, key=None):
    key = key or name
    if key not in _cache:
        path = os.path.join(DATA_DIR, "json", name)
        with open(path, encoding="utf-8") as f:
            _cache[key] = json.load(f)
    return _cache[key]


def _forecasts():
    return _load("forecasts.json")


def _recommendations():
    return _load("recommendations.json")


def _wordcloud():
    return _load("wordcloud.json")


def _dataset():
    if "df" not in _cache:
        df = pd.read_csv(os.path.join(DATA_DIR, "csv", "VegetableDate（2021-2026）.csv"), encoding="utf-8-sig")
        df["ym"] = pd.to_datetime(df["ym"] + "-01")
        _cache["df"] = df.sort_values(["name", "ym"]).reset_index(drop=True)
    return _cache["df"]


def _history_full(name):
    """返回品种全部月份的历史（价格 + 销量），供趋势图长周期展示。"""
    df = _dataset()
    g = df[df["name"] == name]
    return [
        {"ym": d.strftime("%Y-%m"), "price": round(float(p), 2), "volume": int(v)}
        for d, p, v in zip(g["ym"], g["avgPrice"], g["volume"])
    ]


def root(request):
    return redirect("/myApp/login/")


def landing(request):
    """网站门户首页（无需登录），展示实时行情概览与平台能力。"""
    user = _user(request)
    df = _dataset()
    latest_ym = df["ym"].max()
    latest = df[df["ym"] == latest_ym]
    prev = df[df["ym"] == latest_ym - pd.DateOffset(months=1)]
    p_now = latest.set_index("name")["avgPrice"]
    p_prev = prev.set_index("name")["avgPrice"]
    common = p_now.index.intersection(p_prev.index)
    recs = _recommendations()["items"]
    kpis = {
        "avgPrice": round(float(latest["avgPrice"].mean()), 2),
        "priceMoM": _metric_text(latest["avgPrice"].mean(), prev["avgPrice"].mean()),
        "volumeWanTon": round(float(latest["volume"].sum()) / 1e7, 1),
        "volumeMoM": _metric_text(latest["volume"].sum(), prev["volume"].sum()),
        "upCount": int((p_now[common] > p_prev[common]).sum()) if len(common) else 0,
        "upTotal": int(len(common)),
        "recommendCount": sum(1 for x in recs if x["level"] == "重点推荐"),
        "topRecs": recs[:3],
    }
    return render(request, "landing.html", {"userInfo": user, "kpis": kpis})


def _metric_text(cur, base):
    if base in (0, None):
        return "—"
    return "%+.1f%%" % ((cur - base) / base * 100)


# ---------------- 首页「种什么」决策 ----------------

def _clamp(value, low=0.0, high=100.0):
    return max(low, min(high, value))


def _money(value):
    return ("%.1f" % value) if value >= 10 else ("%.2f" % value)


def _longest_run(flags):
    """循环月份序列中最长的连续区间，返回 1—12 的起止月。"""
    size = len(flags)
    if all(flags):
        return {"start": 1, "end": 12}
    offset = 0
    while flags[offset]:
        offset += 1
    best_len, best_start, best_end = 0, offset, offset
    run_start = None
    for k in range(size + 1):
        i = (offset + k) % size
        on = flags[i] if k < size else False
        if on and run_start is None:
            run_start = i
        elif not on and run_start is not None:
            length = (i - run_start) % size or size
            if length > best_len:
                best_len, best_start, best_end = length, run_start, (i - 1) % size
            run_start = None
    return {"start": best_start + 1, "end": best_end + 1}


def _harvest_windows(df):
    """上市旺季：月度成交量季节指数 ≥ 1 的最长连续月份（由历史成交数据推导）。"""
    if "harvest_windows" in _cache:
        return _cache["harvest_windows"]
    g = df.groupby(["name", "ym"])["volume"].sum().reset_index()
    g["month"] = g["ym"].dt.month
    season = g.groupby(["name", "month"])["volume"].mean().unstack()
    index = season.div(season.mean(axis=1), axis=0)
    out = {}
    for name in index.index:
        flags = [float(index.loc[name, m]) >= 1.0 for m in range(1, 13)]
        out[str(name)] = _longest_run(flags)
    _cache["harvest_windows"] = out
    return out


def _save_profile(request):
    """保存地块条件或切换地块，返回是否有改动。"""
    query = request.GET
    plots = request.session.get("farm_plots")
    if not isinstance(plots, dict) or not plots:
        plots = {agronomy.DEFAULT_PROFILE["plotName"]: dict(agronomy.DEFAULT_PROFILE)}
    current = request.session.get("farm_plot")
    if current not in plots:
        current = next(iter(plots))
    changed = False
    if query.get("switchPlot") and query["switchPlot"] in plots:
        current = query["switchPlot"]
        changed = True
    else:
        prof = dict(plots[current])
        prof.pop("irrigation", None)
        for key in agronomy.PROFILE_FIELDS:
            value = (query.get(key) or "").strip()
            if value:
                prof[key] = value
        area = (query.get("area") or "").strip()
        if area:
            try:
                value = float(area)
                if 0.1 <= value <= 500:
                    prof["area"] = "%g" % value
            except ValueError:
                pass
        if query.get("newPlot"):
            idx = len(plots) + 1
            name = "我的地块 %s" % chr(64 + min(idx, 26))
            plots[name] = dict(prof, plotName=name)
            current = name
            changed = True
        elif prof != plots[current]:
            plots[current] = prof
            changed = True
    request.session["farm_plots"] = plots
    request.session["farm_plot"] = current
    if query.get("confirm") == "1":
        request.session["farm_confirmed"] = True
    return changed


def _limit_note(suit, temp_s, temp_note, soil_s, soil_src, soil_note, dis_note, season_note):
    """排行提示：优先显示当前最限制的一项。"""
    if suit["blocked"]:
        return suit["notes"][0] if suit["notes"] else "存在地块硬约束"
    if dis_note:
        return dis_note
    if temp_s < 70:
        return temp_note
    if soil_src == "未接入":
        return "土壤数据未接入，按中性估计"
    if soil_s < 85:
        return soil_note
    if suit["plotScore"] < 85 and suit["deductions"]:
        return suit["deductions"][0]["label"]
    return season_note


def _decision_items(df, prof, recs, fc, latest_ym, soil_ph=None,
                    actual_temp=None, indoor_temp=None, actual_src="气象"):
    """逐品种计算适地性分级、农时窗口、目标上市月市场信号、评分拆解与风险。"""
    current_month = int(latest_ym.month)
    windows = _harvest_windows(df)
    band_shift = agronomy.band_by_key(prof.get("band"))["shift"]
    mode_shift = agronomy.mode_by_key(prof.get("mode"))["shift"]
    shift = band_shift + mode_shift
    mode_open = (prof.get("mode") or "open") == "open"
    p_now = df[df["ym"] == latest_ym].set_index("name")["avgPrice"].to_dict()
    rec_map = {x["name"]: x for x in recs}
    labels = [r["ym"] for r in next(iter(fc["series"].values()))["priceForecast"]]
    wape = float(fc.get("metrics", {}).get("price", {}).get("wape") or 0.06)
    completeness = agronomy.profile_completeness(prof)

    items = []
    for name, series in fc["series"].items():
        window = windows.get(name)
        if not window:
            continue
        category = series.get("category") or "叶菜"
        crop = agronomy.crop_windows(category, window["start"], window["end"], shift)
        plant_months, harvest_months = crop["plant"], crop["harvest"]
        # 露地参照：同一品种在当前海拔带露地种植的农时，便于与设施栽培对比
        open_crop = agronomy.crop_windows(category, window["start"], window["end"], band_shift)
        suit = agronomy.suitability(prof, category, plant_months, current_month)

        # 目标上市月：按当前地块播期推算最早可实现的上市月；无匹配时取旺季内预测价最高月
        reachable = [(i, r["value"]) for i, r in enumerate(series["priceForecast"])
                     if int(r["ym"][5:7]) in harvest_months and i + 1 >= crop["cycle"]]
        if reachable:
            target_idx = reachable[0][0]
        else:
            in_season = [(i, r["value"]) for i, r in enumerate(series["priceForecast"])
                         if int(r["ym"][5:7]) in harvest_months]
            target_idx = max(in_season, key=lambda x: x[1])[0] if in_season else 0
        price_fc = series["priceForecast"][target_idx]
        vol_fc = series["volumeForecast"][target_idx]
        history = series.get("history") or []
        recent = history[-12:]
        avg_vol = sum(h["volume"] for h in recent) / max(len(recent), 1)
        supply_growth = (vol_fc["value"] / avg_vol - 1) if avg_vol else 0.0
        cur_price = float(p_now.get(name) or (history[-1]["price"] if history else price_fc["value"]))
        # 价格对比基准用目标上市月的历史同期均价，避免拿旺季现价横向比较造成季节性误读
        target_month = int(labels[target_idx][5:7])
        same_month = [h["price"] for h in history if int(h["ym"][5:7]) == target_month]
        base_price = (sum(same_month) / len(same_month)) if same_month else cur_price
        price_change = (price_fc["value"] - base_price) / base_price if base_price else 0.0
        width = (price_fc["high"] - price_fc["low"]) / price_fc["value"] if price_fc["value"] else 0.0

        # 适宜品种评估：地形/设施 40% + 温度 25% + 季节 20% + 土壤 15%，病虫害单独扣分
        # 温度按生长季气候评分（含设施保温折算），当前天气只作操作提示
        gap = agronomy.months_until(plant_months, current_month)
        temp = agronomy.temperature_score(
            prof.get("band"), category, plant_months, harvest_months,
            prof.get("mode"), current_month, actual_temp, indoor_temp, actual_src)
        temp_s, temp_note = temp["score"], temp["note"]
        season_s, season_note = agronomy.season_score(gap)
        soil_s, soil_src, soil_note = agronomy.soil_score(category, soil_ph)
        dis_pen, dis_note = agronomy.disease_risk(
            category, target_month, prof.get("mode"))
        eval_score = (0.40 * suit["plotScore"] + 0.25 * temp_s
                      + 0.20 * season_s + 0.15 * soil_s - dis_pen)
        if suit["blocked"]:
            grade = "暂不适宜"
        elif eval_score >= 82:
            grade = "高度适宜"
        elif eval_score >= 60:
            grade = "条件适宜"
        else:
            grade = "暂不适宜"
        limit_note = _limit_note(suit, temp_s, temp_note, soil_s, soil_src,
                                 soil_note, dis_note, season_note)
        rec = rec_map.get(name, {})
        volatility = float(rec.get("volatility") or width * 0.5)
        popularity = int(rec.get("popularity") or 3)

        market_score = _clamp(50 + 40 * math.tanh(supply_growth * 1.5) + 8 * (popularity - 3))
        profit_score = _clamp(50 + 50 * math.tanh(price_change * 2.0))
        risk = _clamp(0.45 * min(100.0, volatility * 320)
                      + 0.25 * min(100.0, width * 220)
                      + 0.20 * min(100.0, max(0.0, supply_growth) * 180)
                      + 0.10 * (70 if popularity <= 2 else 20))
        confidence = round(_clamp(40 * completeness / 100.0
                                  + max(0.0, min(1.0, (0.15 - wape) / 0.12)) * 30
                                  + min(1.0, len(history) / 24.0) * 30))
        score = (0.35 * eval_score + 0.25 * market_score
                 + 0.25 * profit_score + 0.15 * (100 - risk))

        window_state = season_note

        # 设施育苗：整个建议播种期前推 1 个月作为育苗期
        nursery_months = []
        if not mode_open:
            nursery_months = agronomy.month_window(
                agronomy.shift_month(plant_months[0], -1),
                agronomy.shift_month(plant_months[-1], -1))

        price_tag = "价格波动低" if volatility < 0.08 else ("价格波动中" if volatility < 0.14 else "价格波动高")
        # 供给信号结合价格方向：只有量增且价格走弱才判定为供给偏多
        if supply_growth > 0.15 and price_change <= 0.02:
            supply_text, supply_tag = "供给偏多", "上市期供给偏多，价格承压"
        elif supply_growth > 0.15:
            supply_text, supply_tag = "量价齐升", "上市期量价齐升"
        elif supply_growth < -0.10:
            supply_text, supply_tag = "供给偏紧", "上市期供给偏紧"
        else:
            supply_text, supply_tag = "供需平稳", "上市期供需平稳"

        items.append({
            "name": name,
            "category": category,
            "grade": grade,
            "suitStatus": grade,
            "suitNotes": suit["notes"],
            "deductions": suit["deductions"],
            "suitScore": suit["score"],
            "blocked": suit["blocked"],
            "evalScore": eval_score,
            "tempScore": temp_s,
            "tempNote": temp_note,
            "tempTodayText": temp["todayText"],
            "tempTodayShort": temp["todayShort"],
            "seasonTempText": "约 %.1f℃" % temp["seasonTemp"],
            "seasonScore": season_s,
            "soilScore": soil_s,
            "soilSource": soil_src,
            "soilNote": soil_note,
            "diseasePenalty": dis_pen,
            "diseaseNote": dis_note,
            "limitNote": limit_note,
            "plantMonths": plant_months,
            "harvestMonths": harvest_months,
            "openPlantMonths": open_crop["plant"],
            "openHarvestMonths": open_crop["harvest"],
            "nurseryMonths": nursery_months,
            "windowState": window_state,
            "gap": gap,
            "targetYm": labels[target_idx],
            "targetIndex": target_idx,
            "priceLow": price_fc["low"],
            "priceHigh": price_fc["high"],
            "priceMid": price_fc["value"],
            "basePrice": base_price,
            "curPrice": cur_price,
            "priceChange": price_change,
            "supplyGrowth": supply_growth,
            "supplyText": supply_text,
            "volumeWan": vol_fc["value"] / 1e4,
            "volatility": volatility,
            "popularity": popularity,
            "confidence": confidence,
            "risk": risk,
            "marketScore": market_score,
            "profitScore": profit_score,
            "score": score,
            "riskTags": [price_tag, supply_tag] + (["预测区间较宽"] if width > 0.28 else []),
            "advice": rec.get("advice") or "",
        })
    return items, labels, current_month, completeness


def _reason_text(item):
    """推荐理由：农时 + 上市期价格 + 上市期供给，避免只给一个分数。"""
    month = int(item["targetYm"][5:7])
    parts = [item["windowState"]]
    change = item["priceChange"]
    if change >= 0.005:
        parts.append("%d 月上市期预测均价较近两年同期高 %.1f%%" % (month, change * 100))
    elif change <= -0.005:
        parts.append("%d 月上市期预测均价较近两年同期低 %.1f%%" % (month, abs(change) * 100))
    else:
        parts.append("%d 月上市期预测均价与近两年同期基本持平" % month)
    growth = item["supplyGrowth"]
    if growth >= 0.15:
        parts.append("上市期成交量预计增加 %.0f%%，注意集中上市" % (growth * 100))
    elif growth <= -0.10:
        parts.append("上市期成交量预计减少 %.0f%%，供给偏紧" % (abs(growth) * 100))
    else:
        parts.append("上市期成交量与近一年基本持平")
    return "；".join(parts)


def _card(item, level=""):
    """决策项转页面卡片字段。"""
    name = item["name"]
    img_path = os.path.join(ROOT, "static", "vegImg", name + ".jpg")
    grade_class = {"高度适宜": "good", "条件适宜": "warn", "暂不适宜": "bad"}.get(item["grade"], "mid")
    card = dict(item)
    card.update({
        "level": level,
        "gradeClass": grade_class,
        "img": ("/static/vegImg/%s.jpg" % name) if os.path.exists(img_path) else "",
        "scoreText": "%.2f" % item["score"],
        "scoreBreakdown": [
            {"label": "地块适宜性", "weight": "35%", "value": round(item["suitScore"])},
            {"label": "市场需求", "weight": "25%", "value": round(item["marketScore"])},
            {"label": "收益潜力", "weight": "25%", "value": round(item["profitScore"])},
            {"label": "种植风险", "weight": "15%", "value": round(100 - item["risk"])},
        ],
        "confidenceLabel": "高" if item["confidence"] >= 75 else ("中" if item["confidence"] >= 50 else "低"),
        "confidenceDesc": "档案完整度、历史覆盖与模型回测综合评估",
        "plantText": agronomy.window_label(item["plantMonths"]),
        "harvestText": agronomy.window_label(item["harvestMonths"]),
        "nurseryText": "" if agronomy.window_label(item["nurseryMonths"]) == "—"
                        else agronomy.window_label(item["nurseryMonths"]),
        "todayShort": item["tempTodayShort"] or "暂无实测",
        "todayText": item["tempTodayText"],
        "seasonTempText": item["seasonTempText"],
        "tempRangeText": "%.0f—%.0f℃" % agronomy.CATEGORY_TEMP.get(item["category"], (15, 25)),
        "tempNoteText": item["tempNote"],
        "openPlantText": agronomy.window_label(item["openPlantMonths"]),
        "openHarvestText": agronomy.window_label(item["openHarvestMonths"]),
        "targetText": item["targetYm"],
        "priceText": "%s—%s" % (_money(item["priceLow"]), _money(item["priceHigh"])),
        "priceChangeText": "%+.1f%%" % (item["priceChange"] * 100),
        "priceUp": item["priceChange"] >= 0.005,
        "priceDown": item["priceChange"] <= -0.005,
        "suitText": "；".join(item["suitNotes"][:2]) or "地块条件与品种要求基本匹配",
        "deductText": "、".join("%s %d" % (d["label"], d["value"]) for d in item["deductions"]) or "无扣分项",
        "volumeText": "%.1f 万公斤" % item["volumeWan"],
        "supplyPercent": "%.1f%%" % (item["supplyGrowth"] * 100),
        "reason": _reason_text(item),
        "predictUrl": "/myApp/predict/?veg=" + quote(name),
        "marketUrl": "/myApp/marketAnalysis/?veg=" + quote(name),
    })
    return card


def _load_profile(request):
    """读取当前地块条件（会话内保存，多地块可切换）；水源默认视为够用，不参与计算。"""
    plots = request.session.get("farm_plots")
    if not isinstance(plots, dict) or not plots:
        plots = {agronomy.DEFAULT_PROFILE["plotName"]: dict(agronomy.DEFAULT_PROFILE)}
    current = request.session.get("farm_plot")
    if current not in plots:
        current = next(iter(plots))
    prof = dict(plots[current])
    prof.pop("irrigation", None)
    return plots, current, prof


def _market_detail(name, prof):
    """单品种目标上市期市场分析数据，供首页分析与接口共用。"""
    series = _forecasts()["series"].get(name)
    window = _harvest_windows(_dataset()).get(name)
    if not series or not window:
        return None
    labels = [r["ym"] for r in next(iter(_forecasts()["series"].values()))["priceForecast"]]
    category = series.get("category") or "叶菜"
    shift = agronomy.harvest_shift(prof)
    crop = agronomy.crop_windows(category, window["start"], window["end"], shift)
    harvest_months = crop["harvest"]
    reachable = [(i, r["value"]) for i, r in enumerate(series["priceForecast"])
                 if int(r["ym"][5:7]) in harvest_months and i + 1 >= crop["cycle"]]
    if reachable:
        target_idx = reachable[0][0]
    else:
        in_season = [(i, r["value"]) for i, r in enumerate(series["priceForecast"])
                     if int(r["ym"][5:7]) in harvest_months]
        target_idx = max(in_season, key=lambda x: x[1])[0] if in_season else 0
    price_fc = series["priceForecast"][target_idx]
    vol_fc = series["volumeForecast"][target_idx]
    history = series.get("history") or []
    recent = history[-12:]
    avg_vol = sum(h["volume"] for h in recent) / max(len(recent), 1)
    growth = (vol_fc["value"] / avg_vol - 1) if avg_vol else 0.0
    target_month = int(labels[target_idx][5:7])
    same_month = [h["price"] for h in history if int(h["ym"][5:7]) == target_month]
    base_price = (sum(same_month) / len(same_month)) if same_month else 0.0
    change = (price_fc["value"] - base_price) / base_price if base_price else 0.0
    if growth > 0.15 and change <= 0.02:
        supply = "供给偏多，价格承压"
    elif growth > 0.15:
        supply = "量价齐升，需求同步走强"
    elif growth < -0.10:
        supply = "供给偏紧，价格有支撑"
    else:
        supply = "供需基本平稳"

    hist_labels = [h["ym"] for h in history]
    fc_labels = [r["ym"] for r in series["priceForecast"]]
    nxt = len(hist_labels) - 1
    return {
        "name": name,
        "category": category,
        "targetYm": labels[target_idx],
        "targetIndex": len(hist_labels) + target_idx,
        "labels": hist_labels + fc_labels,
        "historyPrice": [h["price"] for h in history],
        "forecastPrice": [None] * nxt + [history[-1]["price"] if history else None]
                          + [r["value"] for r in series["priceForecast"]],
        "lowPrice": [None] * nxt + [None] + [r["low"] for r in series["priceForecast"]],
        "highPrice": [None] * nxt + [None] + [r["high"] for r in series["priceForecast"]],
        "volume": [round(h["volume"] / 1e4, 1) for h in history]
                  + [round(r["value"] / 1e4, 1) for r in series["volumeForecast"]],
        "priceText": "%s—%s 元/公斤" % (_money(price_fc["low"]), _money(price_fc["high"])),
        "changeText": "%+.1f%%" % (change * 100),
        "changeUp": change >= 0.005,
        "changeDown": change <= -0.005,
        "volumeText": "%.1f 万公斤" % (vol_fc["value"] / 1e4),
        "growthText": "%+.1f%%" % (growth * 100),
        "supplyText": supply,
        "baseText": "%s 同期均价 %s 元/公斤" % (target_month, _money(base_price) if base_price else "—"),
        "windowText": "%s 上市，当前地块预计播期 %s" % (
            agronomy.window_label(harvest_months), agronomy.window_label(crop["plant"])),
    }


def market_detail_api(request):
    """按品种返回目标上市期市场分析数据（首页交互用）。"""
    user = _user(request)
    if not user:
        return JsonResponse({"ok": False, "message": "请先登录"}, status=403)
    _, _, prof = _load_profile(request)
    detail = _market_detail((request.GET.get("veg") or "").strip(), prof)
    if not detail:
        return JsonResponse({"ok": False, "message": "品种不存在或缺少数据"})
    return JsonResponse({"ok": True, "data": detail})


def _weather_for_district(district):
    """当前天气取值：实时缓存 → 实时接口（限时 2.5 秒）→ 与前端一致的气候参考值。

    保证推荐卡「当前天气」与「种植区域 · 当前气象」用的是同一套数据，避免两处温度对不上。
    """
    from django.core.cache import cache
    try:
        for row in cache.get("cq_weather_live") or []:
            if row.get("name") == district:
                return row.get("temperature"), "气象"
        one = cache.get("cq_weather_one_%s" % district)
        if isinstance(one, dict):
            return one.get("temperature"), "气象"
        if one is not None:
            return one, "气象"
    except Exception:
        pass

    try:
        from myApp.views import CQ_DISTRICTS
        coord = next((d for d in CQ_DISTRICTS if d[0] == district), None)
        if coord:
            import requests
            sess = requests.Session()
            sess.trust_env = False
            sess.proxies = {}
            url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
                   "&current=temperature_2m&timezone=Asia%%2FShanghai" % (coord[2], coord[1]))
            resp = sess.get(url, timeout=2.5)
            t = (resp.json().get("current") or {}).get("temperature_2m")
            if t is not None:
                cache.set("cq_weather_one_%s" % district, float(t), 600)
                return float(t), "气象"
    except Exception:
        pass

    try:
        from myApp.views import _cq_estimate_weather
        for row in _cq_estimate_weather():
            if row.get("name") == district:
                return row.get("temperature"), "气候参考"
    except Exception:
        pass
    return None, ""


def portal(request):
    """平台首页（综合入口）：首次进入先选种植情况，确认后进入首页。"""
    user = _user(request)
    if not user:
        return redirect("/myApp/login/")

    if request.GET:
        changed = _save_profile(request)
        if changed or request.GET.get("confirm") == "1":
            return redirect("/myApp/portal/")

    plots, current_plot, prof = _load_profile(request)
    from myApp.views import CQ_DISTRICTS

    if not request.session.get("farm_confirmed"):
        return render(request, "home_select.html", {
            "userInfo": user,
            "active": "portal",
            "select_action": "/myApp/portal/",
            "farm_confirm_url": "/myApp/portal/",
            "profile": prof,
            "districts": [d[0] for d in CQ_DISTRICTS],
            "band_options": agronomy.ELEVATION_BANDS,
            "mode_options": agronomy.CULTIVATION_MODES,
            "terrain_options": agronomy.TERRAIN_OPTIONS,
        })

    band = agronomy.band_by_key(prof.get("band"))
    mode = agronomy.mode_by_key(prof.get("mode"))
    terrain = agronomy.terrain_by_key(prof.get("terrain"))

    df = _dataset()
    latest_ym = df["ym"].max()
    prev_ym = latest_ym - pd.DateOffset(months=1)
    latest_label = latest_ym.strftime("%Y-%m")
    cur_rows = df[df["ym"] == latest_ym]
    prev_rows = df[df["ym"] == prev_ym]

    # 核心数据：本月蔬菜均价、成交量（环比上月）
    avg_price = float(cur_rows["avgPrice"].mean()) if len(cur_rows) else 0.0
    prev_price = float(prev_rows["avgPrice"].mean()) if len(prev_rows) else avg_price
    price_delta = (avg_price - prev_price) / prev_price if prev_price else 0.0
    total_vol = float(cur_rows["volume"].sum()) if len(cur_rows) else 0.0
    prev_vol = float(prev_rows["volume"].sum()) if len(prev_rows) else total_vol
    vol_delta = (total_vol - prev_vol) / prev_vol if prev_vol else 0.0

    def _kpi_delta(delta):
        if delta > 0.0005:
            return {"dir": "up", "text": "↑ %.1f%%" % (delta * 100)}
        if delta < -0.0005:
            return {"dir": "down", "text": "↓ %.1f%%" % (abs(delta) * 100)}
        return {"dir": "flat", "text": "持平"}

    # 硬件采集（土壤 pH / 大棚温度）与当前气温：与蔬菜种植推荐页同口径
    soil_ph = indoor_temp = None
    try:
        from myApp import mqtt_service
        soil = mqtt_service.get_latest_soil_data() or {}
        raw_ph = soil.get("ph")
        if raw_ph not in (None, "", 0):
            soil_ph = float(raw_ph)
        raw_temp = soil.get("temperature")
        if raw_temp not in (None, "", 0):
            indoor_temp = float(raw_temp)
    except Exception:
        soil_ph = indoor_temp = None

    actual_temp, actual_src = _weather_for_district(prof.get("district"))

    fc = _forecasts()
    recs = _recommendations()["items"]
    items, _, current_month, completeness = _decision_items(
        df, prof, recs, fc, latest_ym, soil_ph=soil_ph,
        actual_temp=actual_temp, indoor_temp=indoor_temp, actual_src=actual_src)
    eligible = [x for x in items if x["grade"] != "暂不适宜"]
    high = [x for x in items if x["grade"] == "高度适宜"]
    conditional = [x for x in items if x["grade"] == "条件适宜"]
    blocked = [x for x in items if x["grade"] == "暂不适宜"]
    recommended = []
    for x in sorted(eligible, key=lambda i: i["score"], reverse=True)[:4]:
        card = _card(x, "首选推荐")
        card["scoreText"] = "%.0f 分" % x["score"]
        recommended.append(card)

    # 市场行情概览：近 12 个月全市均价走势 + 本月环比领涨 / 领跌榜
    monthly = df.groupby("ym").agg(price=("avgPrice", "mean")).reset_index().sort_values("ym")
    recent = monthly.tail(12)
    trend_data = {
        "labels": [d.strftime("%Y-%m") for d in recent["ym"]],
        "values": [round(float(v), 2) for v in recent["price"]],
    }

    cur_map = cur_rows.dropna(subset=["avgPrice"]).set_index("name")["avgPrice"].to_dict()
    prev_map = prev_rows.dropna(subset=["avgPrice"]).set_index("name")["avgPrice"].to_dict()
    movers = []
    for name, price in cur_map.items():
        base = prev_map.get(name)
        if not base:
            continue
        change = (float(price) - float(base)) / float(base)
        movers.append({
            "name": name,
            "price": "%.2f" % float(price),
            "change": change,
            "pct": "%.1f%%" % (abs(change) * 100),
            "dir": "up" if change > 0 else ("down" if change < 0 else "flat"),
        })
    movers_up = sorted([m for m in movers if m["change"] > 0.0005],
                       key=lambda m: m["change"], reverse=True)[:3]
    movers_down = sorted([m for m in movers if m["change"] < -0.0005],
                         key=lambda m: m["change"])[:3]

    now = datetime.now()
    today_text = "%d年%d月%d日 周%s" % (
        now.year, now.month, now.day, "一二三四五六日"[now.weekday()])
    weather_temp_text = "%.1f" % actual_temp if actual_temp is not None else "--"

    quick_links = [
        {"href": "/myApp/table/", "icon": "ti-layout-list-thumb", "title": "行情列表",
         "desc": "查看重庆各区县蔬菜行情与价格明细"},
        {"href": "/myApp/predict/", "icon": "ti-calendar", "title": "销量预测",
         "desc": "预测未来销量走势，合理安排种植规模"},
        {"href": "/myApp/chat/", "icon": "ti-comments", "title": "智能助手",
         "desc": "农蛙智能助手，随时解答种植与行情问题"},
        {"href": "/myApp/dashboard/", "icon": "ti-bar-chart", "title": "可视化大屏",
         "desc": "全屏数据大屏，总览气象、环境与市场"},
    ]

    return render(request, "portal.html", {
        "userInfo": user,
        "active": "portal",
        "profile": prof,
        "band": band,
        "mode": mode,
        "terrain": terrain,
        "today_text": today_text,
        "weather_temp_text": weather_temp_text,
        "latest_label": latest_label,
        "kpi_price": "%.2f" % avg_price,
        "kpi_price_delta": _kpi_delta(price_delta),
        "kpi_volume": ("%.1f" % (total_vol / 1e7)) if total_vol else "--",
        "kpi_volume_delta": _kpi_delta(vol_delta),
        "kpi_eligible": len(eligible),
        "kpi_total": len(items),
        "kpi_high": len(high),
        "kpi_conditional": len(conditional),
        "grade_blocked": len(blocked),
        "trend_data": trend_data,
        "movers_up": movers_up,
        "movers_down": movers_down,
        "recommended": recommended,
        "quick_links": quick_links,
    })


def home(request):
    user = _user(request)
    if not user:
        return redirect("/myApp/login/")

    if request.GET and _save_profile(request):
        return redirect("/myApp/home/")

    plots, current_plot, prof = _load_profile(request)
    from myApp.views import CQ_DISTRICTS

    # 首次进入先选种植情况，选完才渲染首页
    if not request.session.get("farm_confirmed"):
        return render(request, "home_select.html", {
            "userInfo": user,
            "active": "home",
            "profile": prof,
            "districts": [d[0] for d in CQ_DISTRICTS],
            "band_options": agronomy.ELEVATION_BANDS,
            "mode_options": agronomy.CULTIVATION_MODES,
            "terrain_options": agronomy.TERRAIN_OPTIONS,
        })

    band = agronomy.band_by_key(prof.get("band"))
    mode = agronomy.mode_by_key(prof.get("mode"))

    df = _dataset()
    latest_ym = df["ym"].max()
    fc = _forecasts()
    recs = _recommendations()["items"]
    # 土壤实测（MQTT 传感器）：有数据才参与土壤评分，没有则按中性估计
    soil_ph = None
    soil_humidity = None
    indoor_temp = None
    air_humidity = None
    try:
        from myApp import mqtt_service
        soil = mqtt_service.get_latest_soil_data() or {}
        raw_ph = soil.get("ph")
        if raw_ph not in (None, "", 0):
            soil_ph = float(raw_ph)
        raw_humidity = soil.get("humidity")
        if raw_humidity not in (None, "", 0):
            soil_humidity = float(raw_humidity)
        raw_temp = soil.get("temperature")
        if raw_temp not in (None, "", 0):
            indoor_temp = float(raw_temp)
        raw_air = soil.get("air_humidity")
        if raw_air not in (None, "", 0):
            air_humidity = float(raw_air)
    except Exception:
        soil_ph = None
        soil_humidity = None
        indoor_temp = None
        air_humidity = None

    # 种植区域底部数据框：土壤湿度与酸碱度（传感器未接入时显示「未接入」）
    soil_humidity_text = "未接入" if soil_humidity is None else "%.0f%%" % soil_humidity
    if soil_ph is None:
        soil_ph_value, soil_ph_hint = "未接入", ""
    else:
        if soil_ph < 6.0:
            hint = "偏酸"
        elif soil_ph > 7.0:
            hint = "偏碱"
        else:
            hint = "适宜"
        soil_ph_value, soil_ph_hint = "pH %.1f" % soil_ph, hint

    # 区县当前气温：实时缓存 → 实时接口（限时）→ 与前端一致的气候参考值
    actual_temp, actual_src = _weather_for_district(prof.get("district"))

    # 大棚温湿度：只取硬件监测（sensor1 温度 / sensor2 空气湿度），未接入时显示「未接入」
    if indoor_temp is None and air_humidity is None:
        air_text = "未接入"
    else:
        air_text = "%s · 湿度 %s" % (
            "—" if indoor_temp is None else "%.1f℃" % indoor_temp,
            "—" if air_humidity is None else "%.0f%%" % air_humidity)

    items, _, current_month, completeness = _decision_items(
        df, prof, recs, fc, latest_ym, soil_ph=soil_ph,
        actual_temp=actual_temp, indoor_temp=indoor_temp, actual_src=actual_src)

    eligible = [x for x in items if x["grade"] != "暂不适宜"]
    blocked = [x for x in items if x["grade"] == "暂不适宜"]
    high = [x for x in items if x["grade"] == "高度适宜"]
    conditional = [x for x in items if x["grade"] == "条件适宜"]

    # 三档推荐：首选（综合分前 4）· 稳健（风险最低的 4 个）· 重庆特色（特色品种 4 个）
    primary = sorted(eligible, key=lambda x: x["score"], reverse=True)[:4]
    primary_names = {x["name"] for x in primary}
    steady = sorted([x for x in eligible if x["name"] not in primary_names],
                    key=lambda x: (x["risk"], -x["score"]))[:4]
    steady_names = {x["name"] for x in steady}

    # 本地适宜品种三级分级（首页右栏）
    grade_panel = {
        "label": "适宜品种",
        "value": len(eligible),
        "total": len(items),
        "grades": [
            {"label": "高度适宜", "cls": "good", "value": len(high),
             "desc": "地形、温度、季节与土壤条件基本匹配，可直接推荐"},
            {"label": "条件适宜", "cls": "warn", "value": len(conditional),
             "desc": "能种，但温度、季节或土壤存在短板，需配套措施"},
            {"label": "暂不适宜", "cls": "bad", "value": len(blocked),
             "desc": "存在地块硬约束，或温度/季节明显不符"},
        ],
    }

    def _rank_note(item):
        return item.get("limitNote") or (
            item["suitNotes"][-1] if item["suitNotes"] else "地块条件与品种要求基本匹配")

    rank_rows = []
    for x in sorted(items, key=lambda x: x["score"], reverse=True):
        img_path = os.path.join(ROOT, "static", "vegImg", x["name"] + ".jpg")
        rank_rows.append({
            "name": x["name"],
            "grade": x["grade"],
            "gradeClass": {"高度适宜": "good", "条件适宜": "warn", "暂不适宜": "bad"}.get(x["grade"], "mid"),
            "scoreText": "%.0f 分" % x["score"],
            "note": _rank_note(x),
            "img": ("/static/vegImg/%s.jpg" % x["name"]) if os.path.exists(img_path) else "",
        })

    # 重庆特色品种：取适宜品种中的本地特色菜，优先不与前两档重复，凑满 4 个
    taken = primary_names | steady_names
    special_pool = []
    for sp in agronomy.SPECIALTY_CROPS:
        hit = next((x for x in items if x["name"] == sp["name"]), None)
        if hit:
            special_pool.append(dict(hit, area=sp["area"], note=sp["note"]))
    # 优先：适宜且未在前两档 → 适宜已展示 → 暂不适宜（保留本地特色展示，标签会标注）
    special_pool.sort(key=lambda x: (x["grade"] == "暂不适宜", x["name"] in taken, -x["score"]))
    special = special_pool[:4]

    tabs = [
        {"key": "primary", "label": "首选推荐", "note": "综合温度、季节、土壤、需求与收益排序的前 4 个品种",
         "cards": [_card(x, "首选推荐") for x in primary]},
        {"key": "steady", "label": "稳健种植", "note": "价格与供给波动较小，适合首次试种或稳定供货",
         "cards": [_card(x, "稳健种植") for x in steady]},
        {"key": "special", "label": "重庆特色", "note": "本地特色品种与主产区，示范数据待试点补充",
         "cards": [_card(x, "特色品种") for x in special]},
    ]
    # 两列一行：详情面板需要占据同排相邻卡片的整块区域
    for t in tabs:
        t["rows"] = [t["cards"][i:i + 2] for i in range(0, len(t["cards"]), 2)]

    # 品种横向对比：可切换的适宜品种指标，默认对比首选推荐前两个
    compare_items = []
    for x in sorted(eligible, key=lambda i: i["score"], reverse=True):
        img_path = os.path.join(ROOT, "static", "vegImg", x["name"] + ".jpg")
        compare_items.append({
            "name": x["name"],
            "category": x["category"],
            "grade": x["grade"],
            "img": ("/static/vegImg/%s.jpg" % x["name"]) if os.path.exists(img_path) else "",
            "score": round(x["score"], 1),
            "suitScore": round(x["suitScore"]),
            "marketScore": round(x["marketScore"]),
            "profitScore": round(x["profitScore"]),
            "risk": round(x["risk"]),
            "confidence": round(x["confidence"]),
            "confidenceLabel": "高" if x["confidence"] >= 75 else ("中" if x["confidence"] >= 50 else "低"),
            "suitText": "；".join(x["suitNotes"][:2]) or "地块条件与品种要求基本匹配",
            "plantText": agronomy.window_label(x["plantMonths"]),
            "harvestText": agronomy.window_label(x["harvestMonths"]),
            "targetText": x["targetYm"],
            "priceLow": round(x["priceLow"], 2),
            "priceHigh": round(x["priceHigh"], 2),
            "priceMid": round((x["priceLow"] + x["priceHigh"]) / 2, 2),
            "priceChange": round(x["priceChange"] * 100, 1),
            "volumeWan": round(x["volumeWan"], 1),
            "supplyGrowth": round(x["supplyGrowth"] * 100, 1),
        })
    compare_default = [c["name"] for c in compare_items[:2]]

    return render(request, "index.html", {
        "userInfo": user,
        "active": "home",
        "plots": [{"name": k} for k in plots],
        "currentPlot": current_plot,
        "profile": prof,
        "districts": [d[0] for d in CQ_DISTRICTS],
        "band_options": agronomy.ELEVATION_BANDS,
        "mode_options": agronomy.CULTIVATION_MODES,
        "terrain_options": agronomy.TERRAIN_OPTIONS,
        "terrain": agronomy.terrain_by_key(prof.get("terrain")),
        "band": band,
        "mode": mode,
        "gradePanel": grade_panel,
        "rankRows": rank_rows,
        "tabs": tabs,
        "eligibleCount": len(eligible),
        "blockedCount": len(blocked),
        "soilHumidity": soil_humidity_text,
        "soilPh": soil_ph_value,
        "soilPhHint": soil_ph_hint,
        "airText": air_text,
        "compareItems": compare_items,
        "compareDefault": compare_default,
    })


# 离线拼音表：覆盖当前数据集中出现的汉字，用于按拼音字母 A-Z 排序
_PINYIN = {
    "丝": "si", "乳": "ru", "仔": "zi", "他": "ta", "佛": "fo", "兰": "lan", "其": "qi", "冬": "dong",
    "凉": "liang", "刀": "dao", "包": "bao", "北": "bei", "南": "nan", "卜": "bo", "叶": "ye", "合": "he",
    "味": "wei", "四": "si", "土": "tu", "地": "di", "塔": "ta", "大": "da", "头": "tou", "姜": "jiang",
    "姬": "ji", "娃": "wa", "子": "zi", "季": "ji", "宝": "bao", "寒": "han", "小": "xiao", "山": "shan",
    "巴": "ba", "带": "dai", "干": "gan", "平": "ping", "心": "xin", "慈": "ci", "扁": "bian", "手": "shou",
    "折": "zhe", "掌": "zhang", "救": "jiu", "新": "xin", "木": "mu", "杏": "xing", "条": "tiao", "松": "song",
    "板": "ban", "果": "guo", "柿": "shi", "树": "shu", "根": "gen", "梗": "geng", "棕": "zong", "椒": "jiao",
    "毛": "mao", "水": "shui", "沙": "sha", "油": "you", "洋": "yang", "滑": "hua", "牛": "niu", "猪": "zhu",
    "猴": "hou", "玉": "yu", "珊": "shan", "珍": "zhen", "球": "qiu", "瑚": "hu", "瓜": "gua", "甘": "gan",
    "甜": "tian", "生": "sheng", "白": "bai", "百": "bai", "皮": "pi", "盖": "gai", "盘": "pan", "秀": "xiu",
    "秋": "qiu", "空": "kong", "竹": "zhu", "笋": "sun", "米": "mi", "类": "lei", "紫": "zi", "红": "hong",
    "绣": "xiu", "羊": "yang", "羽": "yu", "耳": "er", "肚": "du", "肝": "gan", "胡": "hu", "腿": "tui",
    "芋": "yu", "芝": "zhi", "芥": "jie", "芦": "lu", "花": "hua", "芹": "qin", "芽": "ya", "苋": "xian",
    "苏": "su", "苔": "tai", "苕": "shao", "苗": "miao", "苦": "ku", "茄": "qie", "茎": "jing", "茭": "jiao",
    "茶": "cha", "茸": "rong", "荇": "xing", "草": "cao", "荠": "ji", "荪": "sun", "药": "yao", "荷": "he",
    "莲": "lian", "莴": "wo", "菇": "gu", "菌": "jun", "菜": "cai", "菠": "bo", "菱": "ling", "萝": "luo",
    "葛": "ge", "葫": "hu", "葱": "cong", "葵": "kui", "蒜": "suan", "蓝": "lan", "蓬": "peng", "蕨": "jue",
    "薄": "bao", "薯": "shu", "藕": "ou", "藠": "jiao", "蘑": "mo", "虎": "hu", "虫": "chong", "蚕": "can",
    "蛋": "dan", "衣": "yi", "西": "xi", "角": "jiao", "调": "tiao", "豆": "dou", "豌": "wan", "贡": "gong",
    "赤": "chi", "辣": "la", "迭": "die", "迷": "mi", "金": "jin", "针": "zhen", "银": "yin", "雪": "xue",
    "露": "lu", "青": "qing", "面": "mian", "韭": "jiu", "颠": "dian", "香": "xiang", "马": "ma", "魔": "mo",
    "鲍": "bao", "鲜": "xian", "鸡": "ji", "鹅": "e", "鹿": "lu", "麦": "mai", "麻": "ma", "黄": "huang",
    "齿": "chi",
    "人": "ren", "儿": "er", "嫩": "nen", "尖": "jian", "彩": "cai", "无": "wu",
    "瓠": "hu", "筋": "jin", "美": "mei", "老": "lao", "茼": "tong", "蒿": "hao",
    "豇": "jiang", "长": "chang",
}

# 多音字：仅"芥蓝"读 gài lán，其余"芥"读 jiè
_NAME_PINYIN = {"芥蓝": "gai lan"}


def _cn_key(text):
    """中文按拼音（字母 A-Z）排序键。"""
    text = str(text)
    if text in _NAME_PINYIN:
        return _NAME_PINYIN[text]
    return " ".join(_PINYIN.get(ch, ch) for ch in text)


def _veg_options():
    df = _dataset()
    latest = df[df["ym"] == df["ym"].max()]
    rows = latest[["name", "category"]].drop_duplicates()
    items = [
        {
            "name": r["name"],
            "category": r["category"],
            "img": "/static/vegImg/%s.jpg" % r["name"],
        }
        for _, r in rows.iterrows()
    ]
    # 品类：按拼音 A-Z，含"其他"的品类排最后
    categories = sorted(
        {i["category"] for i in items},
        key=lambda c: ("其他" in str(c), _cn_key(c)),
    )
    order = {c: idx for idx, c in enumerate(categories)}
    # 品种：先按字数少的在前，再按拼音 A-Z
    items.sort(key=lambda i: (order[i["category"]], len(i["name"]), _cn_key(i["name"])))
    return items


def _eval_view(m):
    """模型评估指标的页面展示格式。"""
    return {
        "wape": "%.1f%%" % (m.get("wape", 0) * 100),
        "mape": "%.1f%%" % (m.get("mape", 0) * 100),
        "mae": "{:,.2f}".format(m.get("mae", 0)),
        "rmse": "{:,.2f}".format(m.get("rmse", 0)),
        "r2": "%.3f" % m.get("r2", 0),
        "testRows": m.get("testRows", 0),
    }


def sales_page(request):
    user = _user(request)
    if not user:
        return redirect("/myApp/login/")
    recs = _recommendations()["items"]
    fc = _forecasts()
    return render(request, "predict.html", {
        "userInfo": user,
        "active": "sales",
        "veg_options": _veg_options(),
        "default_veg": request.GET.get("veg") or (recs[0]["name"] if recs else ""),
        "metrics": fc["metrics"]["volume"],
        "eval_metrics": _eval_view(fc["metrics"]["volume"]),
    })


def market_page(request):
    user = _user(request)
    if not user:
        return redirect("/myApp/login/")
    recs = _recommendations()["items"]
    fc = _forecasts()
    return render(request, "marketAnalysis.html", {
        "userInfo": user,
        "active": "market",
        "veg_options": _veg_options(),
        "default_veg": request.GET.get("veg") or (recs[0]["name"] if recs else ""),
        "metrics": fc["metrics"]["price"],
        "eval_metrics": _eval_view(fc["metrics"]["price"]),
    })


def _read_months(request, default=6):
    try:
        months = int(request.GET.get("months", default))
    except (TypeError, ValueError):
        months = default
    return max(1, min(12, months))


def _fmt_num(value, digits=0):
    if digits:
        return ("{:,.%df}" % digits).format(value)
    return "{:,.0f}".format(value)


def _pct_text(delta):
    return "%s %.1f%%" % ("上升" if delta >= 0 else "下降", abs(delta) * 100)


def _range_ratio(forecast):
    ratios = [((f["high"] - f["low"]) / f["value"]) for f in forecast if f.get("value")]
    return sum(ratios) / len(ratios) if ratios else 0.0


def _plant_advice(veg, item, area=3.0, forward=None, history=None):
    """种植建议：播期、温度、土壤、病害，并按地块面积给出规模建议。"""
    category = item.get("category") or "叶菜"
    window = _harvest_windows(_dataset()).get(veg) or {"start": 1, "end": 12}
    crop = agronomy.crop_windows(category, window["start"], window["end"],
                                 agronomy.harvest_shift(agronomy.DEFAULT_PROFILE))
    plant = crop["plant"]
    harvest = crop["harvest"]
    cycle = crop["cycle"]
    now_month = datetime.now().month
    gap = agronomy.months_until(plant, now_month)
    in_season = now_month in plant
    lo, hi = agronomy.CATEGORY_TEMP.get(category, (15, 25))
    ph_lo, ph_hi = agronomy.CATEGORY_PH.get(category, (6.0, 7.0))
    dis_months, dis_note = agronomy.CATEGORY_DISEASE.get(
        category, ((6, 7), "注意常见病虫害"))
    plant_text = agronomy.window_label(plant)
    harvest_text = agronomy.window_label(harvest)
    season_temp = agronomy.month_climate_temp("mid", plant[0])

    # 规模建议：未来需求（销量）6 成 + 价格走势 4 成，幅度限制在 ±15%
    forward = forward or item["volumeForecast"][:6]
    history = history or []
    recent = history[-3:]
    recent_vol = sum(h["volume"] for h in recent) / max(len(recent), 1)
    pred_vol = sum(f["value"] for f in forward) / max(len(forward), 1)
    vol_growth = (pred_vol - recent_vol) / recent_vol if recent_vol else 0.0
    prices = [h["price"] for h in history]
    last_price = prices[-1] if prices else 0.0
    fc_price = item["priceForecast"][:max(len(forward), 1)]
    pred_price = sum(f["value"] for f in fc_price) / max(len(fc_price), 1)
    price_growth = (pred_price - last_price) / last_price if last_price else 0.0
    factor = max(-0.15, min(0.15, 0.6 * vol_growth + 0.4 * price_growth))
    target = max(0.1, area * (1 + factor))
    low_s = max(0.1, target * 0.95)
    high_s = target * 1.05
    if factor > 0.03:
        scale_word = "适度扩大"
    elif factor < -0.03:
        scale_word = "适度收缩"
    else:
        scale_word = "维持现有规模"
    scale_text = ("%.1f—%.1f 亩" % (low_s, high_s)) if high_s - low_s >= 0.1 else ("%.1f 亩" % target)
    scale_hint = "现有 %g 亩 · %s" % (area, scale_word)
    if abs(factor) >= 0.03:
        scale_hint += "约 %d%%" % abs(round(factor * 100))

    if in_season:
        level = "适播期"
        conclusion = ("当前 %d 月正处在%s的播种期（%s），可以整地播种，"
                      "播后注意保温保湿。" % (now_month, veg, plant_text))
    elif gap <= 2:
        level = "备耕期"
        conclusion = ("距%s最佳播种期（%s）还有 %d 个月，建议先备种、深翻整地并施足基肥。" % (
            veg, plant_text, gap))
    else:
        level = "规划期"
        conclusion = ("%s的最佳播种期为 %s，当前 %d 月可先安排轮作与地块休整，"
                      "再按播期倒排育苗。" % (veg, plant_text, now_month))

    conclusion += "结合需求和价格走势，建议规模 %s（现有 %g 亩）。" % (scale_text, area)

    tiles = [
        {"icon": "calendar", "label": "推荐播种", "value": plant_text,
         "hint": "当前处于播期" if in_season else "距播期约 %d 个月" % gap},
        {"icon": "sprout", "label": "预计上市", "value": harvest_text,
         "hint": "生长期约 %d 个月" % cycle},
        {"icon": "shield", "label": "病害高发",
         "value": "、".join("%d 月" % m for m in dis_months),
         "hint": dis_note, "warn": True},
        {"icon": "scale", "label": "建议规模", "value": scale_text, "hint": scale_hint},
    ]
    tips = [
        {"label": "播期安排",
         "text": ("当前可直接播种，建议在 %s 内分批下种，避免集中上市。" % plant_text)
                 if in_season
                 else ("建议在 %s 播种；从现在起倒排育苗，提前 25—30 天准备苗床。" % plant_text)},
        {"label": "规模与分批",
         "text": ("按未来需求%s、价格%s，建议规模 %s（现有 %g 亩）；首批先种约 %.1f 亩，"
                  "分 2—3 批下种，走货顺利再补种。" % (
                      _pct_text(vol_growth), _pct_text(price_growth), scale_text, area,
                      target * 0.3))},
        {"label": "温光管理",
         "text": ("生长期适温 %d—%d℃，播期月均温约 %.0f℃；低温时用地膜或小拱棚保温，"
                  "晴天中午及时通风。" % (lo, hi, season_temp))},
        {"label": "土壤肥水",
         "text": ("适宜土壤 pH %.1f—%.1f；播前深翻 20—25 厘米，每亩施腐熟有机肥 "
                  "1500—2000 公斤，生长期保持土壤湿润不积水。" % (ph_lo, ph_hi))},
        {"label": "病害防控",
         "text": "%s；建议与非同科作物轮作 2 年以上，控制田间湿度，发现病株及时清除。" % dis_note},
    ]
    return {"level": level, "conclusion": conclusion, "tiles": tiles, "points": tips}


def _market_advice(history, forecast, latest, mom, yoy, months):
    points = []
    points.append({
        "label": "当前行情",
        "text": "最新月均价 %.2f 元/公斤，环比%s，同比%s。" % (latest, _pct_text(mom), _pct_text(yoy)),
    })
    fc_avg = sum(f["value"] for f in forecast) / max(len(forecast), 1)
    diff = (fc_avg - latest) / latest if latest else 0
    trend = "上行" if diff > 0.05 else ("走弱" if diff < -0.05 else "平稳")
    points.append({
        "label": "走势判断",
        "text": "未来 %d 个月预测均价 %.2f 元/公斤，较现价%s，整体呈%s走势。" % (
            months, fc_avg, _pct_text(diff), trend),
    })

    peak = max(forecast, key=lambda x: x["value"])
    low = min(forecast, key=lambda x: x["value"])
    points.append({
        "label": "高价窗口",
        "text": "预计 %s 价格最高（%.2f 元/公斤），可优先在该时段集中出货。" % (peak["ym"], peak["value"]),
    })
    points.append({
        "label": "低价时段",
        "text": "预计 %s 价格最低（%.2f 元/公斤），建议避免在此阶段集中上市。" % (low["ym"], low["value"]),
    })

    rr = _range_ratio(forecast)
    level_text = "波动较小" if rr < 0.15 else ("波动中等" if rr < 0.3 else "波动较大")
    points.append({
        "label": "风险提示",
        "text": "预测区间平均宽度约为预测值的 %.0f%%，%s，建议分批出货以摊薄价格风险。" % (rr * 100, level_text),
    })

    if diff > 0.05:
        level = "看涨"
        conclusion = "综合判断：价格预期上行，可适当延后上市、提高优质品比例；同时关注天气与节假日对短期价格的扰动。"
    elif diff < -0.05:
        level = "看跌"
        conclusion = "综合判断：价格预期走弱，建议尽早出货、控制库存，并适度下调下一季种植规模。"
    else:
        level = "平稳"
        conclusion = "综合判断：价格总体平稳，建议按计划生产与销售，重点关注高价窗口的出货节奏。"
    return {"level": level, "points": points, "conclusion": conclusion}


def sales_api(request):
    if not _user(request):
        return JsonResponse({"success": False, "error": "未登录"}, status=403)
    veg = request.GET.get("veg", "")
    months = _read_months(request)
    item = _forecasts()["series"].get(veg)
    if not item:
        return JsonResponse({"success": False, "error": "未找到该品种"}, status=404)

    history = _history_full(veg)
    forecast = item["volumeForecast"][:months]
    _, _, prof = _load_profile(request)
    try:
        area = max(0.1, float(prof.get("area") or 3))
    except (TypeError, ValueError):
        area = 3.0
    advice = _plant_advice(veg, item, area, forecast, history)
    return JsonResponse({
        "success": True, "veg": veg, "months": months,
        "history": history, "forecast": forecast,
        "metrics": _forecasts()["metrics"]["volume"],
        "advice": advice["conclusion"],
        "adviceLevel": advice["level"],
        "advicePoints": advice["points"],
        "tiles": advice["tiles"],
    })


def market_api(request):
    if not _user(request):
        return JsonResponse({"success": False, "error": "未登录"}, status=403)
    veg = request.GET.get("veg", "")
    months = _read_months(request)
    item = _forecasts()["series"].get(veg)
    if not item:
        return JsonResponse({"success": False, "error": "未找到该品种"}, status=404)

    history = _history_full(veg)
    forecast = item["priceForecast"][:months]
    prices = [h["price"] for h in history]
    latest = prices[-1] if prices else 0
    mom = (prices[-1] - prices[-2]) / prices[-2] if len(prices) >= 2 and prices[-2] else 0
    yoy = (prices[-1] - prices[-13]) / prices[-13] if len(prices) >= 13 and prices[-13] else 0
    advice = _market_advice(history, forecast, latest, mom, yoy, months)
    fc_avg = sum(f["value"] for f in forecast) / max(len(forecast), 1)
    diff = (fc_avg - latest) / latest if latest else 0
    peak = max(forecast, key=lambda x: x["value"])
    low = min(forecast, key=lambda x: x["value"])
    tiles = [
        {"icon": "coin", "label": "最新价", "value": "%.2f 元/公斤" % latest,
         "hint": "环比%s" % _pct_text(mom)},
        {"icon": "trend", "label": "预测均价", "value": "%.2f 元/公斤" % fc_avg,
         "hint": "较现价%s" % _pct_text(diff)},
        {"icon": "up", "label": "高价窗口", "value": peak["ym"],
         "hint": "%.2f 元/公斤" % peak["value"]},
        {"icon": "down", "label": "低价窗口", "value": low["ym"],
         "hint": "%.2f 元/公斤" % low["value"], "warn": True},
    ]
    return JsonResponse({
        "success": True, "veg": veg, "months": months,
        "history": history, "forecast": forecast,
        "latest": latest, "mom": round(mom, 4), "yoy": round(yoy, 4),
        "metrics": _forecasts()["metrics"]["price"],
        "advice": advice["conclusion"],
        "adviceLevel": advice["level"],
        "advicePoints": advice["points"],
        "tiles": tiles,
    })


# ---------------- 农蛙问答：把农户的口语描述解析成地块条件 ----------------

_PROFILE_ASK = {
    "district": "地块在重庆哪个区县呀？说个名字就行，比如大渡口、江津。",
    "band": "海拔知道个大概吗？几百米，或者河谷、半山、高山，说个感觉就行。",
    "terrain": "地是平的，还是带点坡？拿不准也没关系。",
    "mode": "露天种，还是搭了小棚、大棚？",
}
_GREET_WORDS = ("你好", "您好", "哈喽", "hello", "hi", "在吗", "在么", "嗨")
_WHO_WORDS = ("你是谁", "你叫什么", "你能做什么", "你会什么", "怎么用", "怎么使用")
_THANKS_WORDS = ("谢谢", "感谢", "辛苦")


def _small_talk(text):
    """寒暄、问身份这类话不当成地块描述，先用聊天口吻接住。"""
    t = (text or "").strip().lower()
    if any(k in t for k in _WHO_WORDS):
        return ("我是农蛙，专门帮你把地块情况翻译成条件：区县、海拔、坡度、棚型。"
                "你随便说一句，我就帮你填好。")
    if any(k in t for k in _THANKS_WORDS):
        return "不客气，地块条件还有要补的，随时跟我说。"
    if len(t) <= 12 and any(k in t for k in _GREET_WORDS):
        return random.choice([
            "你好呀，我在。跟我说说地块吧，在哪个区县、坡不坡、露天还是搭棚？",
            "来啦。随便讲讲就行，像「我家在江津，坡地，露天种菜」，我就能帮你填。",
        ])
    return ""
_BAND_TEXT = {"low": "河谷", "mid": "半山", "high": "高山"}
_BAND_RANGE = {"low": "400 米以下", "mid": "400—800 米", "high": "800 米以上"}
_TERRAIN_TEXT = {"平地": "平地", "缓坡": "缓坡", "较陡坡": "陡坡"}
_MODE_TEXT = {"open": "露天", "simple": "小棚", "greenhouse": "大棚"}

# 按区县常见情况推断：主城沿江六区多为河谷，渝东北/渝东南山区多为高山，其余按半山
_DISTRICT_LOW = ("渝中区", "大渡口区", "江北区", "沙坪坝区", "九龙坡区", "南岸区")
_DISTRICT_HIGH = (
    "城口县", "巫溪县", "巫山县", "奉节县", "石柱土家族自治县", "武隆区",
    "彭水苗族土家族自治县", "酉阳土家族苗族自治县", "秀山土家族苗族自治县", "黔江区")


def _infer_profile_by_district(district):
    """农户说不清海拔/坡度/棚型时，按区县常见情况给出估计值。"""
    if district in _DISTRICT_HIGH:
        band = "high"
    elif district in _DISTRICT_LOW:
        band = "low"
    else:
        band = "mid"
    return {"band": band, "terrain": "缓坡", "mode": "open"}


def _district_names():
    from myApp.views import CQ_DISTRICTS
    return [d[0] for d in CQ_DISTRICTS]


def _rule_parse_profile(text):
    """关键词兜底解析：区县按名称匹配，海拔看米数或山地叫法，坡度与环境看常见说法。"""
    text = text or ""
    out = {}

    for name in sorted(_district_names(), key=len, reverse=True):
        base = name.rstrip("区县")
        if name in text or (base and base in text):
            out["district"] = name
            break

    alt = re.search(r"(\d{2,4})\s*(?:米|m|M)", text)
    if alt:
        meters = int(alt.group(1))
        out["band"] = "high" if meters >= 800 else ("mid" if meters >= 400 else "low")
    elif any(k in text for k in ("半山", "山腰", "二半山", "中山")):
        out["band"] = "mid"
    elif any(k in text for k in ("高山", "山顶", "高海拔", "山上", "高寒")):
        out["band"] = "high"
    elif any(k in text for k in ("河谷", "低山", "江边", "河边", "丘陵", "海拔低")):
        out["band"] = "low"

    if any(k in text for k in ("陡坡", "很陡", "坡陡", "陡")):
        out["terrain"] = "较陡坡"
    elif any(k in text for k in ("缓坡", "斜坡", "坡地", "山坡", "半坡", "坡上", "有坡")):
        out["terrain"] = "缓坡"
    elif any(k in text for k in ("平地", "平的", "坝子", "水田", "田坝", "大田")):
        out["terrain"] = "平地"
    elif out.get("band") in ("mid", "high"):
        # 只说了山上、半山腰这类位置，没提坡度：按重庆最常见的缓坡估计
        out["terrain"] = "缓坡"

    if any(k in text for k in ("大棚", "温室", "暖棚", "棚里")):
        out["mode"] = "greenhouse"
    elif any(k in text for k in ("小棚", "拱棚", "地膜", "覆膜", "薄膜", "简易棚")):
        out["mode"] = "simple"
    elif any(k in text for k in ("露天", "露地", "没棚", "无棚", "不搭棚", "没搭棚")):
        out["mode"] = "open"

    return out


def _llm_parse_profile(text):
    """调用豆包把口语描述转成结构化地块条件；失败时返回空字典，由关键词结果兜底。"""
    try:
        from myApp import mascot_ai
    except Exception:
        return {}
    if not mascot_ai.ARK_KEY:
        return {}

    prompt = (
        "你是知耘智农的农蛙助手，负责从农户的大白话里判断地块条件。\n"
        "只输出一个 JSON 对象，不要解释、不要 Markdown 代码块。\n"
        "字段与取值：\n"
        "- district：重庆区县完整名称，必须从下面的列表里选，没提到输出空字符串。\n"
        "- band：海拔档位，low（河谷，400 米以下）、mid（半山，400—800 米）、"
        "high（高山，800 米以上），没提到输出空字符串。\n"
        "- terrain：平地、缓坡、较陡坡 三选一，没提到输出空字符串。\n"
        "- mode：open（露天）、simple（小棚或地膜）、greenhouse（大棚或温室），"
        "没提到输出空字符串。\n"
        "判断提示：山腰、二半山算 mid；山上、高寒算 high；讲坡地、斜坡算缓坡，"
        "讲很陡、陡坡算较陡坡；讲田、坝子、平整算平地；只说到棚没说大小算 greenhouse。\n"
        "区县列表：%s\n" % "、".join(_district_names())
    )
    try:
        import requests
        sess = requests.Session()
        sess.trust_env = False
        sess.proxies = {}
        resp = sess.post(
            mascot_ai.ARK_BASE + "/chat/completions",
            headers={"Authorization": "Bearer " + mascot_ai.ARK_KEY,
                     "Content-Type": "application/json"},
            json={"model": mascot_ai.ARK_MODEL, "temperature": 0,
                  "max_tokens": 150, "thinking": {"type": "disabled"},
                  "messages": [{"role": "system", "content": prompt},
                               {"role": "user", "content": text}]},
            timeout=12,
        )
        content = resp.json()["choices"][0]["message"]["content"]
    except Exception:
        return {}

    content = re.sub(r"```(?:json)?", "", content or "").replace("```", "")
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        obj = json.loads(content[start:end + 1])
    except Exception:
        return {}

    out = {}
    district = str(obj.get("district") or "").strip()
    if district:
        for name in sorted(_district_names(), key=len, reverse=True):
            if name.rstrip("区县") == district.rstrip("区县") or name in district:
                out["district"] = name
                break
    if obj.get("band") in ("low", "mid", "high"):
        out["band"] = obj["band"]
    if obj.get("terrain") in ("平地", "缓坡", "较陡坡"):
        out["terrain"] = obj["terrain"]
    if obj.get("mode") in ("open", "simple", "greenhouse"):
        out["mode"] = obj["mode"]
    return out


@csrf_exempt
def farm_profile_parse_api(request):
    """农户说一句地块情况，自动解析成区县/海拔/坡度/环境，并给出下一句追问。"""
    if not _user(request):
        return JsonResponse({"ok": False, "error": "请先登录"}, status=403)
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "仅支持 POST 请求"})
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "error": "请求格式不正确"})

    text = str(body.get("text") or "").strip()[:200]
    if not text:
        return JsonResponse({"ok": False, "error": "先说说你家地块的情况吧"})

    # 多轮补答：把前几轮已确认的条件带上，和新这句话合并
    fields = {}
    known = body.get("known") or {}
    if isinstance(known, dict):
        bands = ("low", "mid", "high")
        terrains = ("平地", "缓坡", "较陡坡")
        modes = ("open", "simple", "greenhouse")
        district = str(known.get("district") or "").strip()
        if district in _district_names():
            fields["district"] = district
        if known.get("band") in bands:
            fields["band"] = known["band"]
        if known.get("terrain") in terrains:
            fields["terrain"] = known["terrain"]
        if known.get("mode") in modes:
            fields["mode"] = known["mode"]

    fields.update(_rule_parse_profile(text))
    if not fields.get("district"):
        llm = _llm_parse_profile(text)
        for key, value in llm.items():
            fields.setdefault(key, value)

    # 农户说「不知道、不清楚」时不再追问，直接按区县常见情况估一版让他确认
    unclear = any(k in text for k in ("不知道", "不清楚", "不晓得", "没注意", "说不好",
                                      "随便", "都行", "不懂", "忘了"))
    if not fields.get("district") and unclear:
        fields["district"] = agronomy.DEFAULT_PROFILE["district"]

    estimated = []
    if fields.get("district"):
        hint = _infer_profile_by_district(fields["district"])
        for key in ("band", "terrain", "mode"):
            if not fields.get(key):
                fields[key] = hint[key]
                estimated.append(key)

    small_talk = ""
    if not fields and not unclear:
        small_talk = _small_talk(text)

    missing = [f for f in agronomy.PROFILE_FIELDS if not fields.get(f)]
    parts = []
    if fields.get("district"):
        parts.append(fields["district"])
    if fields.get("band"):
        parts.append(_BAND_TEXT[fields["band"]])
    if fields.get("terrain"):
        parts.append(_TERRAIN_TEXT[fields["terrain"]])
    if fields.get("mode"):
        parts.append(_MODE_TEXT[fields["mode"]])
    summary = " · ".join(parts)

    if small_talk:
        reply = small_talk
    elif not missing:
        if estimated or unclear:
            reply = "我先按当地常见情况估了一版，请确认地块信息："
        else:
            reply = "信息我记下了，确认无误再进入首页："
    elif summary:
        reply = "我看出来：%s。%s" % (summary, _PROFILE_ASK[missing[0]])
    else:
        reply = "这句里我还没抓到地块信息。%s" % _PROFILE_ASK[missing[0]]

    rows = []
    if fields.get("district"):
        rows.append({"label": "地块区县", "value": fields["district"], "estimated": False})
    if fields.get("band"):
        rows.append({"label": "海拔",
                     "value": "%s（%s）" % (_BAND_TEXT[fields["band"]], _BAND_RANGE[fields["band"]]),
                     "estimated": "band" in estimated})
    if fields.get("terrain"):
        rows.append({"label": "坡度", "value": _TERRAIN_TEXT[fields["terrain"]],
                     "estimated": "terrain" in estimated})
    if fields.get("mode"):
        rows.append({"label": "种植方式", "value": _MODE_TEXT[fields["mode"]],
                     "estimated": "mode" in estimated})

    return JsonResponse({
        "ok": True, "fields": fields, "missing": missing, "rows": rows,
        "complete": not missing, "needsConfirm": not missing,
        "reply": reply, "ask": "" if (small_talk or not missing) else _PROFILE_ASK[missing[0]],
    })


def wordcloud_page(request):
    user = _user(request)
    if not user:
        return redirect("/myApp/login/")
    wc = _wordcloud()
    months = sorted(int(k) for k in wc["months"].keys())
    try:
        month = int(request.GET.get("month", months[0] if months else 1))
    except (TypeError, ValueError):
        month = months[0] if months else 1
    if month not in months:
        month = months[0] if months else 1
    return render(request, "wordCloud.html", {
        "userInfo": user,
        "active": "wordcloud",
        "year": wc["year"],
        "months": months,
        "month": month,
        "top_words": wc["months"].get(str(month), []),
        "image_url": "/static/cloudImg%d/cloudWord_%d_%d.png" % (wc["year"], wc["year"], month),
        "generated_at": wc.get("generatedAt", ""),
    })
