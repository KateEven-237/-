# -*- coding: utf-8 -*-
"""给数据需求工作簿追加「成交量(推算 2022-2026)」与月度汇总。"""
import sys

import pymysql
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

PATH = sys.argv[1]
DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

conn = pymysql.connect(**DB)
with conn.cursor() as cur:
    cur.execute("""
        SELECT product, quote_date, rank_no, ton_est, price
        FROM market_volume_est ORDER BY quote_date, rank_no
    """)
    rows = cur.fetchall()
    cur.execute("""
        SELECT product, DATE_FORMAT(quote_date,'%Y/%c') ym, COUNT(*) days,
               ROUND(AVG(ton_est),1) avg_ton, ROUND(SUM(ton_est),1) total_ton
        FROM market_volume_est GROUP BY product, ym ORDER BY ym, total_ton DESC
    """)
    monthly = cur.fetchall()
conn.close()

wb = load_workbook(PATH)
FILL = PatternFill("solid", fgColor="C62828")
FONT = Font(bold=True, color="FFFFFF", size=11)
THIN = Side(style="thin", color="F0D8D8")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def sheet(title, headers, data, widths, num_cols=()):
    if title in wb.sheetnames:
        del wb[title]
    ws = wb.create_sheet(title)
    ws.append(headers)
    for r in data:
        ws.append(list(r))
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font = FILL, FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(headers)):
        for cell in row:
            cell.border = BORDER
            if cell.column in num_cols:
                cell.number_format = "#,##0.0"
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:%s%d" % (chr(64 + len(headers)), ws.max_row)


sheet("成交量(推算·日)",
      ["product", "date", "rank", "ton_est", "price"],
      [(p, d.strftime("%Y/%m/%d"), int(r), float(t), float(pr or 0)) for p, d, r, t, pr in rows],
      {"A": 14, "B": 12, "C": 7, "D": 11, "E": 9}, num_cols=(3, 4, 5))

sheet("成交量(推算·月)",
      ["product", "yearMonth", "days", "avg_ton", "total_ton"],
      [(p, ym, int(d), float(a), float(t)) for p, ym, d, a, t in monthly],
      {"A": 14, "B": 11, "C": 8, "D": 11, "E": 13}, num_cols=(3, 4, 5))

wb.save(PATH)
print("已追加：成交量(推算·日) %d 行、成交量(推算·月) %d 行" % (len(rows), len(monthly)))
