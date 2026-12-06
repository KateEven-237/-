# -*- coding: utf-8 -*-
"""重做后的首页、销量预测、行情分析与词云页面及接口。"""
import json
import os

import pandas as pd
from django.http import JsonResponse
from django.shortcuts import redirect, render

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
        "dataMonth": latest_ym.strftime("%Y-%m"),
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


def home(request):
    user = _user(request)
    if not user:
        return redirect("/myApp/login/")

    df = _dataset()
    latest_ym = df["ym"].max()
    latest = df[df["ym"] == latest_ym]
    prev = df[df["ym"] == latest_ym - pd.DateOffset(months=1)]
    all_recs = _recommendations()["items"]
    # 首页只展示重点推荐和稳产保供，谨慎观望不进入轮播
    recs = [x for x in all_recs if x["level"] in ("重点推荐", "稳产保供")]

    monthly = df.groupby("ym").agg(price=("avgPrice", "mean"), volume=("volume", "sum")).reset_index()
    recent = monthly.tail(12)
    fc = _forecasts()
    price_fc = [0.0] * 12
    for item in fc["series"].values():
        rows = item.get("priceForecast", [])
        for i, r in enumerate(rows):
            price_fc[i] += r["value"]
    price_fc = [round(v / max(len(fc["series"]), 1), 2) for v in price_fc]
    fc_labels = [r["ym"] for r in next(iter(fc["series"].values()))["priceForecast"]]

    actual = [round(v, 2) for v in recent["price"]]
    chart_price = {
        "labels": [d.strftime("%Y-%m") for d in recent["ym"]] + fc_labels,
        "actual": actual + [None] * 12,
        "forecast": [None] * (len(actual) - 1) + [actual[-1] if actual else None] + price_fc,
    }

    top = latest.nlargest(50, "volume")[["name", "volume"]]

    # 成交量排行图文卡片：图片 + 成交条，每页 5 个，前端轮播
    max_vol = float(top["volume"].max()) if not top.empty else 1.0
    vol_items = []
    for rank, (_, row) in enumerate(top.iterrows(), start=1):
        veg_name = str(row["name"])
        img_path = os.path.join(ROOT, "static", "vegImg", veg_name + ".jpg")
        vol_items.append({
            "rank": rank,
            "name": veg_name,
            "img": ("/static/vegImg/%s.jpg" % veg_name) if os.path.exists(img_path) else "",
            "volumeText": "%.1f 万公斤" % (float(row["volume"]) / 1e4),
            "pct": round(float(row["volume"]) / max(max_vol, 1e-9) * 100, 1),
        })
    vol_pages = [vol_items[i:i + 10] for i in range(0, len(vol_items), 10)]

    # 本月涨价品种数：同一品种最新月与上月均价比值
    p_now = latest.set_index("name")["avgPrice"]
    p_prev = prev.set_index("name")["avgPrice"]
    common = p_now.index.intersection(p_prev.index)
    up_count = int((p_now[common] > p_prev[common]).sum()) if len(common) else 0
    last_year = df[df["ym"] == latest_ym - pd.DateOffset(years=1)]

    kpis = {
        "upCount": up_count,
        "upTotal": int(len(common)),
        "avgPrice": round(float(latest["avgPrice"].mean()), 2),
        "priceMoM": _metric_text(latest["avgPrice"].mean(), prev["avgPrice"].mean()),
        "priceYoY": _metric_text(latest["avgPrice"].mean(), last_year["avgPrice"].mean()) if not last_year.empty else "—",
        "volumeWanTon": round(float(latest["volume"].sum()) / 1e7, 1),  # 1 万吨 = 1e7 公斤
        "volumeMoM": _metric_text(latest["volume"].sum(), prev["volume"].sum()),
        "recommendCount": sum(1 for x in recs if x["level"] == "重点推荐"),
    }

    # 市场环境摘要：未来 6 个月价格预测与未来 3 个月销量预测
    fc6_sum, fc_up, fc_vol3, fc_count = 0.0, 0, 0.0, 0
    for name, item in fc["series"].items():
        rows = item.get("priceForecast", [])[:6]
        if rows:
            avg6 = sum(r["value"] for r in rows) / len(rows)
            fc6_sum += avg6
            fc_count += 1
            cur = p_now.get(name)
            if cur and cur > 0 and avg6 > cur:
                fc_up += 1
        v3 = item.get("volumeForecast", [])[:3]
        if v3:
            fc_vol3 += sum(r["value"] for r in v3)
    fc_avg6 = fc6_sum / fc_count if fc_count else 0.0
    recent3_vol = float(df[df["ym"] > latest_ym - pd.DateOffset(months=3)]["volume"].sum())
    price_diff = (fc_avg6 - kpis["avgPrice"]) / kpis["avgPrice"] if kpis["avgPrice"] else 0.0
    vol_diff = (fc_vol3 - recent3_vol) / recent3_vol if recent3_vol else 0.0
    tone = "偏暖" if price_diff > 0.02 else ("偏冷" if price_diff < -0.02 else "平稳")

    # 市场环境三维评分：整体需求、市场稳定性、价格稳定性
    mkt_vol = df[df["ym"] > latest_ym - pd.DateOffset(months=12)].groupby("ym")["volume"].sum()
    mkt_vol_cv = float(mkt_vol.std() / mkt_vol.mean()) if len(mkt_vol) > 1 and mkt_vol.mean() else 0.0
    price_cv = float(pd.Series([x["volatility"] for x in all_recs]).mean()) if all_recs else 0.0
    demand_score = int(max(5, min(95, round(50 + vol_diff * 120))))
    market_score = int(max(5, min(95, round(100 - mkt_vol_cv * 300))))
    price_score = int(max(5, min(95, round(100 - price_cv * 400))))

    env = {
        "demandScore": demand_score,
        "marketScore": market_score,
        "priceScore": price_score,
        "demandDesc": "未来3月成交量 %+.1f%%" % (vol_diff * 100),
        "marketDesc": "12月成交量波动 %.1f%%" % (mkt_vol_cv * 100),
        "priceDesc": "12月均价波动 %.1f%%" % (price_cv * 100),
        "upCount": fc_up,
        "total": fc_count,
        "tone": tone,
        "fcStart": fc_labels[0],
        "fcEnd": fc_labels[5] if len(fc_labels) >= 6 else fc_labels[-1],
    }

    # 推荐依据：重点推荐 / 稳产保供的数量、代表品种与建议
    rec_good = [x for x in recs if x["level"] == "重点推荐"]
    rec_mid = [x for x in recs if x["level"] == "稳产保供"]
    rec_basis = {
        "goodCount": len(rec_good),
        "midCount": len(rec_mid),
        "goodNames": [x["name"] for x in rec_good[:6]],
        "midNames": [x["name"] for x in rec_mid[:6]],
        "goodAdvice": rec_good[0]["advice"] if rec_good else "",
        "midAdvice": rec_mid[0]["advice"] if rec_mid else "",
    }
    meta = _load("dataset_meta.json")
    # 种植推荐轮播：全部推荐，带图片，每页 5 个
    rec_items = []
    for rank, r in enumerate(recs, start=1):
        veg_name = str(r["name"])
        img_path = os.path.join(ROOT, "static", "vegImg", veg_name + ".jpg")
        rec_items.append(dict(r, rank=rank,
                              img=("/static/vegImg/%s.jpg" % veg_name) if os.path.exists(img_path) else ""))
    rec_pages = [rec_items[i:i + 5] for i in range(0, len(rec_items), 5)]
    return render(request, "index.html", {
        "userInfo": user,
        "active": "home",
        "kpis": kpis,
        "chart_price": json.dumps(chart_price, ensure_ascii=False),
        "vol_pages": vol_pages,
        "rec_pages": rec_pages,
        "rec_total": len(rec_items),
        "env": env,
        "rec_basis": rec_basis,
        "meta": meta,
        "dataMonth": latest_ym.strftime("%Y-%m"),
        "forecastMonth": fc_labels[-1],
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


def _seasonal_matrix(veg, field):
    """品种 × 年份 × 月份 矩阵，用于季节热力图（缺失月份为 None）。"""
    df = _dataset()
    g = df[df["name"] == veg]
    if g.empty:
        return {"years": [], "data": []}
    years = sorted(int(y) for y in g["year"].unique())
    data = []
    for y in years:
        row = [None] * 12
        for _, r in g[g["year"] == y].iterrows():
            v = float(r[field])
            row[int(r["month"]) - 1] = int(round(v)) if field == "volume" else round(v, 2)
        data.append(row)
    return {"years": years, "data": data}


def _fmt_num(value, digits=0):
    if digits:
        return ("{:,.%df}" % digits).format(value)
    return "{:,.0f}".format(value)


def _pct_text(delta):
    return "%s %.1f%%" % ("上升" if delta >= 0 else "下降", abs(delta) * 100)


def _range_ratio(forecast):
    ratios = [((f["high"] - f["low"]) / f["value"]) for f in forecast if f.get("value")]
    return sum(ratios) / len(ratios) if ratios else 0.0


def _sales_advice(history, forecast, months):
    vols = [h["volume"] for h in history]
    points = []
    if len(vols) >= 12:
        recent = sum(vols[-6:]) / 6
        prev = sum(vols[-12:-6]) / 6
        trend = (recent - prev) / prev if prev else 0
        points.append({
            "label": "近期走势",
            "text": "近 6 个月月均销量 %s 公斤，较前 6 个月%s。" % (_fmt_num(recent), _pct_text(trend)),
        })
    base = sum(vols[-3:]) / max(len(vols[-3:]), 1)
    pred_avg = sum(f["value"] for f in forecast) / max(len(forecast), 1)
    change = (pred_avg - base) / base if base else 0
    points.append({
        "label": "未来预期",
        "text": "未来 %d 个月预计月均销量 %s 公斤，较近 3 个月均值%s。" % (
            months, _fmt_num(pred_avg), _pct_text(change)),
    })

    peak = max(forecast, key=lambda x: x["value"])
    low = min(forecast, key=lambda x: x["value"])
    points.append({
        "label": "高峰窗口",
        "text": "预计 %s 为峰值月（%s 公斤），建议提前 2–3 周安排采收与备货。" % (peak["ym"], _fmt_num(peak["value"])),
    })
    points.append({
        "label": "低谷时段",
        "text": "预计 %s 为低谷月（%s 公斤），建议与高峰月错开排产，避免集中上市压价。" % (low["ym"], _fmt_num(low["value"])),
    })

    rr = _range_ratio(forecast)
    level_text = "波动较小" if rr < 0.25 else ("波动中等" if rr < 0.45 else "波动较大")
    points.append({
        "label": "风险提示",
        "text": "预测区间平均宽度约为预测值的 %.0f%%，%s，建议按区间下限安排资金与库存。" % (rr * 100, level_text),
    })

    if change > 0.1:
        level = "建议扩大"
        conclusion = "综合判断：需求预期上行，可在现有基础上适度扩大种植规模（约 10%），优先保障高峰月供应。"
    elif change < -0.08:
        level = "建议收缩"
        conclusion = "综合判断：需求预期偏弱，建议下调种植规模约 10%–15%，分批上市并拓展其他销路。"
    else:
        level = "建议维持"
        conclusion = "综合判断：需求总体平稳，建议维持现有规模，按高峰月节奏安排采收即可。"
    return {"level": level, "points": points, "conclusion": conclusion}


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
    advice = _sales_advice(history, forecast, months)
    return JsonResponse({
        "success": True, "veg": veg, "months": months,
        "history": history, "forecast": forecast,
        "seasonal": _seasonal_matrix(veg, "volume"),
        "metrics": _forecasts()["metrics"]["volume"],
        "advice": advice["conclusion"],
        "adviceLevel": advice["level"],
        "advicePoints": advice["points"],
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
    return JsonResponse({
        "success": True, "veg": veg, "months": months,
        "history": history, "forecast": forecast,
        "seasonal": _seasonal_matrix(veg, "avgPrice"),
        "latest": latest, "mom": round(mom, 4), "yoy": round(yoy, 4),
        "metrics": _forecasts()["metrics"]["price"],
        "advice": advice["conclusion"],
        "adviceLevel": advice["level"],
        "advicePoints": advice["points"],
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
