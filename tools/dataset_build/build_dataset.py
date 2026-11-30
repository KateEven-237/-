# -*- coding: utf-8 -*-
"""按「数据需求.xlsx」的字段规范，用重庆最新数据生成月度数据集。

字段：name, category, yearMonth, minPrice, maxPrice, avgPrice, volume, orders
口径：
  - 价格：优先用 market_quote 里真实采集的重庆行情（双福日报 + 惠农网重庆），
          该品种当月没有采集记录时才用自带 CSV 补齐；
  - volume / orders：只有自带 CSV（2023-2025 月度）有，按 品种+年月 精确匹配填入，无匹配留空；
  - category：优先用 CSV 里的官方 8 类，其次按 liveData.classify 的 12 类映射到 8 类。
"""
import os
import sys
from collections import defaultdict

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
sys.path.insert(0, os.getcwd())

import django
django.setup()

import pandas as pd
from django.db import connection
from utils.liveData import classify

CSV_PATH = r"maichine_lstm/Chongqing Vegetable data2023-2025.csv"

# liveData 的 12 类 -> 需求表的 8 类
CAT12_TO_8 = {
    "叶菜类": "叶菜", "甘蓝类": "叶菜", "芽苗类": "叶菜",
    "葱姜蒜类": "调味",
    "茄果菜类": "果菜", "瓜菜类": "果菜",
    "根茎菜类": "根茎",
    "食用菌": "菌菇",
    "豆菜类": "豆类",
    "水生菜类": "根茎",          # 莲藕/茭白/荸荠，按食用部位归根茎
    "菜用花类": "其他", "野菜特菜": "其他",
    "其他蔬菜": "其他",
}
CHILI_WORDS = ("辣椒", "小米辣", "尖椒", "螺丝椒", "线椒", "彩椒", "泡椒", "青椒")

# 库里叫法 -> 自带 CSV 叫法（同一种蔬菜，仅名字不同；用于匹配 volume/orders）
NAME_ALIAS = {
    "番茄": "西红柿",
    "老姜": "生姜", "大黄姜": "生姜", "姜种": "生姜", "仔姜": "生姜",
    "洗葱": "小葱", "红头火葱": "小葱",
    "青椒": "辣椒", "红小米辣": "辣椒",
    "蒜薹": "蒜苔",
    "豇豆": "豆角",
    "藤藤菜": "空心菜",
    "红苕": "红薯",
    "莲花白": "包菜",
    "瓢儿白": "小白菜",
    "黑木耳": "木耳",
    "青花菜": "西兰花",
    "玉米": "鲜玉米", "菜玉米": "鲜玉米",
    "小瓜": "西葫芦",
    "鱼腥草根": "折耳根",
    "芋儿": "芋头",
    "老南瓜": "南瓜",
}


def csv_name(name):
    """返回用于匹配 CSV 的品种名（无别名则原样返回）。"""
    return NAME_ALIAS.get(name, name)



def to8(name, cat12):
    if any(w in (name or "") for w in CHILI_WORDS):
        return "辣椒"
    return CAT12_TO_8.get(cat12, "其他")


# ---------- 1. 真实采集数据（重庆）----------
with connection.cursor() as cur:
    cur.execute("""
        SELECT product, YEAR(quote_date), MONTH(quote_date),
               MIN(price), MAX(price), AVG(price), COUNT(*)
        FROM market_quote
        WHERE (source='cnhnb_cq' OR place LIKE '重庆%')
          AND price > 0 AND price < 100
          AND CHAR_LENGTH(product) >= 2
        GROUP BY product, YEAR(quote_date), MONTH(quote_date)
    """)
    db_rows = cur.fetchall()

db = {}
for name, y, m, mn, mx, av, n in db_rows:
    db[(name, int(y), int(m))] = (float(mn), float(mx), float(av), int(n))
print("真实采集月度分组:", len(db), "| 品种:", len({k[0] for k in db}))

# ---------- 1b. 成交量表（惠农网供应成交额，全国口径）----------
vol = {}
try:
    with connection.cursor() as cur:
        cur.execute("""
            SELECT product, YEAR(quote_date), MONTH(quote_date),
                   SUM(gmv), SUM(volume), SUM(orders), SUM(items)
            FROM market_volume WHERE scope='全国'
            GROUP BY product, YEAR(quote_date), MONTH(quote_date)
        """)
        for name, y, m, gmv, v, o, items in cur.fetchall():
            vol[(name, int(y), int(m))] = (
                float(v or 0), None if o is None else int(o), int(items or 1)
            )
    print("成交量月度分组:", len(vol), "| 品种:", len({k[0] for k in vol}))
except Exception as exc:
    print("market_volume 不可用（跳过）:", exc)

