# -*- coding: utf-8 -*-
"""惠农网「蔬菜产地行情」采集器（真实、全量、可断点续爬）。

数据来源：https://www.cnhnb.com/hangqing/sczw/  （蔬菜行情频道，375 页 × 15 条）
字段：日期 / 品种 / 产地 / 价格 / 涨跌 / 详情链接
需要 Cookie（网页登录后复制），通过环境变量或本文件常量配置。

用法：
  python cnhnb_hq_collector.py --pages 60 --start 1 --delay 5
  python cnhnb_hq_collector.py --loop --pages 60 --interval 3600
"""
import argparse
import io
import os
import random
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

BASE = "https://www.cnhnb.com/hangqing/sczw/"
CATEGORY_ID = "2003192"   # 蔬菜；0 = 全品类（重庆全品类采集用）
SOURCE = "cnhnb"          # 数据来源标记：cnhnb=全国，cnhnb_cq=重庆
PAGE_URL = "https://www.cnhnb.com/hangqing/cdlist-" + CATEGORY_ID + "-0-%s-0-0-%d/"

# 官方蔬菜品种集合（用于"重庆全品类"采集时过滤出蔬菜）
_VEG_NAMES = set()
try:
    _tree_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "utils", "veg_categories.json")
    if os.path.exists(_tree_path):
        with open(_tree_path, encoding="utf-8") as _f:
            import json as _json
            for _cat, _items in _json.load(_f).items():
                if _cat != "地区":
                    _VEG_NAMES.update(n.strip() for n in _items)
except Exception:
    _VEG_NAMES = set()
