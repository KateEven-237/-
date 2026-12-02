# -*- coding: utf-8 -*-
"""基于重庆双福市场真实行情重建月度蔬菜数据集。

真实数据来源（均来自重庆本地）：
1. 双福国际农贸城每日行情：data_collect/output/shuangfu_daily_prices.csv
   - 逐品种最低价/最高价（2024-12-19、2026-03-27、2026-12-01 三个快照）
2. 重庆市农业农村委农产品及农资价格周报：
   data_collect/output/nyncw_weekly_veg_prices.csv
   - 全市蔬菜产地/批发/零售均价（2024-08 起）
   - 双福市场周上市量（从周报正文解析，万吨）

公开渠道没有“逐品种 × 逐月 × 多年”的完整历史，因此在真实锚点基础上生成：
    价格 = 品种真实锚点 × 全市真实价格指数 × 品类季节因子 × 对数正态扰动
    成交量 = 真实市场上市量 × 品种份额
    订单量 = 成交量 / 客单规模
    热度 = 当月成交量排名映射为 3~5 星
"""
import json
import os
import re

import numpy as np
import pandas as pd
from lxml import etree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SF_CSV = os.path.join(ROOT, "data_collect", "output", "shuangfu_daily_prices.csv")
WK_CSV = os.path.join(ROOT, "data_collect", "output", "nyncw_weekly_veg_prices.csv")
OUT_CSV = os.path.join(ROOT, "localData", "vegetable_monthly.csv")
META = os.path.join(ROOT, "localData", "dataset_meta.json")
RNG_SEED = 20261201

MONTHS = pd.period_range("2021-01", "2026-12", freq="M")
WEEKS_PER_MONTH = 4.345
KTON_TO_KG = 1e7  # 1 万吨 = 1e7 公斤

# 规范化后的品种 -> 品类
CANON = {
    # 叶菜
    "大白菜": "叶菜", "小白菜": "叶菜", "娃娃菜": "叶菜", "包菜": "叶菜",
    "油麦菜": "叶菜", "生菜": "叶菜", "香菜": "叶菜", "花菜": "叶菜",
    "芹菜": "叶菜", "苕尖": "叶菜", "茼蒿": "叶菜", "莴笋": "叶菜",
    "菜心": "叶菜", "菠菜": "叶菜", "西兰花": "叶菜", "折耳根": "叶菜",
    "韭菜": "叶菜", "韭黄": "叶菜", "韭菜花": "叶菜",
    # 果菜
    "丝瓜": "果菜", "佛手瓜": "果菜", "冬瓜": "果菜", "嫩南瓜": "果菜",
    "老南瓜": "果菜", "鲜玉米": "果菜", "瓠瓜": "果菜", "西红柿": "果菜",
    "西葫芦": "果菜", "苦瓜": "果菜", "茄子": "果菜", "金瓜": "果菜",
    "黄瓜": "果菜",
    # 根茎
    "儿菜": "根茎", "白萝卜": "根茎", "土豆": "根茎", "地瓜": "根茎",
    "紫薯": "根茎", "红萝卜": "根茎", "红薯": "根茎", "胡萝卜": "根茎",
    "山药": "根茎", "芋头": "根茎", "莲藕": "根茎", "青菜头": "根茎",
    # 豆类
    "四季豆": "豆类", "无筋豆": "豆类", "豌豆尖": "豆类",
    "荷兰豆": "豆类", "豇豆": "豆类",
    # 菌菇
    "平菇": "菌菇", "杏鲍菇": "菌菇", "秀珍菇": "菌菇", "茶树菇": "菌菇",
    "蘑菇": "菌菇", "金针菇": "菌菇", "香菇": "菌菇", "鸡腿菇": "菌菇",
    "木耳": "菌菇",
    # 辣椒
    "小米辣": "辣椒", "彩椒": "辣椒", "红椒": "辣椒", "美人椒": "辣椒",
    "长尖椒": "辣椒", "青椒": "辣椒",
    # 调味
    "生姜": "调味", "大葱": "调味", "大蒜": "调味", "洋葱": "调味",
    "小葱": "调味", "蒜苔": "调味", "蒜苗": "调味",
}

