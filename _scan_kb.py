# -*- coding: utf-8 -*-
"""读取知识库所有 CSV/JSON 的结构与样例行。"""
import json
import os

import pandas as pd

ROOT = r"D:\AE\数据"


def show(path, n=3, encoding="utf-8-sig"):
    rel = os.path.relpath(path, ROOT)
    try:
        df = pd.read_csv(path, nrows=5000, encoding=encoding, on_bad_lines="skip")
    except Exception:
        try:
            df = pd.read_csv(path, nrows=5000, encoding="gbk", on_bad_lines="skip")
        except Exception as exc:
            print("!! %s 读取失败: %s" % (rel, exc))
            return
    print("=" * 78)
    print("%s  |  %d 行 x %d 列" % (rel, len(df), len(df.columns)))
    print("列:", list(df.columns))
    for i, row in df.head(n).iterrows():
        vals = []
        for c in df.columns:
            v = str(row[c])
            if len(v) > 40:
                v = v[:40] + "…"
            vals.append("%s=%s" % (c, v))
        print("  ", " | ".join(vals))


files = []
for dp, dn, fn in os.walk(ROOT):
    for f in fn:
        if f.lower().endswith(".csv"):
            files.append(os.path.join(dp, f))
files.sort()
for f in files:
    show(f)

jp = os.path.join(ROOT, "病虫害", "病虫害知识库.json")
if os.path.exists(jp):
    with open(jp, encoding="utf-8") as fh:
        data = json.load(fh)
    print("=" * 78)
    print("病虫害知识库.json 类型:", type(data).__name__,
          "| 条目数:", len(data) if hasattr(data, "__len__") else "?")
    if isinstance(data, list) and data:
        print("首条字段:", list(data[0].keys()))
        print("首条:", json.dumps(data[0], ensure_ascii=False)[:600])
    elif isinstance(data, dict):
        print("顶层键:", list(data.keys())[:10])
