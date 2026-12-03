# -*- coding: utf-8 -*-
"""补采双福日报 2017–2021 的历史数据（价格 + 批发量吨位）。

- 价格 -> market_quote（source='cqnync'，单位元/斤，可回溯 url）
- 吨位 -> market_volume_ton（真实成交量，单位吨）
- 只补 2021-12-29 之前，之后的数据已有

用法：
  python spider/backfill_cqnync_old.py --start-page 347 --end-page 0
"""
import argparse
import os
import sys
import time
from datetime import datetime

import pymysql
import requests
from lxml import etree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cqnync_archive import DETAIL, H, list_page  # noqa: E402
from cqnync_old_parser import parse_price, parse_volume  # noqa: E402

CUTOFF = "2021-12-29"          # 该日期及以后已采过
DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

DDL = """
CREATE TABLE IF NOT EXISTS market_volume_ton (
  id BIGINT NOT NULL AUTO_INCREMENT,
  source VARCHAR(32) NOT NULL DEFAULT 'cqnync',
  product VARCHAR(64) NOT NULL,
  quote_date DATE NOT NULL,
  volume_ton DECIMAL(12,2) DEFAULT NULL,
  url VARCHAR(255) DEFAULT NULL,
  updated_at DATETIME NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_vol_ton (source, product, quote_date),
  KEY idx_vt_date (quote_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def body_text(topic_id):
    r = requests.get(DETAIL % topic_id, headers=H, timeout=25)
    r.encoding = r.apparent_encoding or "utf-8"
    e = etree.HTML(r.text)
    return "\n".join(t.strip() for t in e.xpath("//body//text()") if t.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start-page", type=int, default=347)
    ap.add_argument("--end-page", type=int, default=0)
    ap.add_argument("--delay", type=float, default=0.25)
    args = ap.parse_args()

    db = pymysql.connect(**DB, autocommit=False)
    with db.cursor() as cur:
        cur.execute(DDL)
    db.commit()

    now = datetime.now()
    pages_done = reports = price_rows = volume_rows = 0

    for pi in range(args.start_page, args.end_page - 1, -1):
        try:
            items = list_page(pi)
        except Exception as exc:
            print("列表页 %d 失败: %s" % (pi, exc))
            continue
        reports_here = [x for x in items
                        if "双福" in x["title"] and "蔬菜" in x["title"] and x["date"]]
        if not reports_here:
            continue

        # 整页都已经是我们采过的区间，且已是最新方向 -> 结束
        newest = max(x["date"] for x in reports_here)
        if pi < args.start_page and newest >= CUTOFF and all(x["date"] >= CUTOFF for x in reports_here):
            print("pageIndex %d 全部 >= %s，补采完成" % (pi, CUTOFF))
            break

        for it in reports_here:
            if not it["date"] or it["date"] >= CUTOFF:
                continue
            reports += 1
            try:
                text = body_text(it["topic_id"])
            except Exception:
                continue
            prices = parse_price(text)
            vols = parse_volume(text)
            url = DETAIL % it["topic_id"]
            with db.cursor() as cur:
                for name, price in prices:
                    cur.execute(
                        "INSERT INTO market_quote(source,product,place,price,unit,change_text,"
                        "quote_date,url,first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                        "ON DUPLICATE KEY UPDATE price=VALUES(price), url=VALUES(url), last_seen=VALUES(last_seen)",
                        ("cqnync", name, "重庆双福国际农贸城", price, "元/斤", None,
                         it["date"], url, now, now))
                    price_rows += cur.rowcount
                for name, ton in vols:
                    cur.execute(
                        "INSERT INTO market_volume_ton(source,product,quote_date,volume_ton,url,updated_at) "
                        "VALUES(%s,%s,%s,%s,%s,%s) "
                        "ON DUPLICATE KEY UPDATE volume_ton=VALUES(volume_ton), url=VALUES(url)",
                        ("cqnync", name, it["date"], ton, url, now))
                    volume_rows += cur.rowcount
            db.commit()
            time.sleep(args.delay)

        pages_done += 1
        if pages_done % 10 == 0:
            print("[%s] 已处理 %d 页 / %d 篇，价格 %d 行，吨位 %d 行"
                  % (datetime.now().strftime("%H:%M:%S"), pages_done, reports, price_rows, volume_rows))

    db.close()
    print("[%s] 补采结束：%d 页、%d 篇，写入价格 %d 行、吨位 %d 行"
          % (datetime.now().strftime("%H:%M:%S"), pages_done, reports, price_rows, volume_rows))


if __name__ == "__main__":
    main()
