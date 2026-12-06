# -*- coding: utf-8 -*-
"""把 market_quote 行情数据导出为 CSV（中文表头，可直接用 Excel 打开）。

用法：
  python tools/export_quotes_csv.py                      # 全量导出到导出数据/
  python tools/export_quotes_csv.py --since 2026-12-01   # 只导某天之后
  python tools/export_quotes_csv.py --source cnhnb_cq    # 只导某个来源
  python tools/export_quotes_csv.py --out D:/xx.csv      # 指定输出路径
"""
import argparse
import csv
import io
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
django.setup()

from django.db import connection  # noqa: E402

from utils.liveData import (SOURCE_LABELS, classify,  # noqa: E402
                            _change_text as change_text)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DIR = os.path.join(ROOT, "导出数据")

HEADER = ["行情日期", "品种", "品类", "价格", "单位", "涨跌", "市场/产地",
          "来源", "详情链接", "首次采集", "最近采集"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="起始日期 YYYY-MM-DD")
    ap.add_argument("--until", help="结束日期 YYYY-MM-DD")
    ap.add_argument("--source", help="只导某个来源，如 cnhnb_cq / cqnync / pfsc")
    ap.add_argument("--out", help="输出 CSV 路径")
    args = ap.parse_args()

    sql = ("SELECT * FROM ("
           "  SELECT quote_date, product, price, unit, change_text, place, source, url,"
           "         first_seen, last_seen,"
           "         LAG(price) OVER (PARTITION BY product, place ORDER BY quote_date) AS prev_price,"
           "         LAG(quote_date) OVER (PARTITION BY product, place ORDER BY quote_date) AS prev_date"
           "  FROM market_quote WHERE 1=1")
    params = []
    if args.since:
        sql += " AND quote_date >= %s"
        params.append(args.since)
    if args.until:
        sql += " AND quote_date <= %s"
        params.append(args.until)
    if args.source:
        sql += " AND source = %s"
        params.append(args.source)
    sql += ") t ORDER BY quote_date DESC, source, product, place"

    with connection.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    if not rows:
        print("没有符合条件的数据")
        return

    out = args.out
    if not out:
        if not os.path.isdir(DEFAULT_DIR):
            os.makedirs(DEFAULT_DIR)
        tag = args.source or ("全部来源" if not args.since else "近期")
        out = os.path.join(DEFAULT_DIR, "行情数据_%s_%s.csv"
                           % (tag, datetime.now().strftime("%Y%m%d")))

    with io.open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for (qdate, product, price, unit, change, place, source,
             url, first_seen, last_seen, prev_price, prev_date) in rows:
            _, category = classify(product)
            cur_price = float(price) if price is not None else None
            shown_change = change_text(cur_price, prev_price, prev_date, change)
            w.writerow([
                qdate.strftime("%Y-%m-%d") if qdate else "",
                product or "",
                category or "",
                ("%.2f" % cur_price) if cur_price is not None else "",
                unit or "",
                shown_change,
                place or "",
                SOURCE_LABELS.get(source or "", source or ""),
                url or "",
                first_seen.strftime("%Y-%m-%d %H:%M:%S") if first_seen else "",
                last_seen.strftime("%Y-%m-%d %H:%M:%S") if last_seen else "",
            ])

    size = os.path.getsize(out) / 1024.0
    print("已导出 %d 条 -> %s (%.1f KB)" % (len(rows), out, size))
    print("日期范围: %s ~ %s" % (rows[-1][0], rows[0][0]))


if __name__ == "__main__":
    main()
