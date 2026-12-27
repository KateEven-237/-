"""首页「种什么」决策模块使用的农艺参考参数与农时推算工具。

说明：品类生育期、需水强度、坡地耐受等为 V1 参考值，需由重庆本地农技专家
按区县、海拔带与栽培方式校准后才能作为正式农艺规则使用；页面同时标注
"参考农时，待农技校准"，避免把参考值当作确定性结论。
"""

# ---------------- 地块档案选项 ----------------

# 海拔带：用农户能听懂的说法（河谷/半山/高山），海拔升高后农时整体推迟
ELEVATION_BANDS = [
    {"key": "low", "label": "河谷", "range": "400 米以下", "shift": 0.0,
     "note": "河谷、丘陵地带，热量足，可适当早种"},
    {"key": "mid", "label": "半山", "range": "400—800 米", "shift": 0.5,
     "note": "重庆常见耕作带，多数地块在这一带"},
    {"key": "high", "label": "高山", "range": "800 米以上", "shift": 1.0,
     "note": "夏季凉爽，适合错季菜与秋淡菜"},
]

# 种植方式：设施可让播期与上市期整体提前
CULTIVATION_MODES = [
    {"key": "open", "label": "露天", "hint": "不搭棚，靠天气，成本最低", "shift": 0.0},
    {"key": "simple", "label": "小棚（地膜）", "hint": "盖地膜或搭小拱棚，投入不大", "shift": -0.5},
    {"key": "greenhouse", "label": "大棚（温室）", "hint": "固定大棚，能调温湿度，上市更可控", "shift": -1.0},
]

# 地形坡度：键值沿用原有中文标识，展示用农户语言
TERRAIN_OPTIONS = [
    {"key": "平地", "label": "平地", "hint": "地面基本是平的，要注意排水"},
    {"key": "缓坡", "label": "缓坡", "hint": "能走农机，重庆最常见的地块"},
    {"key": "较陡坡", "label": "陡坡", "hint": "人走费劲，要等高种植、防冲刷"},
]

PROFILE_FIELDS = ("district", "band", "terrain", "mode")

DEFAULT_PROFILE = {
    "plotName": "我的地块 A",
    "district": "渝北区",
    "band": "mid",
    "terrain": "缓坡",
    "mode": "open",
    "area": "3",
}


# ---------------- 品类农艺参考参数 ----------------

# cycle: 从播种/定植到开始采收的月数；water: 需水强度；slope: 坡地耐受（低=怕积水/需深耕）
# facility: 是否通常需要设施栽培
CATEGORY_PARAMS = {
    "叶菜": {"cycle": 2, "water": "高", "slope": "中", "facility": False},
    "果菜": {"cycle": 3, "water": "高", "slope": "中", "facility": False},
    "豆类": {"cycle": 3, "water": "中", "slope": "中", "facility": False},
    "辣椒": {"cycle": 4, "water": "中", "slope": "中", "facility": False},
    "根茎": {"cycle": 4, "water": "中", "slope": "低", "facility": False},
    "调味": {"cycle": 4, "water": "低", "slope": "中", "facility": False},
    "菌菇": {"cycle": 2, "water": "高", "slope": "高", "facility": True},
}

# 需水强度高的水生/喜湿品种：仅作为农艺参考，水源默认视为够用
WATER_CRITICAL = {"莲藕", "茭白", "荸荠", "慈姑", "水芹"}

# 重庆本地特色品种（区域与特点为公开产区概况，示范表现需试点数据补充）
SPECIALTY_CROPS = [
    {"name": "青菜头", "area": "涪陵、丰都", "note": "榨菜原料，冬季集中上市，订单收购比例较高"},
    {"name": "儿菜", "area": "川渝丘陵", "note": "冬季特色菜，耐寒，上市集中在 12—2 月"},
    {"name": "折耳根", "area": "川渝地区", "note": "鱼腥草，露地与设施均可，价格波动相对小"},
    {"name": "苕尖", "area": "丘陵旱地", "note": "红薯尖，夏秋上市，可多次采收"},
    {"name": "豌豆尖", "area": "川渝冬春", "note": "冬季高档叶菜，价格季节性明显"},
]


# ---------------- 月份与农时工具 ----------------

def band_by_key(key):
    for b in ELEVATION_BANDS:
        if b["key"] == key:
            return b
    return ELEVATION_BANDS[1]


def mode_by_key(key):
    for m in CULTIVATION_MODES:
        if m["key"] == key:
            return m
    return CULTIVATION_MODES[0]


