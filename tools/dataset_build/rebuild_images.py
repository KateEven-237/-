# -*- coding: utf-8 -*-
"""重建商品图：
   1) 识别占位图（同一内容被多个品种共用 = 图床的"暂无图片"）
   2) 从惠农网供应列表按品种关键词抓真实商品图，跳过占位图
   3) 全部重命名为「品种名.jpg」，生成映射表
   4) 用户手工放进来的图（阳荷.png / 鱼腥草根.jpg）直接采用
"""
import hashlib
import json
import os
import sys
import time

import requests
from lxml import etree

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402

DIR = os.path.join("static", "product_img")
MAP_FILE = "utils/product_images_local.json"
H = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
     "referer": "https://www.cnhnb.com/",
     "accept-language": "zh-CN,zh;q=0.9"}
LIST = "https://www.cnhnb.com/p/sczw-0-0-0-0-{page}/"
SIGS = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"RIFF", b"BM")

# 品种 -> 抓图用的关键词
KEYWORDS = {
    "小白菜": ["小白菜", "白菜"], "大白菜": ["大白菜", "白菜"], "瓢儿白": ["瓢儿白", "白菜"],
    "红小米辣": ["小米辣", "辣椒"], "青椒": ["青椒", "辣椒"], "辣椒": ["辣椒"],
    "仔姜": ["仔姜", "姜"], "大黄姜": ["姜"], "生姜": ["生姜", "姜"], "姜种": ["姜"], "老姜": ["老姜", "姜"],
    "西兰花": ["西兰花"], "青花菜": ["青花菜", "西兰花"],
    "南瓜": ["南瓜"], "老南瓜": ["南瓜"],
    "红头火葱": ["葱"], "迷迭香": ["迷迭香"], "洋葱": ["洋葱"], "红苕": ["红薯", "红苕"],
    "土豆": ["土豆", "马铃薯"], "洗葱": ["洗葱", "小葱", "葱"],
    "菜玉米": ["玉米"], "玉米": ["玉米"],
    "番茄": ["番茄", "西红柿"], "阳荷": ["阳荷", "茗荷"], "黑面菇": ["菇"], "黑木耳": ["木耳"],
    "鱼腥草根": ["鱼腥草", "折耳根"], "菜心": ["菜心"], "蒜薹": ["蒜薹", "蒜苔"],
}


def md5(b):
    return hashlib.md5(b).hexdigest()


def is_image(data):
    return len(data) > 1500 and any(data.startswith(s) for s in SIGS)


with open(MAP_FILE, encoding="utf-8") as f:
    mapping = json.load(f)

with connection.cursor() as cur:
    cur.execute("""
        SELECT DISTINCT product FROM market_quote
        WHERE (source='cnhnb_cq' OR place LIKE '重庆%%')
          AND price > 0 AND price < 100 AND CHAR_LENGTH(product) >= 2
    """)
    products = [r[0] for r in cur.fetchall()]

# ---- 1) 找占位图（内容重复） ----
hash_to_files = {}
for fn in os.listdir(DIR):
    p = os.path.join(DIR, fn)
    if os.path.isfile(p):
        hash_to_files.setdefault(md5(open(p, "rb").read()), []).append(fn)
placeholder_hashes = {h for h, fs in hash_to_files.items() if len(fs) > 1}
file_to_product = {os.path.basename(v): k for k, v in mapping.items()}

bad = set()
for h, fs in hash_to_files.items():
    if h in placeholder_hashes:
        for fn in fs:
            prod = file_to_product.get(fn)
            if prod:
                bad.add(prod)
print("占位图品种:", sorted(bad))

# ---- 2) 抓真实图 ----
candidates = {}   # product -> [(url, title)]
for page in range(1, 61):
    need = [p for p in products if p not in mapping or p in bad]
    need = [p for p in need if len(candidates.get(p, [])) < 3]
    if not need:
        break
    try:
        r = requests.get(LIST.format(page=page), headers=H, timeout=20)
        r.encoding = r.apparent_encoding or "utf-8"
        tree = etree.HTML(r.text)
        cards = tree.xpath('//div[contains(@class,"supply-item")]')
    except Exception:
        break
    if not cards:
        break
    for c in cards:
        title = "".join(c.xpath('.//h2//text()'))
        imgs = c.xpath('.//img/@src')
        if not imgs:
            continue
        url = imgs[0]
        if url.startswith("//"):
            url = "https:" + url
        for p in need:
            kws = KEYWORDS.get(p, [p])
            if any(k in title for k in kws):
                candidates.setdefault(p, []).append((url, title[:40]))
    time.sleep(0.5)

print("候选图品种:", len(candidates))

# ---- 3) 下载 + 重命名 ----
result = {}
used_hashes = set()
for p in sorted(products):
    # 用户手工图优先
    for ext in (".jpg", ".jpeg", ".png"):
        manual = os.path.join(DIR, p + ext)
        if os.path.exists(manual):
            result[p] = "/static/product_img/" + p + ext
            used_hashes.add(md5(open(manual, "rb").read()))
            break
    if p in result:
        continue

    ok = False
    for url, title in candidates.get(p, []):
        try:
            r = requests.get(url, headers=H, timeout=15)
            data = r.content
            if r.status_code != 200 or not is_image(data):
                continue
            h = md5(data)
            if h in placeholder_hashes or h in used_hashes:
                continue
            path = os.path.join(DIR, p + ".jpg")
            with open(path, "wb") as f:
                f.write(data)
            result[p] = "/static/product_img/" + p + ".jpg"
            used_hashes.add(h)
            ok = True
            break
        except Exception:
            continue
        finally:
            time.sleep(0.2)
    if not ok:
        # 保留原有（可能是占位图），最后统一报告
        old = mapping.get(p)
        if old:
            result[p] = old

with open(MAP_FILE, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=1)

still_bad = [p for p in products if p in bad and p in result
             and result[p] == mapping.get(p)]
print("\n生成映射:", len(result))
print("仍为占位图:", still_bad)
print("无图:", [p for p in products if p not in result])
