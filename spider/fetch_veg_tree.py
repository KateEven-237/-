# -*- coding: utf-8 -*-
"""解析惠农网蔬菜官方分类树，保存为 JSON。"""
import io
import json
import os
import sys

import requests
from lxml import etree

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

CK = open("cnhnb_cookie.txt", encoding="utf-8").read().strip()
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0")
H = {"user-agent": UA, "cookie": CK, "referer": "https://www.cnhnb.com/hangqing/sczw/"}

r = requests.get("https://www.cnhnb.com/hangqing/sczw/", headers=H, timeout=20)
r.encoding = "utf-8"
e = etree.HTML(r.text)

tree = {}
rows = e.xpath('//li[contains(@class,"sub-row")]')
print("sub-rows:", len(rows))
for row in rows:
    cat = "".join(row.xpath('.//span[contains(@class,"second-cate-item")]//text()')).strip()
    if not cat:
        continue
    items = {}
    for a in row.xpath('.//a[contains(@class,"third-cate-item")]'):
        name = "".join(a.itertext()).strip()
        href = a.get("href") or ""
        if name:
            items[name] = href
    if items:
        tree[cat] = items

print("categories:", list(tree.keys()))
total = 0
for cat, items in tree.items():
    print(" ", cat, len(items), list(items)[:6])
    total += len(items)
print("total varieties:", total)

out = os.path.join("..", "utils", "veg_categories.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(tree, f, ensure_ascii=False, indent=1)
print("saved:", out)