def shift_month(month, delta):
    """月份循环位移，返回 1—12。"""
    return (int(month) - 1 + int(round(delta))) % 12 + 1


def month_window(start, end):
    """把 起月—止月（可跨年）展开成月份列表。"""
    start, end = int(start), int(end)
    if start <= end:
        return list(range(start, end + 1))
    return list(range(start, 13)) + list(range(1, end + 1))


def window_label(months):
    """月份列表转「12 月—3 月」式文案。"""
    if not months:
        return "—"
    months = sorted(set(months))
    if len(months) == 12:
        return "全年"
    # 找连续区间，最多拼接两段
    segs, start, prev = [], months[0], months[0]
    for m in months[1:]:
        if m == prev + 1:
            prev = m
            continue
        segs.append((start, prev))
        start = prev = m
    segs.append((start, prev))
    return "、".join("%d 月" % a if a == b else "%d—%d 月" % (a, b) for a, b in segs)


def months_until(months, current):
    """距离最近一次窗口开启还有几个月；已在窗口内返回 0。"""
    if current in months:
        return 0
    best = 12
    for m in months:
        gap = (m - current) % 12
        if gap == 0:
            gap = 12
        best = min(best, gap)
    return best


def harvest_shift(profile):
    """海拔带 + 种植方式带来的农时整体位移（月）。"""
    band = band_by_key(profile.get("band"))
    mode = mode_by_key(profile.get("mode"))
    return band["shift"] + mode["shift"]


def crop_windows(category, harvest_start, harvest_end, shift):
    """由上市旺季（历史成交量推导）反推播期与上市窗口。"""
    cycle = CATEGORY_PARAMS.get(category, CATEGORY_PARAMS["叶菜"])["cycle"]
    hs = shift_month(harvest_start, shift)
    he = shift_month(harvest_end, shift)
    ps = shift_month(hs - cycle, 0)
    pe = shift_month(he - cycle, 0)
    return {
        "harvest": month_window(hs, he),
        "plant": month_window(ps, pe),
        "cycle": cycle,
    }


def suitability(profile, category, plant_months, current_month):
    """适地性分级：高度适宜 / 条件适宜 / 暂不适宜。

    只按坡度、地形与栽培方式判断（水源条件固定视为够用，不参与计算）；
    农时窗口单独扣分并用于推荐排序，避免"还没到播期"被误判为不适宜。
    """
    params = CATEGORY_PARAMS.get(category, CATEGORY_PARAMS["叶菜"])
    water = params["water"]
    slope_tol = params["slope"]
    terrain = profile.get("terrain") or "缓坡"
    mode = profile.get("mode") or "open"

    plot_score = 100.0
    timing_penalty = 0.0
    notes = []
    deductions = []
    blocked = False

    def deduct(label, value, note=None):
        nonlocal plot_score
        plot_score -= value
        deductions.append({"label": label, "value": -value})
        if note:
            notes.append(note)

    # 农时窗口：只影响推荐时机与综合分，不改变地块适宜性分级
    gap = months_until(plant_months, current_month)
    if gap == 0:
        notes.append("当前处于适播期")
    elif gap <= 2:
        timing_penalty = 8
        notes.append("%d 个月后开播，可提前备种育苗" % gap)
    else:
        timing_penalty = 20
        notes.append("%d 个月后进入播期，适合下季规划" % gap)

    # 地形坡度：陡坡按需水强度区分水土流失风险
    if terrain == "较陡坡":
        if slope_tol == "低":
            blocked = True
            notes.append("块根块茎类需深耕且怕积水，陡坡易水土流失，建议改缓坡地或等高梯田")
        elif water == "高":
            deduct("陡坡 · 需水量高", 18, "需等高种植、覆盖保土，并配套蓄水或滴灌")
        elif water == "中":
            deduct("较陡坡 · 需等高种植", 16, "需等高垄作、覆盖保土与排水沟")
        else:
            deduct("较陡坡", 4)
    elif terrain == "平地":
        if slope_tol == "低":
            deduct("平地易积水", 6, "需起垄栽培并疏通排水")
        elif water == "高":
            deduct("平地排水压力", 4, "雨季注意排水防涝")

    # 栽培方式
    if params["facility"]:
        if mode == "open":
            blocked = True
            notes.append("菌菇类需设施栽培，露天不可行")
        elif mode == "simple":
            deduct("小拱棚温控有限", 8, "建议升级为可调温湿度的固定大棚")
    elif mode == "greenhouse" and category in ("果菜", "辣椒"):
        notes.append("大棚利于控温控湿，可提升商品率与上市期主动权")

    if blocked:
        grade = "暂不适宜"
    elif plot_score >= 85:
        grade = "高度适宜"
    elif plot_score >= 60:
        grade = "条件适宜"
    else:
        grade = "暂不适宜"

    score = plot_score - timing_penalty
    if blocked:
        score = min(score, 45.0)

    return {
        "grade": grade,
        "blocked": blocked,
        "score": max(0.0, min(100.0, score)),
        "plotScore": max(0.0, min(100.0, plot_score)),
        "timingPenalty": timing_penalty,
        "notes": notes,
        "deductions": deductions,
    }


