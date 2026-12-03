# -*- coding: utf-8 -*-
"""导出「扣子数据库」可直接导入的扁平表。

产物目录：D:/AE/数据/扣子数据库/
  dim_product.csv          品种档案
  fact_price_daily.csv     近一年每日行情
  fact_price_month.csv     全量月度均价
  fact_volume_year.csv     每年每品种成交量
  fact_volume_month.csv    每月每品种成交量（真实 + 推算）

扣子数据库导入要求：一行一条记录、不要嵌套 JSON、表头用英文字段名。
"""
import csv
import os

import pymysql

OUT = r"D:\AE\数据\扣子数据库"
DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

os.makedirs(OUT, exist_ok=True)
conn = pymysql.connect(**DB)
cur = conn.cursor()


def dump(filename, headers, sql):
    cur.execute(sql)
    rows = cur.fetchall()
    path = os.path.join(OUT, filename)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
    print("%-24s %6d 行  %6.0f KB" % (filename, len(rows), os.path.getsize(path) / 1024.0))


# 1. 品种档案
dump("dim_product.csv",
     ["product", "records", "avg_price", "min_price", "max_price",
      "first_date", "last_date", "markets"],
     """
     SELECT product,
            COUNT(*)                              AS records,
            ROUND(AVG(price), 2)                  AS avg_price,
            ROUND(MIN(price), 2)                  AS min_price,
            ROUND(MAX(price), 2)                  AS max_price,
            MIN(quote_date)                       AS first_date,
            MAX(quote_date)                       AS last_date,
            COUNT(DISTINCT place)                 AS markets
     FROM market_quote
     GROUP BY product
     ORDER BY records DESC
     """)

# 2. 近一年每日行情
dump("fact_price_daily.csv",
     ["product", "quote_date", "price", "unit", "market", "source"],
     """
     SELECT product,
            quote_date,
            price,
            unit,
            place   AS market,
            source
     FROM market_quote
     WHERE quote_date >= DATE_SUB(CURDATE(), INTERVAL 400 DAY)
       AND price > 0 AND price < 100
     ORDER BY quote_date DESC, product
     """)

# 3. 全量月度均价
dump("fact_price_month.csv",
     ["product", "ym", "avg_price", "min_price", "max_price", "days"],
     """
     SELECT product,
            DATE_FORMAT(quote_date, '%Y-%m')      AS ym,
            ROUND(AVG(price), 2)                  AS avg_price,
            ROUND(MIN(price), 2)                  AS min_price,
            ROUND(MAX(price), 2)                  AS max_price,
            COUNT(DISTINCT quote_date)            AS days
     FROM market_quote
     WHERE price > 0 AND price < 100
     GROUP BY product, DATE_FORMAT(quote_date, '%Y-%m')
     ORDER BY ym DESC, product
     """)

# 4. 每年每品种成交量
dump("fact_volume_year.csv",
     ["product", "yr", "total_ton", "avg_ton", "days"],
     """
     SELECT product,
            YEAR(quote_date)                      AS yr,
            ROUND(SUM(volume_ton), 1)             AS total_ton,
            ROUND(AVG(volume_ton), 1)             AS avg_ton,
            COUNT(DISTINCT quote_date)            AS days
     FROM market_volume_ton
     GROUP BY product, YEAR(quote_date)
     ORDER BY yr DESC, total_ton DESC
     """)

# 5. 每月每品种成交量（真实 + 推算）
dump("fact_volume_month.csv",
     ["product", "ym", "total_ton", "avg_ton", "days", "kind"],
     """
     SELECT product,
            DATE_FORMAT(quote_date, '%Y-%m')      AS ym,
            ROUND(SUM(volume_ton), 1)             AS total_ton,
            ROUND(AVG(volume_ton), 1)             AS avg_ton,
            COUNT(DISTINCT quote_date)            AS days,
            'real'                                AS kind
     FROM market_volume_ton
     GROUP BY product, DATE_FORMAT(quote_date, '%Y-%m')
     UNION ALL
     SELECT product,
            DATE_FORMAT(quote_date, '%Y-%m')      AS ym,
            ROUND(SUM(ton_est), 1)                AS total_ton,
            ROUND(AVG(ton_est), 1)                AS avg_ton,
            COUNT(DISTINCT quote_date)            AS days,
            'est'                                 AS kind
     FROM market_volume_est
     GROUP BY product, DATE_FORMAT(quote_date, '%Y-%m')
     """)

# 6. 品种别名（口语 -> 标准名），扣子里查不到时先查这张表
ALIAS = [
    ("西红柿", "番茄"), ("洋柿子", "番茄"), ("番茄", "番茄"),
    ("土豆", "土豆"), ("洋芋", "土豆"), ("马铃薯", "土豆"),
    ("包菜", "莲花白"), ("卷心菜", "莲花白"), ("甘蓝", "莲花白"),
    ("尖椒", "青椒"), ("青椒", "青椒"), ("辣椒", "青椒"),
    ("白菜", "大白菜"), ("大白菜", "大白菜"),
    ("菜花", "花菜"), ("花菜", "花菜"),
    ("葱", "洗葱"), ("小葱", "洗葱"), ("大葱", "大葱"),
    ("姜", "老姜"), ("生姜", "老姜"),
    ("蒜", "大蒜"), ("蒜头", "大蒜"),
    ("红薯", "红苕"), ("地瓜", "红苕"),
    ("瓢白", "瓢儿白"), ("西兰花菜", "西兰花"),
]
path = os.path.join(OUT, "dim_alias.csv")
with open(path, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["alias", "canonical"])
    for a, c in ALIAS:
        w.writerow([a, c])
print("%-24s %6d 行  %6.0f KB" % ("dim_alias.csv", len(ALIAS), os.path.getsize(path)/1024.0))

cur.close()
conn.close()
print("\n输出目录:", OUT)
