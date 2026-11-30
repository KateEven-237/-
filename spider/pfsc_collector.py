# -*- coding: utf-8 -*-
"""全国农产品批发市场价格信息系统（pfsc.agri.cn）——每日蔬菜均价采集器。

接口：POST /price_portal/pi-info-day/getPageList?currentPage=..&pageSize=500&dateType=1
数据：每日各品种全国批发均价（avgPrice，元/公斤）+ 价格指数（indexValue）
按 indexCode 前缀 AE 过滤蔬菜，写入 noveldata.market_quote。

用法：
  python pfsc_collector.py --days 30            # 抓最近 30 天
  python pfsc_collector.py --days 1 --loop --interval 21600
"""
import argparse
import io
import os
import sys
import time
from datetime import datetime, timedelta

import pymysql
import requests

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

API = "https://pfsc.agri.cn/price_portal/pi-info-day/getPageList"
HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "accept": "application/json, text/plain, */*",
    "content-type": "application/json;charset=UTF-8",
    "referer": "https://pfsc.agri.cn/",
    "origin": "https://pfsc.agri.cn",
}
DB = {
    "host": os.environ.get("REALTIME_DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("REALTIME_DB_PORT", 3306)),
    "user": os.environ.get("REALTIME_DB_USER", "root"),
    "password": os.environ.get("REALTIME_DB_PASSWORD", "217291"),
    "database": os.environ.get("REALTIME_DB_NAME", "noveldata"),
    "charset": "utf8mb4",
}


def db_conn():
    return pymysql.connect(**DB, autocommit=False)


def ensure(db):
    with db.cursor() as cur:
        cur.execute("""
        CREATE TABLE IF NOT EXISTS market_quote (
          id BIGINT NOT NULL AUTO_INCREMENT,
          source VARCHAR(32) NOT NULL DEFAULT 'cnhnb',
          product VARCHAR(64) NOT NULL,
          place VARCHAR(128) NOT NULL,
          price DECIMAL(10,2) DEFAULT NULL,
          unit VARCHAR(32) DEFAULT NULL,
          change_text VARCHAR(64) DEFAULT NULL,
          quote_date DATE NOT NULL,
          url VARCHAR(255) DEFAULT NULL,
          first_seen DATETIME NOT NULL,
          last_seen DATETIME NOT NULL,
          PRIMARY KEY (id),
          UNIQUE KEY uk_quote (source, product, place, quote_date),
          KEY idx_date (quote_date),
          KEY idx_product (product)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    db.commit()


def fetch_page(page, size=500):
    qs = "?currentPage=%d&pageSize=%d&dateType=1" % (page, size)
    r = requests.post(API + qs, headers=HEADERS, json={}, timeout=30)
    r.raise_for_status()
    return r.json().get("content") or {}


def collect(db, days):
    cutoff = (datetime.now() - timedelta(days=days)).date()
    page = 1
    total_saved = vegetables = 0
    now = datetime.now()
    while page <= 400:
        try:
            content = fetch_page(page)
        except Exception as exc:
            print("第 %d 页请求失败: %s" % (page, exc))
            break
        records = content.get("records") or []
        if not records:
            break
        stop = False
        with db.cursor() as cur:
            for rec in records:
                raw_date = (rec.get("publishDate") or "")[:10]
                try:
                    qdate = datetime.strptime(raw_date, "%Y-%m-%d").date()
                except Exception:
                    continue
                if qdate < cutoff:
                    stop = True
                    break
                code = str(rec.get("indexCode") or "")
                if not code.startswith("AE"):
                    continue
                name = (rec.get("indexName") or "").strip()
                price = rec.get("avgPrice")
                if not name or price in (None, ""):
                    continue
                try:
                    price = float(price) / 2.0   # 元/公斤 -> 元/斤
                except (TypeError, ValueError):
                    continue
                index_value = rec.get("indexValue")
                change = ("价格指数 %.2f" % float(index_value)) if index_value not in (None, "") else None
                cur.execute(
                    "SELECT id FROM market_quote WHERE source=%s AND product=%s AND place=%s AND quote_date=%s",
                    ("pfsc", name, "全国批发均价", qdate),
                )
                found = cur.fetchone()
                if found:
                    cur.execute(
                        "UPDATE market_quote SET price=%s, unit=%s, change_text=%s, last_seen=%s WHERE id=%s",
                        (round(price, 2), "元/斤", change, now, found[0]),
                    )
                else:
                    cur.execute(
                        "INSERT INTO market_quote(source,product,place,price,unit,change_text,quote_date,url,"
                        "first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        ("pfsc", name, "全国批发均价", round(price, 2), "元/斤", change, qdate,
                         "https://pfsc.agri.cn/", now, now),
                    )
                vegetables += 1
                total_saved += 1
        db.commit()
        print("第 %d 页：%d 条，累计蔬菜记录 %d（%s）" % (page, len(records), vegetables,
                                                    records[-1].get("publishDate", "")[:10]))
        if stop:
            break
        page += 1
        time.sleep(1.0)
    print("[%s] 采集完成：%d 条蔬菜每日均价" % (now.strftime("%H:%M:%S"), total_saved))
    return total_saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=21600)
    args = ap.parse_args()

    db = db_conn()
    ensure(db)
    if args.loop:
        while True:
            collect(db, args.days)
            time.sleep(args.interval)
    else:
        collect(db, args.days)
    db.close()


if __name__ == "__main__":
    main()
