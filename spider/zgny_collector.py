# -*- coding: utf-8 -*-
"""中国农业网（zgny.com）重庆蔬菜供应采集器。

列表：https://www.zgny.com/sell/search-htm-catid-0-areaid-4-page-{page}.html
      areaid=4 为重庆；每页 40 条，共 83 页
思路：先用官方蔬菜分类树过滤标题，再进详情页取 单价/所在地/最后更新，
      写入 noveldata.market_quote（source='zgny_cq'）。
"""
import argparse
import io
import json
import os
import re
import sys
import time
from datetime import datetime

import pymysql
import requests
from lxml import etree

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

BASE = "https://www.zgny.com"
H = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
DB = {
    "host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
    "database": "noveldata", "charset": "utf8mb4",
}

# 官方蔬菜品种（422 个）
VEG = set()
try:
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "utils", "veg_categories.json")
    with open(p, encoding="utf-8") as f:
        for cat, items in json.load(f).items():
            if cat != "地区":
                VEG.update(n.strip() for n in items)
except Exception:
    pass


def db_conn():
    return pymysql.connect(**DB, autocommit=False)


def find_veg(title):
    for name in sorted(VEG, key=len, reverse=True):
        if name in title:
            return name
    return None


def list_page(page):
    if page == 1:
        url = BASE + "/sell/search-htm-catid-0-areaid-4.html"
    else:
        url = BASE + "/sell/search-htm-catid-0-areaid-4-page-%d.html" % page
    r = requests.get(url, headers=H, timeout=20)
    r.encoding = "utf-8"
    if r.status_code != 200:
        return []
    e = etree.HTML(r.text)
    out = []
    seen = set()
    for a in e.xpath('//a[contains(@href,"/sell/show-")]'):
        href = a.get("href")
        if not href or href in seen:
            continue
        title = (a.get("title") or "".join(a.itertext())).strip()
        if not title:
            continue
        seen.add(href)
        parent = a.getparent()
        text = ""
        for _ in range(3):
            if parent is None:
                break
            text = " ".join(t.strip() for t in parent.itertext() if t.strip())
            if "重庆" in text or "元/" in text:
                break
            parent = parent.getparent()
        out.append({"title": title, "url": href, "text": text})
    return out


def detail(url):
    try:
        r = requests.get(url, headers=H, timeout=20)
        r.encoding = "utf-8"
        e = etree.HTML(r.text)
        text = "\n".join(t.strip() for t in e.xpath("//body//text()") if t.strip())
        price_m = re.search(r"单价：\s*([\d.]+)\s*元\s*/\s*(\S+)", text)
        area_m = re.search(r"所在地：\s*([^\n]+)", text)
        date_m = re.search(r"最后更新：\s*(20\d{2}-\d{2}-\d{2})", text)
        return {
            "price": float(price_m.group(1)) if price_m else None,
            "unit": ("元/" + price_m.group(2)) if price_m else None,
            "area": area_m.group(1).strip() if area_m else None,
            "date": date_m.group(1) if date_m else None,
        }
    except Exception:
        return {}


def save(db, rows):
    now = datetime.now()
    ins = upd = 0
    with db.cursor() as cur:
        for row in rows:
            qdate = row.get("date") or now.strftime("%Y-%m-%d")
            try:
                qdate = datetime.strptime(qdate[:10], "%Y-%m-%d").date()
            except Exception:
                qdate = now.date()
            cur.execute(
                "SELECT id FROM market_quote WHERE source=%s AND product=%s AND place=%s AND quote_date=%s",
                ("zgny_cq", row["product"], row["place"], qdate),
            )
            found = cur.fetchone()
            if found:
                cur.execute("UPDATE market_quote SET price=%s, unit=%s, url=%s, last_seen=%s WHERE id=%s",
                            (row["price"], row["unit"], row["url"], now, found[0]))
                upd += 1
            else:
                cur.execute(
                    "INSERT INTO market_quote(source,product,place,price,unit,change_text,quote_date,url,"
                    "first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    ("zgny_cq", row["product"], row["place"], row["price"], row["unit"], None,
                     qdate, row["url"], now, now),
                )
                ins += 1
    db.commit()
    return ins, upd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--pages", type=int, default=83)
    ap.add_argument("--delay", type=float, default=1.0)
    args = ap.parse_args()

    db = db_conn()
    total_veg = 0
    for page in range(args.start, args.start + args.pages):
        items = list_page(page)
        if not items:
            print("第 %d 页无数据，停止" % page)
            break
        matched = []
        for it in items:
            name = find_veg(it["title"])
            if not name:
                continue
            matched.append((name, it))
        rows = []
        for name, it in matched:
            d = detail(it["url"])
            place = d.get("area") or "重庆"
            if "重庆" not in place:
                continue
            if not d.get("price"):
                continue
            rows.append({
                "product": name, "place": place, "price": d["price"],
                "unit": d.get("unit") or "元/斤", "date": d.get("date"), "url": it["url"],
            })
        ins, upd = save(db, rows)
        total_veg += len(rows)
        print("第 %d 页：%d 条，蔬菜匹配 %d，入库 %d（新增 %d/更新 %d）"
              % (page, len(items), len(matched), len(rows), ins, upd))
        time.sleep(args.delay + 0.5)
    print("[%s] 完成：重庆蔬菜供应 %d 条" % (datetime.now().strftime("%H:%M:%S"), total_veg))
    db.close()


if __name__ == "__main__":
    main()
