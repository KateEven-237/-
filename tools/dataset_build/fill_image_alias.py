# -*- coding: utf-8 -*-
"""按别名补全「品种 -> 图片」，覆盖重庆实际出现的叫法。"""
import json
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402

MAP_FILE = "utils/product_images.json"
with open(MAP_FILE, encoding="utf-8") as f:
    base = json.load(f)

# 重庆叫法 -> CSV 里的叫法（同一种菜，图片可共用）
ALIAS = {
    "番茄": "西红柿", "老姜": "生姜", "大黄姜": "生姜", "姜种": "生姜", "仔姜": "生姜",
    "洗葱": "小葱", "红头火葱": "小葱", "大葱": "大葱",
    "青椒": "辣椒", "红小米辣": "辣椒",
    "蒜薹": "蒜苔", "豇豆": "豆角", "藤藤菜": "空心菜",
    "红苕": "红薯", "苕尖": "红苕颠",
    "莲花白": "包菜", "瓢儿白": "小白菜", "大白菜": "小白菜",
    "黑木耳": "木耳", "鱼腥草根": "折耳根", "芋儿": "芋头",
    "小瓜": "西葫芦", "玉米": "鲜玉米", "菜玉米": "鲜玉米",
    "青花菜": "西兰花", "老南瓜": "南瓜",
    "魔芋": "魔芋", "贡菜": "贡菜", "莲藕": "莲藕", "山药": "山药",
}

with connection.cursor() as cur:
    cur.execute("""
        SELECT DISTINCT product FROM market_quote
        WHERE (source='cnhnb_cq' OR place LIKE '重庆%%')
          AND price > 0 AND price < 100 AND CHAR_LENGTH(product) >= 2
    """)
    products = [r[0] for r in cur.fetchall()]

filled, missing = 0, []
for p in products:
    if p in base:
        continue
    target = ALIAS.get(p)
    if target and target in base:
        base[p] = base[target]
        filled += 1
    else:
        missing.append(p)

with open(MAP_FILE, "w", encoding="utf-8") as f:
    json.dump(base, f, ensure_ascii=False, indent=1)

total = len(products)
have = len([p for p in products if p in base])
print("重庆品种:", total, "| 有图:", have, "| 缺图:", total - have)
print("本次按别名补:", filled)
print("仍缺:", missing)
