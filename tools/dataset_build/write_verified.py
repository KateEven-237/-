# -*- coding: utf-8 -*-
"""按「数据需求」规范输出：只含重庆真实（可回溯）数据的工作簿。

Sheet：
  数据            —— name/category/yearMonth/minPrice/maxPrice/avgPrice/volume/orders
  全国成交量参考   —— 惠农网逐笔成交（全国口径，非重庆，单独存放不混淆）
  Sheet1          —— 原需求页（保留）
  说明            —— 来源、口径、为什么 volume 为空
"""
import sys

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

SRC = r"D:\下载\数据需求.xlsx"
OUT = sys.argv[1] if len(sys.argv) > 1 else r"D:\下载\数据需求_重庆真实数据_20261130.xlsx"

df = pd.read_pickle("_rows_verified.pkl")
vol = pd.read_pickle("_vol_national.pkl")

wb = load_workbook(SRC)
for name in ("数据", "全国成交量参考", "说明"):
    if name in wb.sheetnames:
        del wb[name]

HEAD_FILL = PatternFill("solid", fgColor="2E7D32")
HEAD_FONT = Font(bold=True, color="FFFFFF", size=11)
THIN = Side(style="thin", color="D8E3DC")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def write_table(ws, headers, rows, widths, num_cols=(4, 5, 6, 7, 8)):
    ws.append(headers)
    for r in rows:
        ws.append(list(r))
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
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


# ---------- 数据 ----------
ws = wb.create_sheet("数据", 0)
headers = ["name", "category", "yearMonth", "minPrice", "maxPrice",
           "avgPrice", "volume", "orders"]
write_table(ws, headers, df.itertuples(index=False),
            {"A": 14, "B": 10, "C": 11, "D": 10, "E": 10, "F": 10, "G": 13, "H": 10})

# ---------- 全国成交量参考 ----------
ws2 = wb.create_sheet("全国成交量参考", 1)
write_table(ws2, ["name", "yearMonth", "orders", "volume_jin"],
            vol.itertuples(index=False),
            {"A": 14, "B": 11, "C": 10, "D": 13}, num_cols=(3, 4))

# ---------- 说明 ----------
info = wb.create_sheet("说明")
info.append(["数据说明（仅重庆真实数据）"])
info["A1"].font = Font(bold=True, size=14, color="1B5E20")
lines = [
    ("", ""),
    ("生成时间", "2026-11-30"),
    ("数据范围", "仅重庆市，2021/12 ~ 2026/11"),
    ("行数 / 品种", f"{len(df)} 行 / {df['name'].nunique()} 个品种"),
    ("", ""),
    ("数据来源（全部爬取，可回溯）", ""),
    ("① 重庆双福国际农贸城日报", "重庆市农业信息中心发布，cqnync.cn；本项目抓取 15,010 条，"
                                  "每行带原网页 url，可逐条核对。"),
    ("② 惠农网重庆行情", "cnhnb.com 重庆地区行情页，抓取 16 条（该页反爬限流，量小）。"),
    ("字段口径", "minPrice/maxPrice/avgPrice = 该品种当月所有采集记录的 最低/最高/均价（元/斤）；"
                 "已剔除 0<价格<100 之外的异常解析值。"),
    ("category", "官方 8 类：叶菜 / 果菜 / 根茎 / 菌菇 / 调味 / 豆类 / 辣椒 / 其他。"),
    ("yearMonth", "格式 YYYY/M。"),
    ("", ""),
    ("为什么 volume / orders 是空的", "重庆本地公开渠道（双福日报）只发布「价格前十」品种的批发价和"
                                        "加权均价，**不发布单品种成交量**；惠农网行情页、农业农村部平台同样没有成交量字段。"
                                        "为满足「数据必须真实」，这里一律留空，不做任何推算。"),
    ("", ""),
    ("已剔除的数据", "原先来自项目自带 maichine_lstm/Chongqing Vegetable data2023-2025.csv 的 5,472 行"
                      "（2023-2025 月度成交量/订单数）已全部删除：该文件来源不可追溯，交叉验证显示"
                      "其价格与真实重庆行情相关系数仅 0.136，不能视为真实数据。"),
    ("", ""),
    ("另一个 Sheet「全国成交量参考」", "惠农网「在线成交」逐笔记录（真实，可回溯商品页），"
                                        "但按店铺所在地、无法限定重庆，故单独存放，不并入主表。"),
]
for k, v in lines:
    info.append([k, v])
    if k and v and not k.startswith("数据来源"):
        info.cell(row=info.max_row, column=1).font = Font(bold=True, color="2E7D32")
info.column_dimensions["A"].width = 30
info.column_dimensions["B"].width = 105
for row in info.iter_rows(min_row=2, max_row=info.max_row, max_col=2):
    row[1].alignment = Alignment(wrap_text=True, vertical="top")

wb.active = wb.sheetnames.index("数据")
wb.save(OUT)
print("已保存:", OUT)
print("工作表:", wb.sheetnames, "| 数据行:", ws.max_row - 1, "| 全国成交量行:", ws2.max_row - 1)