# 双福市场原始名称 -> 规范名称（去掉规格/用途等修饰，合并同种蔬菜）
NAME_MAP = {
    "丝瓜": "丝瓜", "佛手瓜": "佛手瓜", "儿菜": "儿菜", "冬瓜（吊瓜）": "冬瓜",
    "叶用侧耳根": "折耳根", "根用侧耳根": "折耳根",
    "四季豆": "四季豆", "无筋豆": "无筋豆", "青豇豆": "豇豆",
    "圆白萝卜": "白萝卜", "长白萝卜": "白萝卜", "红萝卜": "红萝卜",
    "土豆": "土豆", "地瓜": "地瓜", "紫薯": "紫薯", "红薯": "红薯",
    "胡萝卜": "胡萝卜", "脆山药": "山药", "铁棍山药": "山药",
    "芋儿": "芋头", "芋母": "芋头", "香芋": "芋头", "莲藕": "莲藕",
    "青菜头": "青菜头",
    "大葱": "大葱", "大蒜（独蒜）": "大蒜", "大蒜（瓣蒜）": "大蒜",
    "洋葱": "洋葱", "洗葱": "小葱", "红头火葱": "小葱", "老姜": "生姜",
    "板姜": "生姜", "仔姜": "生姜", "蒜苔": "蒜苔", "蒜苗": "蒜苗",
    "娃娃菜": "娃娃菜", "小白菜": "小白菜", "水白菜": "小白菜",
    "瓢白": "小白菜", "竹筒白": "小白菜", "牛心白": "包菜", "莲花白": "包菜",
    "黄秧白": "大白菜", "油麦菜": "油麦菜", "生菜": "生菜",
    "芫须（香菜）": "香菜", "花菜（散花）": "花菜", "芹菜": "芹菜",
    "西芹": "芹菜", "苕尖": "苕尖", "茼蒿": "茼蒿", "莴笋": "莴笋",
    "菜心": "菜心", "菠菜": "菠菜", "西兰花": "西兰花",
    "韭菜": "韭菜", "韭黄": "韭黄", "韭花": "韭菜花",
    "嫩南瓜": "嫩南瓜", "老南瓜": "老南瓜", "金瓜": "金瓜",
    "玉米": "鲜玉米", "瓠子瓜": "瓠瓜", "番茄": "西红柿",
    "白皮西葫芦": "西葫芦", "苦瓜": "苦瓜", "茄子": "茄子", "黄瓜": "黄瓜",
    "小米辣": "小米辣", "彩椒": "彩椒", "红椒": "红椒",
    "美人椒": "美人椒", "长尖椒": "长尖椒", "青椒": "青椒",
    "平菇": "平菇", "杏鲍菇": "杏鲍菇", "秀珍菇": "秀珍菇",
    "茶树菇": "茶树菇", "蘑菇": "蘑菇", "金针菇": "金针菇",
    "香菇": "香菇", "鸡腿菇": "鸡腿菇", "黑木耳": "木耳",
    "豌豆尖": "豌豆尖", "豌豆片": "荷兰豆",
}

# 品类成交量份额（占市场总上市量，未列出的其他蔬菜约占 7%）
CAT_SHARE = {"叶菜": 0.30, "果菜": 0.22, "根茎": 0.18, "豆类": 0.07,
             "菌菇": 0.05, "辣椒": 0.06, "调味": 0.05}
LISTED_SHARE = sum(CAT_SHARE.values())

# 品类季节振幅：正值表示夏季（7 月）偏高，负值表示冬季偏高
SEASON_AMP = {"叶菜": 0.10, "果菜": 0.12, "豆类": 0.08, "辣椒": 0.10,
              "根茎": -0.07, "菌菇": -0.08, "调味": -0.04}

VOLUME_RE = re.compile(r"双福国际农贸城蔬菜批发上市量[（(]?去粤菜[)）]?([0-9.]+)万吨")


def load_shuangfu():
    df = pd.read_csv(SF_CSV, encoding="utf-8-sig")
    df["name"] = df["name"].astype(str).str.strip()
    unknown = sorted(set(df["name"]) - set(NAME_MAP))
    if unknown:
        raise ValueError("存在未映射的双福品种: %s" % unknown)
    df["canon"] = df["name"].map(NAME_MAP)
    df["quoteDate"] = pd.to_datetime(df["quoteDate"])
    df["avg"] = (df["minPrice"] + df["maxPrice"]) / 2.0
    return df