def terrain_by_key(key):
    for t in TERRAIN_OPTIONS:
        if t["key"] == key:
            return t
    return TERRAIN_OPTIONS[1]


def profile_completeness(profile):
    """地块条件完整度：区县、海拔带、地形、种植方式 4 项均为必填。"""
    filled = 0
    for key in PROFILE_FIELDS:
        if str(profile.get(key) or "").strip():
            filled += 1
    return round(filled / len(PROFILE_FIELDS) * 100)


# ---------------- 适宜品种评估：温度 / 季节 / 土壤 / 病虫害 ----------------

# 品类生长适温区间（℃），参考重庆常见栽培条件
CATEGORY_TEMP = {
    "叶菜": (15, 25), "果菜": (20, 30), "豆类": (18, 28), "辣椒": (22, 32),
    "根茎": (15, 25), "调味": (12, 25), "菌菇": (15, 25),
}

# 品类土壤 pH 适宜区间
CATEGORY_PH = {
    "叶菜": (6.0, 7.0), "果菜": (6.0, 7.0), "豆类": (6.0, 7.0), "辣椒": (5.8, 6.8),
    "根茎": (5.5, 6.8), "调味": (6.0, 7.2), "菌菇": (5.5, 6.5),
}

# 病虫害高发月份与提示（规则推演，非实时植保预警）
CATEGORY_DISEASE = {
    "叶菜": ((3, 4, 10, 11), "霜霉病、软腐病高发季"),
    "果菜": ((6, 7, 8), "灰霉病、晚疫病高发季"),
    "豆类": ((6, 7), "锈病、豆荚螟高发季"),
    "辣椒": ((6, 7, 8), "疫病、炭疽病高发季"),
    "根茎": ((7, 8), "软腐病、地下害虫高发季"),
    "调味": ((5, 6), "锈病、紫斑病高发季"),
    "菌菇": ((6, 7, 8), "杂菌污染与菇蚊高发季"),
}

# 海拔带的气温修正（℃）
BAND_TEMP_ADJ = {"low": 0.0, "mid": -2.0, "high": -4.5}

# 设施保温折算（℃）：把室外气温折算成作物实际所处温度，参考值
FACILITY_TEMP_ADJ = {"open": 0.0, "simple": 2.0, "greenhouse": 5.0}
MODE_LABEL = {"open": "露天", "simple": "小棚", "greenhouse": "大棚"}


def month_climate_temp(band_key, month):
    """按月份与海拔带估算气温（参考值，无网络时使用）。"""
    import math
    base = 17.0 + 8.2 * math.cos(2 * math.pi * (month - 7) / 12.0)
    return round(base + BAND_TEMP_ADJ.get(band_key, -2.0), 1)


def season_temp(band_key, months, mode_key="open"):
    """生长季气温（℃）：播期至采收期各月气候均值 + 设施保温折算。"""
    months = list(months or range(1, 13))
    base = sum(month_climate_temp(band_key, m) for m in months) / float(len(months))
    return round(base + FACILITY_TEMP_ADJ.get(mode_key, 0.0), 1)


