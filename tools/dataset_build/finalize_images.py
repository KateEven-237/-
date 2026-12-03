# -*- coding: utf-8 -*-
"""收尾：补齐生姜/老姜、把所有图片重命名为「品种名.jpg」、清理无用文件。"""
import hashlib
import json
import os
import shutil

DIR = os.path.join("static", "product_img")
MAP_FILE = "utils/product_images_local.json"

with open(MAP_FILE, encoding="utf-8") as f:
    mapping = json.load(f)


def md5_of(path):
    return hashlib.md5(open(path, "rb").read()).hexdigest()


# ---- 1) 生姜/老姜：用同一科已抓到的真图（姜） ----
ginger_src = None
for cand in ("大黄姜", "姜种", "仔姜"):
    p = mapping.get(cand)
    if p and os.path.exists("." + p) and "product_img" in p:
        fn = os.path.basename(p)
        if not fn.startswith(cand):     # 说明是真实抓取图而非占位
            ginger_src = p
            break
if ginger_src is None:
    for cand in ("大黄姜", "姜种", "仔姜"):
        p = mapping.get(cand)
        if p and os.path.exists("." + p):
            ginger_src = p
            break

if ginger_src:
    src_path = "." + ginger_src
    for prod in ("生姜", "老姜"):
        dst = os.path.join(DIR, prod + ".jpg")
        try:
            shutil.copyfile(src_path, dst)
            mapping[prod] = "/static/product_img/" + prod + ".jpg"
        except Exception as exc:
            print("补图失败", prod, exc)
    print("生姜/老姜 用姜类真图补齐:", ginger_src)

# ---- 2) 全部重命名为 品种名.jpg ----
renamed = 0
for prod, path in list(mapping.items()):
    fn = os.path.basename(path)
    stem, ext = os.path.splitext(fn)
    if stem == prod:
        continue                       # 已经是品种名
    src = os.path.join(DIR, fn)
    if not os.path.exists(src):
        continue
    target_name = prod + ext
    dst = os.path.join(DIR, target_name)
    if os.path.abspath(src) == os.path.abspath(dst):
        mapping[prod] = "/static/product_img/" + target_name
        continue
    if not os.path.exists(dst):
        os.rename(src, dst)
    mapping[prod] = "/static/product_img/" + target_name
    renamed += 1

# ---- 3) 删除没有被引用的文件 ----
referenced = {os.path.basename(p) for p in mapping.values()}
removed = 0
for fn in os.listdir(DIR):
    if fn not in referenced:
        try:
            os.remove(os.path.join(DIR, fn))
            removed += 1
        except Exception:
            pass

with open(MAP_FILE, "w", encoding="utf-8") as f:
    json.dump(mapping, f, ensure_ascii=False, indent=1)

# ---- 4) 检查是否还有内容重复（占位图） ----
hashes = {}
for p in mapping.values():
    path = "." + p
    if os.path.exists(path):
        hashes.setdefault(md5_of(path), []).append(os.path.basename(p))
dups = {h: fs for h, fs in hashes.items() if len(fs) > 1}

print("重命名:", renamed, "| 清理:", removed, "| 映射:", len(mapping))
print("仍有重复内容(可能占位):", list(dups.values())[:5] if dups else "无")
print("文件数:", len(os.listdir(DIR)))
