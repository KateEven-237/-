# -*- coding: utf-8 -*-
"""把 static/vegImg 下的图片同步到品种图片映射表。

规则：
  1. 映射表里没有的品种 -> 新增，指向 /static/vegImg/xxx；
  2. 映射指向的本地文件不存在 -> 用 vegImg 的图补上；
  3. 显式指定 --override 的品种 -> 强制改用 vegImg 的新图；
  4. 其余保持不动（vegImg 多为高分辨率原图，全量替换会让页面变慢）。

用法：
  python tools/sync_veg_images.py                      # 只补缺失
  python tools/sync_veg_images.py --override 姜种,大黄姜  # 指定更新为新图
  python tools/sync_veg_images.py --dry-run            # 只看会改哪些
"""
import argparse
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(ROOT, "static")
LOCAL_JSON = os.path.join(ROOT, "utils", "product_images_local.json")
VEG_DIR = os.path.join(STATIC_DIR, "vegImg")
URL_PREFIX = "/static/vegImg/"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--override", default="", help="强制改用 vegImg 新图的品种，逗号分隔")
    args = ap.parse_args()

    forced = {n.strip() for n in args.override.split(",") if n.strip()}

    with io.open(LOCAL_JSON, encoding="utf-8") as f:
        data = json.load(f)

    if not os.path.isdir(VEG_DIR):
        print("找不到目录：%s" % VEG_DIR)
        return

    files = {os.path.splitext(n)[0]: n for n in os.listdir(VEG_DIR)}
    added, updated = [], []

    for name, filename in sorted(files.items()):
        cur = data.get(name)

        if cur is None:
            data[name] = URL_PREFIX + filename
            added.append(name)
            continue

        if name in forced:
            data[name] = URL_PREFIX + filename
            updated.append(name)
            continue

        # 旧图指向的文件不存在时，用 vegImg 补上
        if cur.startswith("/static/"):
            cur_path = os.path.join(STATIC_DIR, cur[len("/static/"):].replace("/", os.sep))
            if not os.path.exists(cur_path):
                data[name] = URL_PREFIX + filename
                updated.append(name)

    print("新增 %d 个：%s" % (len(added), "、".join(added) or "-"))
    print("更新 %d 个：%s" % (len(updated), "、".join(updated) or "-"))
    print("映射表共 %d 项" % len(data))

    if args.dry_run:
        print("\n（dry-run，未写入文件）")
        return

    with io.open(LOCAL_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
    print("\n已写入 %s" % LOCAL_JSON)


if __name__ == "__main__":
    main()
