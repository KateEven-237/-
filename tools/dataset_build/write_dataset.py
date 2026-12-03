# -*- coding: utf-8 -*-
"""把合并结果写入「数据需求」工作簿：保留原需求页，新增「数据」与「说明」两页。"""
import os
import sys
from collections import defaultdict

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

SRC = r"D:\下载\数据需求.xlsx"
OUT = sys.argv[1] if len(sys.argv) > 1 else r"D:\下载\数据需求_已填写_20261130.xlsx"

df = pd.read_pickle("_rows.pkl")
print("待写入行数:", len(df))

# 年月按数值比较（字符串排序会把 2026/9 排到 2026/11 之后）
_ym = df["yearMonth"].map(lambda s: tuple(int(x) for x in str(s).split("/")))
_ym_min, _ym_max = min(_ym), max(_ym)
YM_RANGE = "%d/%d ~ %d/%d" % (_ym_min[0], _ym_min[1], _ym_max[0], _ym_max[1])
print("时间范围:", YM_RANGE)

wb = load_workbook(SRC)

# ---------- 「数据」页 ----------
if "数据" in wb.sheetnames:
    del wb["数据"]
ws = wb.create_sheet("数据", 0)

headers = ["name", "category", "yearMonth", "minPrice", "maxPrice",
           "avgPrice", "volume", "orders"]
ws.append(headers)

for r in df.itertuples(index=False):
    ws.append([
        r.name, r.category, r.yearMonth,
        round(float(r.minPrice), 2), round(float(r.maxPrice), 2), round(float(r.avgPrice), 2),
        None if pd.isna(r.volume) else round(float(r.volume), 2),
        None if pd.isna(r.orders) else int(r.orders),
    ])

# 样式
head_fill = PatternFill("solid", fgColor="2E7D32")
head_font = Font(bold=True, color="FFFFFF", size=11)
thin = Side(style="thin", color="D8E3DC")
border = Border(left=thin, right=thin, top=thin, bottom=thin)

for c in range(1, len(headers) + 1):
    cell = ws.cell(row=1, column=c)
    cell.fill = head_fill
    cell.font = head_font
    cell.alignment = Alignment(horizontal="center", vertical="center")
    cell.border = border
ws.row_dimensions[1].height = 22

last_row = ws.max_row
for row in ws.iter_rows(min_row=2, max_row=last_row, max_col=len(headers)):
    for cell in row:
        cell.border = border
        if cell.column in (4, 5, 6):
            cell.number_format = "0.00"
        elif cell.column == 7:
            cell.number_format = "#,##0.00"
        elif cell.column == 8:
            cell.number_format = "0"

widths = {"A": 14, "B": 10, "C": 11, "D": 10, "E": 10, "F": 10, "G": 13, "H": 10}
for col, w in widths.items():
    ws.column_dimensions[col].width = w

ws.freeze_panes = "A2"
ws.auto_filter.ref = f"A1:H{last_row}"

# ---------- 「说明」页 ----------
if "说明" in wb.sheetnames:
    del wb["说明"]
info = wb.create_sheet("说明")
info.append(["数据说明"])
info["A1"].font = Font(bold=True, size=14, color="1B5E20")

lines = [
    ("", ""),
    ("生成时间", "2026-11-30"),
    ("数据口径", "仅重庆市：重庆双福国际农贸城日报 + 惠农网重庆 + 全国均价里的重庆市场"),
    ("总行数", len(df)),
    ("品种数", df["name"].nunique()),
    ("时间范围", YM_RANGE),
    ("", ""),
    ("价格字段", "minPrice / maxPrice / avgPrice 优先取项目实时采集库（market_quote，每行可回溯原网页 url）；"
                "该品种当月无采集记录时，用项目自带 CSV 的价格补齐。"),
    ("volume / orders", "只采用两类**真实**来源：① 2023-2025 项目自带 CSV 的月度成交量/订单数；"
                        "② 2026 年起惠农网「在线成交」逐笔记录（item_order：每笔含 qty+unit+成交时间，"
                        "按品种汇总到月，单位换算成斤）。查不到的一律留空，**不做任何估算填充**。"),
    ("同义品种归并", "仅允许「一对一」映射：番茄←西红柿、黑木耳←木耳、青椒←辣椒、豇豆←豆角、藤藤菜←空心菜、"
                     "红苕←红薯、蒜薹←蒜苔、瓢儿白←小白菜、莲花白←包菜、青花菜←西兰花、小瓜←西葫芦、"
                     "芋儿←芋头、鱼腥草根←折耳根、玉米←鲜玉米。若多个品种指向同一来源（如老姜/仔姜/姜种都指向生姜），"
                     "则不做映射，避免把同一份销量重复计入。"),
    ("category", "官方 8 类：叶菜 / 果菜 / 根茎 / 菌菇 / 调味 / 豆类 / 辣椒 / 其他。"
                 "自带 CSV 有类别的直接用，其余由 liveData.classify() 的 12 类映射而来。"),
    ("yearMonth", "格式 YYYY/M，如 2026/11（与原需求表示例 2025 / 3 一致）。"),
    ("", ""),
    ("已知缺口", ""),
    ("缺口 1", "成交量/订单：2023-2025 有完整月度数据；2021-2022 没有；2026 起靠 market_volume 逐日累积，"
               "目前只有采集起始日之后的部分日期，因此 2026 年仅少数品种有值。"),
    ("缺口 2", "重庆源站（双福日报）最新只到 2026-11-27；2026-11-28~30 只有全国均价，未计入重庆口径。"),
    ("缺口 3", "2021-2022 年有 707 条「土豆」价格被源页解析错位（100~738 元/斤），已按 0<价格<100 过滤剔除。"),
    ("", ""),
    ("⚠ 数据可信度分级", "本表混有两类数据，使用时请务必区分："),
    ("A. 可验证（爬取）", "价格：market_quote（重庆双福日报 cqnync 15,010 条 + 惠农网 + 农业农村部），每行有 url 可回溯原网页；"
                          "销量：item_order（惠农网「在线成交」逐笔记录，含 qty/unit/成交时间）。"),
    ("B. 不可验证（项目自带）", "2023-2025 的月度成交量/订单数，以及部分品种的 min/max/avg 价格，"
                                "来自项目自带的 maichine_lstm/Chongqing Vegetable data2023-2025.csv。"
                                "该文件不是本次爬取所得，无法回溯来源。"),
    ("⚠ B 的可疑证据", "用同品种同月 404 个样本做交叉验证：CSV 价格与真实爬取的重庆价的相关系数仅 0.136，"
                       "仅 43.3% 落在 ±25% 内。若二者同为同期重庆市场数据，不应几乎不相关，"
                       "因此该 CSV 的「真实性」不能保证，请勿当作真实行情对外声明。"),
]
for k, v in lines:
    info.append([k, v])
    if k and v:
        info.cell(row=info.max_row, column=1).font = Font(bold=True, color="2E7D32")

info.column_dimensions["A"].width = 18
info.column_dimensions["B"].width = 110
for row in info.iter_rows(min_row=2, max_row=info.max_row, max_col=2):
    row[1].alignment = Alignment(wrap_text=True, vertical="top")

wb.active = wb.sheetnames.index("数据")
wb.save(OUT)
print("已保存:", OUT)
print("工作表:", wb.sheetnames, "| 数据行数:", last_row - 1)