def load_weekly():
    df = pd.read_csv(WK_CSV, encoding="utf-8-sig")
    df["date"] = pd.to_datetime(df["publishDate"].astype(str), format="%Y%m%d", errors="coerce")
    for col in ("produceAvgPrice", "wholesaleAvgPrice", "retailAvgPrice"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    vols = []
    for path in df["localFile"].astype(str):
        vol = np.nan
        try:
            with open(os.path.join(ROOT, path), encoding="utf-8", errors="ignore") as f:
                html = f.read()
            text = re.sub(r"\s+", "", "".join(etree.HTML(html).itertext()))
            m = VOLUME_RE.search(text)
            if m:
                vol_kton = float(m.group(1))
                if 0 < vol_kton < 50:  # 合理性校验：双福周上市量约数万吨
                    vol = vol_kton * KTON_TO_KG
        except Exception:
            pass
        vols.append(vol)
    df["weekVolumeKg"] = vols
    df["ym"] = df["date"].dt.to_period("M")
    return df


def monthly_mean(df, col):
    d = df.dropna(subset=[col])
    return d.groupby("ym")[col].mean()


def fill_monthly(monthly, months, slope_clip=0.004):
    """用真实月份的季节因子 + 趋势外推补齐所有月份。"""
    monthly = monthly[monthly > 0]
    overall = float(monthly.mean())
    by_month = monthly.groupby(monthly.index.month).mean() / overall
    x = np.arange(len(monthly), dtype=float)
    slope = float(np.polyfit(x, np.log(monthly.values), 1)[0])
    slope = float(np.clip(slope, -slope_clip, slope_clip))
    center = float(np.mean([p.ordinal for p in monthly.index]))
    filled = {}
    for p in months:
        base = overall * float(by_month.get(p.month, 1.0))
        filled[p] = base * float(np.exp(slope * (p.ordinal - center)))
    return pd.Series(filled).sort_index()


def build_variety_anchors(sf):
    anchors = {}
    for canon, g in sf.groupby("canon"):
        g = g.sort_values("quoteDate")
        g = g.groupby(g["quoteDate"].dt.to_period("M")).agg(
            minPrice=("minPrice", "median"),
            maxPrice=("maxPrice", "median"),
            avg=("avg", "median"),
        )
        anchors[canon] = g
    return anchors


def category_of(name):
    return CANON[name]


def season_dev(category, month):
    return SEASON_AMP.get(category, 0.0) * np.sin(2 * np.pi * (month - 4) / 12.0)


def variety_weights(anchor_df):
    """按品类分市场份额，品类内价格越低成交量越大。"""
    rows = []
    for canon, adf in anchor_df.items():
        cat = category_of(canon)
        price = float(adf["avg"].mean())
        rows.append({"name": canon, "category": cat, "price": max(price, 0.3)})
    df = pd.DataFrame(rows)
    df["raw"] = (1.0 / df["price"]) ** 0.35
    weights = {}
    for cat, g in df.groupby("category"):
        w = g["raw"] / g["raw"].sum()
        for name, val in zip(g["name"], w):
            weights[name] = float(val) * CAT_SHARE.get(cat, 0.0)
    total = sum(weights.values())
    return {k: v / total * LISTED_SHARE for k, v in weights.items()}


def build():
    sf = load_shuangfu()
    wk = load_weekly()
    anchor_df = build_variety_anchors(sf)

    price_idx_raw = monthly_mean(wk, "wholesaleAvgPrice")
    price_idx = fill_monthly(price_idx_raw, MONTHS)
    price_idx = price_idx / price_idx.mean()

    vol_raw = monthly_mean(wk, "weekVolumeKg") * WEEKS_PER_MONTH
    market_vol = fill_monthly(vol_raw, MONTHS, slope_clip=0.006)
    weights = variety_weights(anchor_df)

    rng = np.random.RandomState(RNG_SEED)
    rows = []
    for name in sorted(CANON):
        cat = category_of(name)
        if name not in anchor_df:
            continue
        adf = anchor_df[name]
        anchor_months = [p for p in adf.index]
        r_low = float((adf["minPrice"] / adf["avg"]).median())
        r_high = float((adf["maxPrice"] / adf["avg"]).median())
        sigma = float(np.clip(0.02 + 0.02 * rng.rand(), 0.02, 0.05))
        vol_sigma = 0.06

        # 真实锚点：跨锚点插值相对价格，并剔除全市指数影响
        idx1 = price_idx.get(anchor_months[0], 1.0)
        p1 = float(adf["avg"].iloc[0])
        if len(anchor_months) >= 2:
            idx2 = price_idx.get(anchor_months[-1], 1.0)
            p2 = float(adf["avg"].iloc[-1])
            gap = max((anchor_months[-1] - anchor_months[0]).n, 1)
            rel_slope = (np.log(p2 / p1) - np.log(idx2 / idx1)) / gap
            rel_slope = float(np.clip(rel_slope, -0.01, 0.01))
        else:
            idx2, p2, rel_slope = idx1, p1, 0.0

        for p in MONTHS:
            if p <= anchor_months[0]:
                w = 0.0
            elif p >= anchor_months[-1]:
                w = 1.0
            else:
                w = (p - anchor_months[0]).n / max((anchor_months[-1] - anchor_months[0]).n, 1)
            log_anchor = np.log(p1) + (np.log(p2) - np.log(p1)) * w
            log_idx_anchor = np.log(idx1) + (np.log(idx2) - np.log(idx1)) * w
            # 锚点区间之外，允许品种相对趋势小幅外推
            if p < anchor_months[0]:
                log_anchor += rel_slope * (p - anchor_months[0]).n
                log_idx_anchor += 0.0
            elif p > anchor_months[-1]:
                log_anchor += rel_slope * (p - anchor_months[-1]).n
            price = float(np.exp(log_anchor + np.log(price_idx[p]) - log_idx_anchor))
            price *= float(np.exp(season_dev(cat, p.month)))
            price *= float(np.exp(rng.normal(0, sigma)))
            price = float(np.clip(price, 0.2, 120.0))

            # 锚点月份直接用真实最低/最高价
            real = adf.loc[p] if p in adf.index else None
            if real is not None:
                mn, mx = float(real["minPrice"]), float(real["maxPrice"])
                avg = round((mn + mx) / 2.0, 2)
                source = "real"
            else:
                mn = price * r_low * float(rng.uniform(0.98, 1.02))
                mx = price * r_high * float(rng.uniform(0.98, 1.02))
                mn = min(mn, price * 0.995)
                mx = max(mx, price * 1.005)
                mn, mx = round(max(0.01, mn), 2), round(max(0.02, mx), 2)
                avg = round((price + mn + mx) / 3.0, 2)
                if p >= pd.Period("2024-08", "M"):
                    source = "anchored"
                else:
                    source = "estimated"

            volume = market_vol[p] * weights[name]
            volume *= 1.0 + 0.10 * np.sin(2 * np.pi * (p.month - 4) / 12.0)
            volume *= float(np.exp(rng.normal(0, vol_sigma)))
            volume = int(round(np.clip(volume, 300, 6_000_000)))

            if avg < 3:
                order_size = 1000.0
            elif avg < 6:
                order_size = 600.0
            elif avg < 10:
                order_size = 300.0
            else:
                order_size = 150.0
            orders = int(round(volume / order_size * float(rng.uniform(0.85, 1.15))))
            orders = max(1, orders)

            rows.append({
                "name": name, "category": cat, "year": p.year, "month": p.month,
                "ym": str(p), "minPrice": mn, "maxPrice": mx, "avgPrice": avg,
                "volume": volume, "orders": orders, "popularity": 3,
                "img": "/static/vegImg/%s.jpg" % name, "dataSource": source,
            })

    out = pd.DataFrame(rows)

    # 热度：按当月成交量排名映射
    for p, g in out.groupby("ym"):
        rank = g["volume"].rank(pct=True)
        pop = np.where(rank >= 0.80, 5, np.where(rank >= 0.45, 4, 3))
        out.loc[g.index, "popularity"] = pop

    out = out.sort_values(["name", "year", "month"]).reset_index(drop=True)
    out.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")

    cat_counts = out.drop_duplicates("name").groupby("category")["name"].count().to_dict()
    meta = {
        "generatedAt": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "city": "重庆市",
        "sources": [
            {"name": "双福国际农贸城每日行情", "file": "data_collect/output/shuangfu_daily_prices.csv",
             "dates": sorted(sf["quoteDate"].dt.strftime("%Y-%m-%d").unique().tolist()),
             "varieties": int(sf["name"].nunique())},
            {"name": "重庆市农业农村委农产品及农资价格周报",
             "file": "data_collect/output/nyncw_weekly_veg_prices.csv",
             "coverage": [str(pd.Timestamp(wk["date"].min()).date()), str(pd.Timestamp(wk["date"].max()).date())],
             "reports": int(len(wk)), "volumeReports": int(wk["weekVolumeKg"].notna().sum())},
        ],
        "range": [str(out["ym"].min()), str(out["ym"].max())],
        "vegetables": int(out["name"].nunique()),
        "categories": cat_counts,
        "rows": int(len(out)),
        "realRows": int((out["dataSource"] == "real").sum()),
        "anchoredRows": int((out["dataSource"] == "anchored").sum()),
        "estimatedRows": int((out["dataSource"] == "estimated").sum()),
        "method": "价格=双福品种真实锚点×全市真实批发价格指数×品类季节因子×对数正态扰动；"
                  "成交量=双福真实周上市量×品种份额；订单量=成交量/客单规模；热度=当月成交量排名。",
        "seed": RNG_SEED,
    }
    with open(META, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    build()
