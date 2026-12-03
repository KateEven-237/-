# -*- coding: utf-8 -*-
"""为仍然缺图的品种，从惠农网供应列表里按标题匹配抓图并下载到本地。"""
import hashlib
import json
import os
import re
import sys
import time

import requests
from lxml import etree

OUT_DIR = os.path.join("static", "product_img")
os.makedirs(OUT_DIR, exist_ok=True)
MAP_FILE = "utils/product_images_local.json"

H = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
     "referer": "https://www.cnhnb.com/",
     "accept-language": "zh-CN,zh;q=0.9"}
LIST = "https://www.cnhnb.com/p/sczw-0-0-0-0-{page}/"

SIGS = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"RIFF", b"BM")

# 缺图品种 -> 用于匹配标题的关键词
WANT = {
    "番茄": ["番茄", "西红柿"],
    "玉米": ["玉米"],
    "菜玉米": ["玉米", "玉米笋"],
    "菜心": ["菜心"],
    "蒜薹": ["蒜薹", "蒜苔"],
    "阳荷": ["阳荷", "茗荷"],
    "黑面菇": ["菇", "菌"],
}


def is_image(data):
    return len(data) > 1500 and any(data.startswith(s) for s in SIGS)


def local_file(product):
    name = hashlib.md5(product.encode("utf-8")).hexdigest()[:12] + ".jpg"
    return os.path.join(OUT_DIR, name), "/static/product_img/" + name


def fetch(url, binary=False):
    r = requests.get(url, headers=H, timeout=20)
    if binary:
        return r.status_code, r.content
    r.encoding = r.apparent_encoding or "utf-8"
    return r.status_code, r.text


with open(MAP_FILE, encoding="utf-8") as f:
    local_map = json.load(f)

missing = [p for p in WANT if p not in local_map]
print("待补:", missing)

found = {}
for page in range(1, 41):
    try:
        code, html = fetch(LIST.format(page=page))
    except Exception as exc:
        print("列表页 %d 失败: %s" % (page, exc))
        break
    if code != 200 or not html:
        break
    tree = etree.HTML(html)
    cards = tree.xpath('//div[contains(@class,"supply-item")]')
    if not cards:
        break
    for c in cards:
        title = "".join(c.xpath('.//h2//text()'))
        imgs = c.xpath('.//img/@src')
        if not imgs:
            continue
        for product, kws in WANT.items():
            if product in found or product in local_map:
                continue
            if not any(k in title for k in kws):
                continue
            url = imgs[0]
            if url.startswith("//"):
                url = "https:" + url
            try:
                code2, data = fetch(url, binary=True)
                if code2 == 200 and is_image(data):
                    path, web = local_file(product)
                    with open(path, "wb") as f:
                        f.write(data)
                    local_map[product] = web
                    found[product] = title[:30]
                    print("  + %s <- %s" % (product, title[:28]))
            except Exception:
                pass
    if all((p in local_map) for p in WANT):
        break
    time.sleep(0.8)

with open(MAP_FILE, "w", encoding="utf-8") as f:
    json.dump(local_map, f, ensure_ascii=False, indent=1)

still = [p for p in WANT if p not in local_map]
print("\n本页补到:", list(found))
print("仍缺:", still)
print("映射表总数:", len(local_map))
