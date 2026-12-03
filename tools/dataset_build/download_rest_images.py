# -*- coding: utf-8 -*-
"""把首页/推荐里出现的其余品种（CSV 独有）也下载成本地图，避免外链破图。"""
import hashlib
import json
import os

import requests

DIR = os.path.join("static", "product_img")
MAP_FILE = "utils/product_images_local.json"
SIGS = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"RIFF", b"BM")
H = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
     "referer": "https://www.cnhnb.com/"}

with open(MAP_FILE, encoding="utf-8") as f:
    mapping = json.load(f)
with open("utils/product_images.json", encoding="utf-8") as f:
    remote = json.load(f)

# 现有文件的哈希（用于识别占位图）
existing_hash = {}
for fn in os.listdir(DIR):
    p = os.path.join(DIR, fn)
    if os.path.isfile(p):
        existing_hash.setdefault(hashlib.md5(open(p, "rb").read()).hexdigest(), []).append(fn)
placeholder = {h for h, fs in existing_hash.items() if len(fs) > 1}

added = skipped = 0
for name, url in remote.items():
    if name in mapping:
        continue
    try:
        r = requests.get(url, headers=H, timeout=12)
        data = r.content
        if r.status_code != 200 or len(data) < 1500 or not any(data.startswith(s) for s in SIGS):
            skipped += 1
            continue
        h = hashlib.md5(data).hexdigest()
        if h in placeholder:          # 图床占位图，跳过
            skipped += 1
            continue
        path = os.path.join(DIR, name + ".jpg")
        with open(path, "wb") as f:
            f.write(data)
        mapping[name] = "/static/product_img/" + name + ".jpg"
        placeholder.add(h)
        added += 1
    except Exception:
        skipped += 1

with open(MAP_FILE, "w", encoding="utf-8") as f:
    json.dump(mapping, f, ensure_ascii=False, indent=1)

print("新增本地图:", added, "| 跳过(占位/失败):", skipped, "| 映射总数:", len(mapping))