def temperature_score(band_key, category, plant_months, harvest_months,
                      mode_key="open", month=None, actual_temp=None,
                      indoor_temp=None, actual_src="气象"):
    """温度适宜性分三层评估，避免用某一天的天气判断整个生长期。

    - 生长季气候（主口径）：播期至采收期的气候温度（含设施保温折算），决定温度评分；
    - 当前天气（操作提示）：优先用棚内传感器实测，其次区县气象实况，都没有才用气候参考；
    - 近期风险：用当前温度与适温区间的关系提示低温/高温风险。
    """
    low, high = CATEGORY_TEMP.get(category, (15, 25))
    adj = FACILITY_TEMP_ADJ.get(mode_key, 0.0)
    mode_label = MODE_LABEL.get(mode_key, "露天")

    growth_months = []
    if plant_months and harvest_months:
        growth_months = month_window(plant_months[0], harvest_months[-1])
    season_t = season_temp(band_key, growth_months, mode_key)

    stage = "生长季气温约 %.1f℃（气候估算" % season_t
    stage += "，%s保温折算）" % mode_label if adj else "）"
    if low <= season_t <= high:
        score = 100.0
        note = "%s，处于适温 %.0f—%.0f℃" % (stage, low, high)
    elif season_t < low:
        score = max(0.0, 100 - (low - season_t) * 10)
        note = "%s，低于适温 %.0f—%.0f℃，%s" % (
            stage, low, high,
            "需加强保温或改种耐寒品种" if adj else "宜选耐寒品种或加设施")
    else:
        score = max(0.0, 100 - (season_t - high) * 10)
        note = "%s，高于适温 %.0f—%.0f℃，%s" % (
            stage, low, high,
            "需加强通风降温" if adj else "宜选耐热品种或遮阴降温")

    # 当前天气：只用真实数据（棚内传感器 > 气象实况 > 气候参考），不额外折算
    today_text, today_short, today_t, today_src = "", "", None, ""
    if mode_key == "greenhouse" and indoor_temp is not None:
        today_t, today_src = float(indoor_temp), "棚内监测"
    elif actual_temp is not None:
        today_t, today_src = float(actual_temp), actual_src
    elif month is not None:
        today_t, today_src = month_climate_temp(band_key, month), "气候参考"
    if today_t is not None:
        label = "参考" if today_src == "气候参考" else today_src
        head = "%s %.1f℃" % (today_src, today_t)
        short = "%s %.1f℃" % (label, today_t)
        if today_t < low:
            if mode_key == "greenhouse" and today_src != "棚内监测":
                tail, tail_short = "偏低，棚内需现场测温并保温", "偏低需测温保温"
            else:
                tail, tail_short = {
                    "open": ("偏低，露天定植宜先育苗或覆盖保温", "偏低宜育苗"),
                    "simple": ("偏低，小棚定植需加盖保温", "偏低需盖膜"),
                    "greenhouse": ("偏低，棚内需加温保温", "偏低需保温"),
                }.get(mode_key, ("偏低，宜先育苗", "偏低宜育苗"))
        elif today_t > high:
            tail, tail_short = {
                "open": ("偏高，注意遮阴降温", "偏高需遮阴"),
                "simple": ("偏高，小棚注意通风降温", "偏高需通风"),
                "greenhouse": ("偏高，棚内注意通风降温", "偏高需通风"),
            }.get(mode_key, ("偏高，注意遮阴", "偏高需遮阴"))
        else:
            tail, tail_short = {
                "open": ("适合整地播种", "适合播种"),
                "simple": ("适合小棚定植", "适合定植"),
                "greenhouse": ("适合棚内播种定植", "适合定植"),
            }.get(mode_key, ("适合整地播种", "适合播种"))
        today_text = head + "，" + tail
        today_short = short + " · " + tail_short

    return {
        "score": score,
        "seasonTemp": season_t,
        "note": note,
        "todayText": today_text,
        "todayShort": today_short,
        "todayTemp": today_t,
        "todaySource": today_src,
    }


def season_score(gap):
    """种植季节：距离适播期的远近。"""
    if gap == 0:
        return 100.0, "当前处于适播期"
    if gap <= 2:
        return 80.0, "%d 个月后开播" % gap
    if gap <= 4:
        return 55.0, "%d 个月后开播（尚需等待）" % gap
    return 25.0, "%d 个月后开播，非本季品种" % gap


def soil_score(category, ph):
    """土壤条件：有实测 pH 用它判定，无数据给中性分。"""
    low, high = CATEGORY_PH.get(category, (6.0, 7.0))
    if ph is None:
        return 70.0, "未接入", "土壤数据未接入，按中性估计"
    if low <= ph <= high:
        return 100.0, "实测", "土壤 pH %.1f，适宜" % ph
    gap = (low - ph) if ph < low else (ph - high)
    score = max(30.0, 100 - gap * 25)
    return score, "实测", "土壤 pH %.1f，%s（适宜 %.1f—%.1f）" % (
        ph, "偏酸" if ph < low else "偏碱", low, high)


def disease_risk(category, target_month, mode):
    """病虫害风险：品类 × 上市月份 × 栽培方式，返回扣分与提示。"""
    months, text = CATEGORY_DISEASE.get(category, ((), ""))
    if target_month not in months:
        return 0.0, ""
    penalty = 10.0 if mode != "open" else 6.0
    return penalty, "%s（%d 月，规则推演）" % (text, target_month)
