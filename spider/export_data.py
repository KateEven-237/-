# -*- coding: utf-8 -*-
"""导出行情数据：CSV + Excel（含重庆专区/全国/汇总）。

用法：python spider/export_data.py
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")

import django  # noqa: E402
django.setup()

import pandas as pd  # noqa: E402
import pymysql  # noqa: E402
from utils import liveData  # noqa: E402

OUT_DIR = os.path.join(ROOT, "导出数据")
os.makedirs(OUT_DIR, exist_ok=True)

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

conn = pymysql.connect(**DB, cursorclass=pymysql.cursors.DictCursor)
with conn.cursor() as cur:
    cur.execute("SELECT source, product, place, price, unit, change_text, quote_date, url "
                "FROM market_quote ORDER BY quote_date DESC, source, product")
    rows = cur.fetchall() or []
conn.close()

SRC_NAME = {"cqnync": "重庆双福日报", "cnhnb_cq": "惠农网重庆", "cnhnb": "惠农网全国",
            "pfsc": "农业农村部全国均价"}
records = []
for r in rows:
    _, cat = liveData.classify(r["product"])
    records.append({
        "日期": r["quote_date"].strftime("%Y-%m-%d"),
        "品种": r["product"],
        "品类": cat,
        "产地/市场": r["place"],
        "价格": float(r["price"]) if r["price"] is not None else None,
        "单位": r["unit"] or "元/斤",
        "涨跌/指数": r["change_text"] or "",
        "数据来源": SRC_NAME.get(r["source"], r["source"]),
        "详情链接": r["url"] or "",
    })

df = pd.DataFrame(records)
cq = df[df["数据来源"].isin(["重庆双福日报", "惠农网重庆"]) | df["产地/市场"].str.contains("重庆", na=False)]
national = df[df["数据来源"] == "农业农村部全国均价"]
cnhnb_all = df[df["数据来源"] == "惠农网全国"]

stamp = "2022-2026"
csv_path = os.path.join(OUT_DIR, "重庆蔬菜行情_%s.csv" % stamp)
cq.to_csv(csv_path, index=False, encoding="utf-8-sig")

xlsx_path = os.path.join(OUT_DIR, "重庆蔬菜行情_%s.xlsx" % stamp)
summary = pd.DataFrame([
    {"数据范围": "重庆专区（双福日报+惠农网重庆+重庆产地）", "条数": len(cq),
     "品种数": cq["品种"].nunique() if len(cq) else 0,
     "最早": cq["日期"].min() if len(cq) else "", "最晚": cq["日期"].max() if len(cq) else ""},
    {"数据范围": "农业农村部全国均价", "条数": len(national),
     "品种数": national["品种"].nunique() if len(national) else 0,
     "最早": national["日期"].min() if len(national) else "", "最晚": national["日期"].max() if len(national) else ""},
    {"数据范围": "惠农网全国行情", "条数": len(cnhnb_all),
     "品种数": cnhnb_all["品种"].nunique() if len(cnhnb_all) else 0,
     "最早": cnhnb_all["日期"].min() if len(cnhnb_all) else "", "最晚": cnhnb_all["日期"].max() if len(cnhnb_all) else ""},
])
with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
    summary.to_excel(writer, sheet_name="汇总", index=False)
    cq.to_excel(writer, sheet_name="重庆专区", index=False)
    national.to_excel(writer, sheet_name="全国官方均价", index=False)
    cnhnb_all.to_excel(writer, sheet_name="惠农网全国", index=False)

print("CSV:", csv_path, len(cq), "条")
print("XLSX:", xlsx_path)
print("总记录:", len(df), "| 重庆:", len(cq), "| 全国官方:", len(national), "| 惠农网全国:", len(cnhnb_all))
