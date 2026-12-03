# -*- coding: utf-8 -*-
"""从项目 CSV 的 img 列生成「品种 -> 图片URL」映射（仅用于展示，不含任何业务数据）。"""
import json
import os

import pandas as pd

SRC = r"maichine_lstm/Chongqing Vegetable data2023-2025.csv"
OUT = r"utils/product_images.json"

df = pd.read_csv(SRC, encoding="utf-8-sig", usecols=["name", "img"])
df = df.dropna(subset=["name", "img"])
mapping = {}
for name, img in zip(df["name"], df["img"]):
    name = str(name).strip()
    img = str(img).strip()
    if not name or not img.startswith("http"):
        continue
    mapping.setdefault(name, img)

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(mapping, f, ensure_ascii=False, indent=1)

print("已生成:", OUT, "| 品种数:", len(mapping))
print("样例:", list(mapping.items())[:3])
