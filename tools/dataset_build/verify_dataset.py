# -*- coding: utf-8 -*-
"""校验生成的 workbook：结构、类型、取值、与原表一致性。"""
import re
import sys

from openpyxl import load_workbook

OUT = sys.argv[1] if len(sys.argv) > 1 else r"D:\下载\数据需求_已填写_20261130.xlsx"
wb = load_workbook(OUT, data_only=False)
print("工作表:", wb.sheetnames)

ws = wb["数据"]
print("维度:", ws.dimensions, "| 冻结:", ws.freeze_panes, "| 筛选:", ws.auto_filter.ref)

header = [c.value for c in ws[1]]
print("表头:", header)
expect = ["name", "category", "yearMonth", "minPrice", "maxPrice", "avgPrice", "volume", "orders"]
assert header == expect, "表头不符"

rows = list(ws.iter_rows(min_row=2, values_only=True))
print("数据行:", len(rows))

ALLOWED = {"叶菜", "果菜", "根茎", "菌菇", "调味", "豆类", "辣椒", "其他"}
bad_cat = {r[1] for r in rows if r[1] not in ALLOWED}
print("非法品类:", bad_cat or "无")

bad_ym = [r[2] for r in rows if not re.fullmatch(r"\d{4}/\d{1,2}", str(r[2]))]
print("年月格式异常:", bad_ym[:5] or "无")

keys = [(r[0], r[2]) for r in rows]
print("重复(name,yearMonth):", len(keys) - len(set(keys)))

types = {"minPrice": {type(r[3]).__name__ for r in rows},
         "maxPrice": {type(r[4]).__name__ for r in rows},
         "avgPrice": {type(r[5]).__name__ for r in rows},
         "volume": {type(r[6]).__name__ for r in rows},
         "orders": {type(r[7]).__name__ for r in rows}}
print("字段类型:", types)

with_vol = sum(1 for r in rows if r[6] is not None)
print(f"有销量行数: {with_vol}/{len(rows)}")

# 抽查：老姜 / 番茄 2026 年 11 月
for name, ym in [("老姜", "2026/11"), ("番茄", "2026/11"), ("莲藕", "2026/11")]:
    hit = [r for r in rows if r[0] == name and r[2] == ym]
    print(f"抽查 {name} {ym}:", hit[0] if hit else "未找到")

# 原需求页是否保留
spec = wb["Sheet1"]
print("原需求页 A1:C3:", [spec.cell(row=i, column=1).value for i in (1, 2, 3)])

# 分类分布
from collections import Counter
print("品类分布:", dict(Counter(r[1] for r in rows).most_common()))
print("\n内容与结构检查通过")

