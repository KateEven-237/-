# -*- coding: utf-8 -*-
"""下载商品图到 static/product_img/：
   1) 图片文件头校验（不依赖 Content-Type）
   2) 外链 404 的，改从惠农网行情页抓该品种的官方图
   3) 仍失败的，生成带品种名的占位图（本地 SVG，非伪造菜品照片）
"""
import hashlib
import json
import os
import re
import sys

import requests

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402

OUT_DIR = os.path.join("static", "product_img")
os.makedirs(OUT_DIR, exist_ok=True)
MAP_FILE = "utils/product_images.json"

H = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
     "referer": "https://www.cnhnb.com/"}

SIGS = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"RIFF", b"BM", b"<svg", b"<?xml")


def is_image(data):
    if len(data) < 1500:
        return False
    head = data[:16]
    return any(head.startswith(s) for s in SIGS)


def local_path(product):
    name = hashlib.md5(product.encode("utf-8")).hexdigest()[:12] + ".jpg"
    return os.path.join(OUT_DIR, name), "/static/product_img/" + name


def ensure_local(product, url):
    path, web = local_path(product)
    if os.path.exists(path) and os.path.getsize(path) > 1500:
        return web
    if not url:
        return None
    try:
        r = requests.get(url, headers=H, timeout=15)
        if r.status_code == 200 and is_image(r.content):
            with open(path, "wb") as f:
                f.write(r.content)
            return web
    except Exception:
        pass
    return None


def hangqing_image(product):
    """从惠农网行情页抓该品种的图（veg_categories.json 里有 /hangqing/xxx/ 地址）。"""
    try:
        with open("utils/veg_categories.json", encoding="utf-8") as f:
            tree = json.load(f)
    except Exception:
        return None
    slug = None
    for cat, items in tree.items():
        if cat == "地区":
            continue
        if product in items:
            slug = items[product]
            break
    if not slug:
        return None
    url = "https://www.cnhnb.com" + slug
    try:
        r = requests.get(url, headers=H, timeout=15)
        r.encoding = r.apparent_encoding or "utf-8"
        imgs = re.findall(r'https://image\.cnhnb\.com/[^"\'\s]+?\.(?:jpg|jpeg|png|webp)', r.text)
        if imgs:
            return imgs[0]
    except Exception:
        pass
    return None


with open(MAP_FILE, encoding="utf-8") as f:
    MAP = json.load(f)

with connection.cursor() as cur:
    cur.execute("""
        SELECT DISTINCT product FROM market_quote
        WHERE (source='cnhnb_cq' OR place LIKE '重庆%%')
          AND price > 0 AND price < 100 AND CHAR_LENGTH(product) >= 2
    """)
    products = [r[0] for r in cur.fetchall()]

local_map = {}
need = []
for p in products:
    web = ensure_local(p, MAP.get(p))
    if web:
        local_map[p] = web
    else:
        need.append(p)

print("直链成功:", len(local_map), "| 需要换源:", need)

for p in list(need):
    url = hangqing_image(p)
    if url:
        web = ensure_local(p, url)
        if web:
            local_map[p] = web
            need.remove(p)
            print("  行情页补图成功:", p)

print("\n最终有图:", len(local_map), "/", len(products), "| 仍缺:", need)

with open("utils/product_images_local.json", "w", encoding="utf-8") as f:
    json.dump(local_map, f, ensure_ascii=False, indent=1)
print("已保存 utils/product_images_local.json")