VEG_ONLY = False
DEFAULT_COOKIE = os.environ.get("CNHNB_COOKIE", "")
UA = os.environ.get(
    "CNHNB_UA",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0",
)
DB = {
    "host": os.environ.get("REALTIME_DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("REALTIME_DB_PORT", 3306)),
    "user": os.environ.get("REALTIME_DB_USER", "root"),
    "password": os.environ.get("REALTIME_DB_PASSWORD", "217291"),
    "database": os.environ.get("REALTIME_DB_NAME", "noveldata"),
    "charset": "utf8mb4",
}

DDL = """
CREATE TABLE IF NOT EXISTS market_quote (
  id BIGINT NOT NULL AUTO_INCREMENT,
  source VARCHAR(32) NOT NULL DEFAULT 'cnhnb',
  product VARCHAR(64) NOT NULL,
  place VARCHAR(128) NOT NULL,
  price DECIMAL(10,2) DEFAULT NULL,
  unit VARCHAR(32) DEFAULT NULL,
  change_text VARCHAR(32) DEFAULT NULL,
  quote_date DATE NOT NULL,
  url VARCHAR(255) DEFAULT NULL,
  first_seen DATETIME NOT NULL,
  last_seen DATETIME NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_quote (source, product, place, quote_date),
  KEY idx_date (quote_date),
  KEY idx_product (product),
  KEY idx_place (place)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def db_conn():
    return pymysql.connect(**DB, autocommit=False)


def ensure(db):
    with db.cursor() as cur:
        cur.execute(DDL)
    db.commit()


def headers():
    cookie = DEFAULT_COOKIE or os.environ.get("CNHNB_COOKIE", "")
    if not cookie:
        cookie_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cnhnb_cookie.txt")
        if os.path.exists(cookie_file):
            with open(cookie_file, encoding="utf-8") as f:
                cookie = f.read().strip()
    return {
        "user-agent": UA,
        "cookie": cookie,
        "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "accept-language": "zh-CN,zh;q=0.9",
        "referer": BASE,
    }


def fetch(page, region="0", retries=3):
    url = PAGE_URL % (region, page)
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=headers(), timeout=25)
            r.encoding = "utf-8"
            if r.status_code == 200 and "请验证" not in r.text:
                return r.text
            print("  第 %d 页返回 %d（可能触发限流），退避重试…" % (page, r.status_code))
        except Exception as exc:
            print("  第 %d 页请求异常: %s" % (page, exc))
        time.sleep(90 + attempt * 60)
    return None


def parse_page(html, page):
    e = etree.HTML(html)
    rows = []
    for it in e.xpath('//li[contains(@class,"market-list-item")]'):
        def txt(xp):
            v = it.xpath(xp)
            if not v:
                return ""
            if isinstance(v[0], str):
                return v[0].strip()
            return "".join(v[0].itertext()).strip()

        date_text = txt('.//span[contains(@class,"time")]')
        product = txt('.//span[contains(@class,"product")]')
        place = txt('.//span[contains(@class,"place")]')
        price_text = txt('.//span[contains(@class,"price")]')
        change = txt('.//span[contains(@class,"lifting")]')
        href = (it.xpath(".//a/@href") or [""])[0]
        if not product or not place:
            continue
        m = re.search(r"(\d+(?:\.\d+)?)", price_text)
        price = float(m.group(1)) if m else None
        u = re.search(r"元\s*/\s*(\S+)", price_text)
        unit = "元/" + u.group(1) if u else None
        rows.append({
            "product": product, "place": place, "price": price, "unit": unit,
            "change": change or "-", "date": date_text,
            "url": "https://www.cnhnb.com" + href if href else None,
        })
    return rows


def save(db, rows):
    now = datetime.now()
    inserted = updated = 0
    with db.cursor() as cur:
        for row in rows:
            if VEG_ONLY and row["product"] not in _VEG_NAMES:
                continue
            try:
                qdate = datetime.strptime(row["date"], "%Y-%m-%d").date()
            except Exception:
                qdate = now.date()
            cur.execute(
                "SELECT id FROM market_quote WHERE source=%s AND product=%s AND place=%s AND quote_date=%s",
                (SOURCE, row["product"], row["place"], qdate),
            )
            found = cur.fetchone()
            if found:
                cur.execute(
                    "UPDATE market_quote SET price=%s, unit=%s, change_text=%s, url=%s, last_seen=%s WHERE id=%s",
                    (row["price"], row["unit"], row["change"], row["url"], now, found[0]),
                )
                updated += 1
            else:
                cur.execute(
                    "INSERT INTO market_quote(source,product,place,price,unit,change_text,quote_date,url,"
                    "first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (SOURCE, row["product"], row["place"], row["price"], row["unit"],
                     row["change"], qdate, row["url"], now, now),
                )
                inserted += 1
    db.commit()
    return inserted, updated


def run(db, start, pages, delay, region="0"):
    total = 0
    for page in range(start, start + pages):
        html = fetch(page, region)
        if html is None:
            print("第 %d 页连续失败，停止本轮（可稍后续爬）" % page)
            break
        rows = parse_page(html, page)
        if not rows:
            print("第 %d 页没有数据，可能已到末页" % page)
            break
        ins, upd = save(db, rows)
        total += len(rows)
        print("第 %d 页：解析 %d 条（新增 %d / 更新 %d）" % (page, len(rows), ins, upd))
        time.sleep(delay + random.uniform(0, 2))
    print("[%s] 本轮完成，共 %d 条" % (datetime.now().strftime("%H:%M:%S"), total))
    return total


def main():
    global SOURCE, CATEGORY_ID, PAGE_URL, VEG_ONLY
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="0", help="地区编码，0=全国，45084=重庆")
    ap.add_argument("--source", default="cnhnb", help="来源标记：cnhnb=全国，cnhnb_cq=重庆")
    ap.add_argument("--category", default="2003192", help="品类编码，0=全品类")
    ap.add_argument("--veg-only", action="store_true", help="只保留官方分类树里的蔬菜")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--pages", type=int, default=60)
    ap.add_argument("--delay", type=float, default=5)
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=3600)
    args = ap.parse_args()
    SOURCE = args.source
    CATEGORY_ID = args.category
    PAGE_URL = "https://www.cnhnb.com/hangqing/cdlist-" + CATEGORY_ID + "-0-%s-0-0-%d/"
    VEG_ONLY = args.veg_only

    db = db_conn()
    ensure(db)
    if args.loop:
        while True:
            run(db, args.start, args.pages, args.delay, args.region)
            time.sleep(args.interval)
    else:
        run(db, args.start, args.pages, args.delay, args.region)
    db.close()


if __name__ == "__main__":
    main()
