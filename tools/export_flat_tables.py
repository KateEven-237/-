# -*- coding: utf-8 -*-
"""导出「拍平表」：把别名、基础信息预先并进事实表，绕过扣子 SQL 节点「单表」限制。

产物（覆盖到原目录）：
  fact_price_flat.csv   品种+别名+日期+价格+市场   —— 一次查询搞定「别名归一 + 查价」
  fact_volume_flat.csv  品种+别名+年+吨位          —— 一次查询搞定「别名归一 + 查量」
  dim_product_flat.csv  品种+别名+档案             —— 品种搜索/推介

用法：python tools/export_flat_tables.py
"""
import csv
import os

import pymysql

OUT = r"D:\AE\数据\扣子数据库"
DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

# 别名表：一个标准名可能对应多个口语（含自身）
ALIASES = {
    "番茄": ["西红柿", "洋柿子"],
    "土豆": ["马铃薯", "洋芋"],
    "莲花白": ["包菜", "卷心菜", "甘蓝", "圆白菜"],
    "青椒": ["尖椒", "辣椒"],
    "大白菜": ["白菜", "黄秧白"],
    "花菜": ["菜花", "花椰菜"],
    "洗葱": ["小葱", "葱"],
    "大葱": ["京葱"],
    "老姜": ["生姜", "姜"],
    "大蒜": ["蒜", "蒜头"],
    "红苕": ["红薯", "地瓜"],
    "瓢儿白": ["瓢白", "小白菜"],
    "西兰花": ["西兰花菜", "青花菜"],
    "红头火葱": ["红头葱"],
}

os.makedirs(OUT, exist_ok=True)
conn = pymysql.connect(**DB)
cur = conn.cursor()


def alias_str(product):
    """标准名 + 所有口语别名，用「、」连接，供 LIKE 匹配。"""
    names = [product] + ALIASES.get(product, [])
    return "、".join(dict.fromkeys(names))


def dump(filename, headers, rows):
    path = os.path.join(OUT, filename)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
    print("%-24s %6d 行  %6.0f KB" % (filename, len(rows), os.path.getsize(path) / 1024.0))


# ---------- 1. 价格拍平表 ----------
cur.execute("""
    SELECT product, quote_date, price, unit, place, source
    FROM market_quote
    WHERE quote_date >= DATE_SUB(CURDATE(), INTERVAL 500 DAY)
      AND price > 0 AND price < 100
    ORDER BY quote_date DESC, product
""")
price_rows = cur.fetchall()
rows = [(p, alias_str(p), d, pr, u, m, s) for p, d, pr, u, m, s in price_rows]
dump("fact_price_flat.csv",
     ["product", "aliases", "quote_date", "price", "unit", "market", "source"], rows)

# ---------- 2. 成交量拍平表（真实 + 推算，按年/月） ----------
cur.execute("""
    SELECT product, YEAR(quote_date) AS yr,
           ROUND(SUM(volume_ton),1) AS total_ton,
           ROUND(AVG(volume_ton),1) AS avg_ton,
           COUNT(DISTINCT quote_date) AS days
    FROM market_volume_ton
    GROUP BY product, YEAR(quote_date)
""")
vol_rows = [(p, y, t, a, d, "real") for p, y, t, a, d in cur.fetchall()]


# 月度也带上，方便问"某月卖了多少"
cur.execute("""
    SELECT product, DATE_FORMAT(quote_date,'%Y-%m') AS ym,
           ROUND(SUM(volume_ton),1) AS total_ton, COUNT(DISTINCT quote_date) AS days
    FROM market_volume_ton
    GROUP BY product, DATE_FORMAT(quote_date,'%Y-%m')
""")
month_map = {(p, ym): (t, d) for p, ym, t, d in cur.fetchall()}

rows = []
for p, yr, total, avg, days, kind in vol_rows:
    al = alias_str(p)
    rows.append((p, al, yr, "", total, avg, days, "year", "real"))
for (p, ym), (t, d) in sorted(month_map.items()):
    rows.append((p, alias_str(p), int(ym[:4]), ym, t, round(t / max(d, 1), 1), d, "month", "real"))
dump("fact_volume_flat.csv",
     ["product", "aliases", "yr", "ym", "total_ton", "avg_ton", "days", "granularity", "kind"], rows)

# ---------- 3. 品种档案拍平表（含别名与吨位） ----------
cur.execute("""
    SELECT product,
           COUNT(*) AS records,
           ROUND(AVG(price),2) AS avg_price,
           ROUND(MIN(price),2) AS min_price,
           ROUND(MAX(price),2) AS max_price,
           MIN(quote_date) AS first_date,
           MAX(quote_date) AS last_date,
           COUNT(DISTINCT place) AS markets
    FROM market_quote
    GROUP BY product
    ORDER BY records DESC
""")
prof = cur.fetchall()

ton_by_prod = {}
cur.execute("""
    SELECT product, ROUND(SUM(volume_ton),0) AS t
    FROM market_volume_ton GROUP BY product
""")
for p, t in cur.fetchall():
    ton_by_prod[p] = t

rows = [(p, alias_str(p), rec, ap, mi, ma, f1, l2, mk, ton_by_prod.get(p, 0))
        for p, rec, ap, mi, ma, f1, l2, mk in prof]
dump("dim_product_flat.csv",
     ["product", "aliases", "records", "avg_price", "min_price", "max_price",
      "first_date", "last_date", "markets", "total_ton"], rows)

cur.close()
conn.close()
print("\n已生成拍平表，目录:", OUT)