# ---------- 1c. 逐笔真实成交（item_order：惠农网「在线成交」记录）----------
real_orders = {}
try:
    with connection.cursor() as cur:
        cur.execute("""
            SELECT product, YEAR(complete_date), MONTH(complete_date),
                   SUM(CASE WHEN unit='斤' THEN qty
                            WHEN unit IN ('公斤','千克','kg','KG') THEN qty*2
                            ELSE 0 END) AS jin,
                   COUNT(*) AS n
            FROM item_order
            WHERE complete_date IS NOT NULL
            GROUP BY product, YEAR(complete_date), MONTH(complete_date)
        """)
        for name, y, m, jin, n in cur.fetchall():
            real_orders[(name, int(y), int(m))] = (float(jin or 0), int(n))
    print("逐笔真实成交月度分组:", len(real_orders), "| 品种:", len({k[0] for k in real_orders}))
except Exception as exc:
    print("item_order 不可用（跳过）:", exc)



# ---------- 2. 自带 CSV（含 volume/orders）----------
csv = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
csv_idx = {}
for r in csv.itertuples(index=False):
    csv_idx[(r.name, int(r.year), int(r.month))] = (
        float(r.min_price), float(r.max_price), float(r.avg_price),
        float(r.volume), int(r.orders), r.category,
    )
print("CSV 月度记录:", len(csv_idx), "| 品种:", csv["name"].nunique())

# ---------- 3. 合并 ----------
# 别名只允许「一对一」映射：若多个库内品种都指向同一个 CSV/成交量品种
# （如 老姜/大黄姜/姜种/仔姜 都指向 生姜），就不能把同一份销量复制给它们，
# 否则等于凭空放大成交量。此时只保留精确同名匹配。
records = {}
source_flag = {}
db_names = {k[0] for k in db}

_ALIAS_TARGETS = {}
for _db_n, _csv_n in NAME_ALIAS.items():
    _ALIAS_TARGETS.setdefault(_csv_n, []).append(_db_n)

# CSV/成交量 表里的名字 -> 唯一允许映射到的库内品种（该名字本身不在库里，且只有一个来源）
UNIQUE_ALIAS = {
    csv_n: dbs[0]
    for csv_n, dbs in _ALIAS_TARGETS.items()
    if csv_n not in db_names and len(dbs) == 1
}


def lookup(table, name, y, m):
    """精确匹配优先；仅当别名目标唯一时才用别名匹配。"""
    hit = table.get((name, y, m))
    if hit is not None:
        return hit
    tgt = NAME_ALIAS.get(name)
    if tgt and UNIQUE_ALIAS.get(tgt) == name:
        return table.get((tgt, y, m))
    return None


for key, (mn, mx, av, n) in db.items():
    name, y, m = key
    c = lookup(csv_idx, name, y, m)
    if c:
        volume, orders = c[3], c[4]
        cat = c[5]
        source_flag[key] = "价格=实时库, 销量=CSV(重庆)"
    else:
        r = lookup(real_orders, name, y, m)
        if r and r[0] > 0:
            volume, orders = round(r[0], 2), r[1]
            source_flag[key] = "价格=实时库, 销量=逐笔成交(真实)"
        else:
            volume, orders = None, None
            source_flag[key] = "价格=实时库"
        cat = to8(name, classify(name)[1])
    records[key] = (name, cat, f"{y}/{m}", mn, mx, av, volume, orders)

# CSV 里有、但实时库完全没有该品种的，补进来（2023-2025）。
# 仅当 CSV 名能唯一对应到库内品种时才改名归并，否则保持 CSV 原名，避免重复计数。
for key, (mn, mx, av, volume, orders, cat) in csv_idx.items():
    name, y, m = key
    if name in db_names or key in records:
        continue
    out_name = UNIQUE_ALIAS.get(name, name)
    if (out_name, y, m) in records:
        continue
    records[(out_name, y, m)] = (out_name, cat, f"{y}/{m}", mn, mx, av, volume, orders)
    source_flag[(out_name, y, m)] = "价格+销量=CSV"

rows = sorted(records.values(), key=lambda r: (r[0], int(r[2].split("/")[0]), int(r[2].split("/")[1])))
print("合并后总行数:", len(rows), "| 品种:", len({r[0] for r in rows}))

with_vol = sum(1 for r in rows if r[6] is not None)
print(f"有 volume 的行: {with_vol} ({with_vol/len(rows)*100:.1f}%)")
years = defaultdict(int)
for r in rows:
    years[r[2].split("/")[0]] += 1
print("按年行数:", dict(sorted(years.items())))

# 保存中间结果，供写表脚本使用
pd.DataFrame(rows, columns=["name", "category", "yearMonth", "minPrice",
                            "maxPrice", "avgPrice", "volume", "orders"]
             ).to_pickle("_rows.pkl")
pd.Series(source_flag).to_pickle("_src.pkl")
print("已保存 _rows.pkl")
