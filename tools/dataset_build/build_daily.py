# -*- coding: utf-8 -*-
"""生成「日级」重庆真实数据集 + 月度汇总，写入工作簿。

为什么主表改成日级：
  重庆真实数据只有 60 个品种、60 个月 → 月度最多约 3,600 行，达不到 7,700 行的训练要求；
  而双福日报本身是按日发布，日级自然就有 15,000+ 行，全部可回溯。
"""
import os
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
sys.path.insert(0, os.getcwd())

import django
django.setup()

import pandas as pd
from django.db import connection
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from utils.liveData import classify

SRC = r"D:\下载\数据需求.xlsx"
OUT = sys.argv[1] if len(sys.argv) > 1 else r"D:\下载\数据需求_重庆真实日级_20261130.xlsx"

CAT12_TO_8 = {
    "叶菜类": "叶菜", "甘蓝类": "叶菜", "芽苗类": "叶菜",
    "葱姜蒜类": "调味",
    "茄果类": "果菜", "茄果菜类": "果菜", "瓜菜类": "果菜",
    "根茎菜类": "根茎",
    "食用菌": "菌菇",
    "豆菜类": "豆类",
    "水生菜类": "根茎",
    "菜用花类": "其他", "野菜特菜": "其他",
    "其他蔬菜": "其他",
}
CHILI = ("辣椒", "小米辣", "尖椒", "螺丝椒", "线椒", "彩椒", "泡椒", "青椒")


def to8(name, cat12):
    if any(w in (name or "") for w in CHILI):
        return "辣椒"
    return CAT12_TO_8.get(cat12, "其他")


# ---------- 日级 ----------
with connection.cursor() as cur:
    cur.execute("""
        SELECT product, quote_date, MIN(price), MAX(price), AVG(price), COUNT(*),
               MIN(source), MIN(url)
        FROM market_quote
        WHERE (source='cnhnb_cq' OR place LIKE '重庆%')
          AND price > 0 AND price < 100
          AND CHAR_LENGTH(product) >= 2
        GROUP BY product, quote_date
        ORDER BY quote_date, product
    """)
    daily = cur.fetchall()

rows = []
for name, d, mn, mx, av, n, src, url in daily:
    rows.append((name, to8(name, classify(name)[1]), d.strftime("%Y/%m/%d"),
                 round(float(mn), 2), round(float(mx), 2), round(float(av), 2),
                 None, None, src, (url or "")[:120]))
dfd = pd.DataFrame(rows, columns=["name", "category", "date", "minPrice", "maxPrice",
                                  "avgPrice", "volume", "orders", "source", "url"])

# ---------- 月度汇总 ----------
mask = dfd["date"].str.slice(0, 7)          # 2026/11
dfm = (dfd.assign(ym=mask)
          .groupby(["name", "category", "ym"], as_index=False)
          .agg(minPrice=("minPrice", "min"), maxPrice=("maxPrice", "max"),
               avgPrice=("avgPrice", "mean"), days=("date", "nunique")))
dfm["avgPrice"] = dfm["avgPrice"].round(2)
dfm = dfm.rename(columns={"ym": "yearMonth"})
dfm = dfm[["name", "category", "yearMonth", "minPrice", "maxPrice", "avgPrice"]]
dfm["volume"] = None
dfm["orders"] = None

# ---------- 全国成交量参考 ----------
with connection.cursor() as cur:
    cur.execute("""
        SELECT product, DATE_FORMAT(complete_date,'%Y/%-m'), COUNT(*),
               SUM(CASE WHEN unit='斤' THEN qty WHEN unit IN ('公斤','千克') THEN qty*2 ELSE 0 END)
        FROM item_order WHERE complete_date IS NOT NULL AND product <> ''
        GROUP BY product, 2 ORDER BY product, 2
    """)
    vol = pd.DataFrame(cur.fetchall(), columns=["name", "yearMonth", "orders", "volume_jin"])

print("日级行数:", len(dfd), "| 品种:", dfd["name"].nunique(),
      "| 日期:", dfd["date"].min(), "~", dfd["date"].max())
print("月度行数:", len(dfm), "| 品种:", dfm["name"].nunique())
print("来源分布:", dfd["source"].value_counts().to_dict())

