# -*- coding: utf-8 -*-
"""重点农产品市场信息平台 —— 批发价格采集器。

数据来源（农业农村部，公开接口）：
  品种列表  POST /product/sys-variety/selectList?pid=AE
  品种价格  GET  /product/common-price-avg/getWideMarketVarietyData?varietyCode=...
  价格指数  POST /product/common-price-index/getIndexByLevel

写入 MySQl noveldata.realtime_quote（复用现有实时页面/数据列表），
一条记录 = 某品种在某批发市场某天的价格。
"""
import argparse
import hashlib
import io
import os
import sys
import time
from datetime import datetime

import pymysql
import requests

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

BASE = "https://ncpscxx.moa.gov.cn"
HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "accept": "application/json, text/plain, */*",
    "referer": BASE + "/",
    "origin": BASE,
}
DB = {
    "host": os.environ.get("REALTIME_DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("REALTIME_DB_PORT", 3306)),
    "user": os.environ.get("REALTIME_DB_USER", "root"),
    "password": os.environ.get("REALTIME_DB_PASSWORD", "217291"),
    "database": os.environ.get("REALTIME_DB_NAME", "noveldata"),
    "charset": "utf8mb4",
}

# 平台当前跟踪的蔬菜品种（可自动补充）
VEGETABLES = {
    "AE01001": ("大白菜", "叶菜"),
    "AE04005": ("黄瓜", "果菜"),
    "AE02009": ("大蒜", "调味"),
    "AE02003": ("马铃薯", "根茎"),
}


def conn():
    return pymysql.connect(**DB, autocommit=False)


def fetch_variety_price(code):
    url = BASE + "/product/common-price-avg/getWideMarketVarietyData?varietyCode=" + code
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    return r.json().get("data") or {}


def collect_once(db):
    now = datetime.now()
    total = 0
    prices = []
    started = time.time()
    for code, (name, category) in VEGETABLES.items():
        try:
            data = fetch_variety_price(code)
        except Exception as exc:
            print("  %s 获取失败: %s" % (name, exc))
            continue
        rows = data.get("list") or []
        print("  %s %s：%d 个市场报价" % (name, data.get("today", ""), len(rows)))
        with db.cursor() as cur:
            for row in rows:
                market = (row.get("marketName") or "").strip()
                price = row.get("todayPrice")
                if not market or price in (None, ""):
                    continue
                try:
                    price = float(price)
                except (TypeError, ValueError):
                    continue
                if price > 0:
                    prices.append(price)
                unit = row.get("meteringUnit") or "元/公斤"
                report = row.get("reportTime") or now.strftime("%Y-%m-%d")
                item_id = code + "-" + hashlib.md5(market.encode("utf-8")).hexdigest()[:12]
                change = row.get("priceHb")
                turnover = ("较昨日 %+g%%" % (change * 100)) if change not in (None, "") else None
                cur.execute(
                    "SELECT id FROM realtime_quote WHERE source=%s AND item_id=%s",
                    ("moa", item_id),
                )
                found = cur.fetchone()
                if found:
                    cur.execute(
                        "UPDATE realtime_quote SET title=%s, price=%s, unit=%s, turnover=%s, "
                        "shop=%s, region=%s, last_seen=%s WHERE id=%s",
                        (name, price, unit, turnover, market, row.get("provinceName"), report + " 08:00:00", found[0]),
                    )
                else:
                    cur.execute(
                        "INSERT INTO realtime_quote(source,item_id,title,price,unit,turnover,shop,region,"
                        "url,img,page_no,first_seen,last_seen,price_changes) "
                        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL,0,%s,%s,0)",
                        ("moa", item_id, name, price, unit, turnover, market, row.get("provinceName"),
                         BASE, report + " 08:00:00", report + " 08:00:00"),
                    )
                total += 1
        db.commit()
        time.sleep(1)
    cost_ms = int((time.time() - started) * 1000)
    with db.cursor() as cur:
        cur.execute(
            "INSERT INTO realtime_stat(collected_at,pages,parsed,inserted,updated,price_changed,"
            "avg_price,min_price,max_price,cost_ms) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (now, len(VEGETABLES), total, total, 0, 0,
             round(sum(prices) / len(prices), 2) if prices else None,
             min(prices) if prices else None, max(prices) if prices else None, cost_ms),
        )
    db.commit()
    print("[%s] 本轮写入 %d 条官方市场报价" % (now.strftime("%H:%M:%S"), total))
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=int, default=1800, help="循环间隔秒数，默认 30 分钟")
    args = ap.parse_args()

    db = conn()
    if args.once:
        collect_once(db)
        db.close()
        return
    print("官方行情采集启动：每 %d 秒一轮" % args.interval)
    try:
        while True:
            try:
                collect_once(db)
            except Exception as exc:
                print("采集异常: %s" % exc)
                try:
                    db.ping(reconnect=True)
                except Exception:
                    db = conn()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        db.close()


if __name__ == "__main__":
    main()
