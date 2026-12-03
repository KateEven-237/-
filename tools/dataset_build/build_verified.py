# -*- coding: utf-8 -*-
"""只用「可回溯的重庆真实数据」重建数据集（彻底剔除项目自带 CSV）。

数据来源（全部为爬取、每行可回溯 url）：
  1. cqnync —— 重庆双福国际农贸城日报（重庆市农业信息中心发布）
  2. cnhnb_cq —— 惠农网重庆行情
价格：按 品种 + 年月 聚合出 min / max / avg。
销量：重庆本地公开源（双福日报）只发布价格前十，不发布单品种交易量，
      因此 volume / orders 一律留空，不做任何推算。
"""
import os
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
sys.path.insert(0, os.getcwd())

import django
django.setup()

import pandas as pd
from django.db import connection
from utils.liveData import classify

CAT12_TO_8 = {
    "叶菜类": "叶菜", "甘蓝类": "叶菜", "芽苗类": "叶菜",
    "葱姜蒜类": "调味",
    "茄果菜类": "果菜", "瓜菜类": "果菜",
    "根茎菜类": "根茎",
    "食用菌": "菌菇",
    "豆菜类": "豆类",
    "水生菜类": "根茎",
    "菜用花类": "其他", "野菜特菜": "其他",
    "其他蔬菜": "其他",
}
CHILI_WORDS = ("辣椒", "小米辣", "尖椒", "螺丝椒", "线椒", "彩椒", "泡椒", "青椒")


def to8(name, cat12):
    if any(w in (name or "") for w in CHILI_WORDS):
        return "辣椒"
    return CAT12_TO_8.get(cat12, "其他")


# 1) 重庆真实行情（排除解析错位的脏价格）
with connection.cursor() as cur:
    cur.execute("""
        SELECT product, YEAR(quote_date) y, MONTH(quote_date) m,
               MIN(price), MAX(price), AVG(price), COUNT(*), MIN(source)
        FROM market_quote
        WHERE (source='cnhnb_cq' OR place LIKE '重庆%')
          AND price > 0 AND price < 100
          AND CHAR_LENGTH(product) >= 2
        GROUP BY product, y, m
    """)
    rows = cur.fetchall()

print("重庆真实月度分组:", len(rows), "| 品种:", len({r[0] for r in rows}))

out = []
for name, y, m, mn, mx, av, n, src in rows:
    cat = to8(name, classify(name)[1])
    out.append((name, cat, f"{int(y)}/{int(m)}", round(float(mn), 2),
                round(float(mx), 2), round(float(av), 2), None, None))

out.sort(key=lambda r: (r[0], int(r[2].split("/")[0]), int(r[2].split("/")[1])))
df = pd.DataFrame(out, columns=["name", "category", "yearMonth", "minPrice",
                                "maxPrice", "avgPrice", "volume", "orders"])
df.to_pickle("_rows_verified.pkl")

years = df["yearMonth"].map(lambda s: s.split("/")[0]).value_counts().sort_index()
print("总行数:", len(df), "| 品种:", df["name"].nunique())
print("按年:", years.to_dict())
print("时间范围:", df["yearMonth"].iloc[0] if False else
      "%s ~ %s" % (min(df["yearMonth"].map(lambda s: tuple(map(int, s.split('/'))))),
                   max(df["yearMonth"].map(lambda s: tuple(map(int, s.split('/')))))))
print("\n样例:")
print(df.head(6).to_string(index=False))

# 2) 全国成交量（惠农网逐笔成交）—— 单独导出，仅作参考，不混入重庆表
with connection.cursor() as cur:
    cur.execute("""
        SELECT product, DATE_FORMAT(complete_date,'%Y-%-m'), COUNT(*),
               SUM(CASE WHEN unit='斤' THEN qty
                        WHEN unit IN ('公斤','千克') THEN qty*2 ELSE 0 END)
        FROM item_order
        WHERE complete_date IS NOT NULL AND product <> ''
        GROUP BY product, DATE_FORMAT(complete_date,'%Y-%-m')
        ORDER BY product, 2
    """)
    vol = cur.fetchall()
pd.DataFrame(vol, columns=["name", "yearMonth", "orders", "volume"]).to_pickle("_vol_national.pkl")
print(f"\n全国逐笔成交月度分组: {len(vol)} 行 / {len({v[0] for v in vol})} 品种（单独 sheet，不并入重庆表）")