# ---------- 写工作簿 ----------
wb = load_workbook(SRC)
for n in ("数据(日级)", "数据(月度)", "全国成交量参考", "说明"):
    if n in wb.sheetnames:
        del wb[n]

HEAD_FILL = PatternFill("solid", fgColor="2E7D32")
HEAD_FONT = Font(bold=True, color="FFFFFF", size=11)
THIN = Side(style="thin", color="D8E3DC")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def sheet(title, headers, data, widths, num_cols=()):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for r in data:
        ws.append(list(r))
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER
    ws.row_dimensions[1].height = 22
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(headers)):
        for cell in row:
            cell.border = BORDER
            if cell.column in num_cols:
                cell.number_format = "0.00"
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{chr(64 + len(headers))}{ws.max_row}"
    return ws


ws1 = sheet("数据(日级)",
            ["name", "category", "date", "minPrice", "maxPrice", "avgPrice",
             "volume", "orders", "source", "url"],
            dfd.itertuples(index=False),
            {"A": 14, "B": 10, "C": 12, "D": 10, "E": 10, "F": 10,
             "G": 10, "H": 10, "I": 14, "J": 30}, num_cols=(4, 5, 6))

ws2 = sheet("数据(月度)",
            ["name", "category", "yearMonth", "minPrice", "maxPrice", "avgPrice", "volume", "orders"],
            dfm.itertuples(index=False),
            {"A": 14, "B": 10, "C": 11, "D": 10, "E": 10, "F": 10, "G": 10, "H": 10},
            num_cols=(4, 5, 6))

ws3 = sheet("全国成交量参考", ["name", "yearMonth", "orders", "volume_jin"],
            vol.itertuples(index=False),
            {"A": 14, "B": 11, "C": 10, "D": 13}, num_cols=(3, 4))

info = wb.create_sheet("说明")
info.append(["数据说明（重庆真实数据 · 日级）"])
info["A1"].font = Font(bold=True, size=14, color="1B5E20")
lines = [
    ("", ""),
    ("生成时间", "2026-11-30"),
    ("日级行数", len(dfd)),
    ("月度行数", len(dfm)),
    ("品种数", dfd["name"].nunique()),
    ("时间范围", f"{dfd['date'].min()} ~ {dfd['date'].max()}"),
    ("", ""),
    ("为什么主表是日级", "重庆真实数据只有约 60 个品种、60 个月，月度最多约 3,600 行，"
                          "达不到 7,700 行的训练要求；双福日报本身按日发布，日级天然有 15,000+ 行，"
                          "且每行都能回溯原网页。月度表仍保留，供按原格式使用。"),
    ("来源（全部爬取）", "重庆双福国际农贸城日报 cqnync.cn；惠农网重庆行情 cnhnb.com；"
                          "中国农业网重庆供应 zgny.com（如已采到）。每行 source 列标明来源，url 可回溯。"),
    ("同一天多来源是否重复", "是，允许保留：同一品种同一天若有多个采集方（双福/惠农网/中国农业网），"
                              "各出一行，source 列区分，不互相覆盖。"),
    ("已剔除", "项目自带 maichine_lstm/Chongqing Vegetable data2023-2025.csv 的 5,472 行已全部移除"
               "（来源不可追溯，与真实重庆行情相关系数仅 0.136）。"),
    ("volume / orders", "重庆本地公开源不发布单品种成交量，主表一律留空。"
                         "惠农网逐笔成交（全国口径，非重庆）单列在「全国成交量参考」。"),
]
for k, v in lines:
    info.append([k, v])
    if k and v and not k.startswith("来源"):
        info.cell(row=info.max_row, column=1).font = Font(bold=True, color="2E7D32")
info.column_dimensions["A"].width = 26
info.column_dimensions["B"].width = 110
for row in info.iter_rows(min_row=2, max_row=info.max_row, max_col=2):
    row[1].alignment = Alignment(wrap_text=True, vertical="top")

wb.active = wb.sheetnames.index("数据(日级)")
wb.save(OUT)
print("已保存:", OUT)
print("工作表:", wb.sheetnames)
