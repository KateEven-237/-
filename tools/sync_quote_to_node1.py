# -*- coding: utf-8 -*-
"""把本机 noveldata.market_quote 同步到 node1 的 bigdata 库。

目的：行情列表/实时明细改为读公共库，多人看到的爬虫数据一致。
做法：按唯一键 (source, product, place, quote_date) 做 upsert，只增改不删。

用法：
  python tools/sync_quote_to_node1.py            # 增量同步
  python tools/sync_quote_to_node1.py --full     # 先清空再全量灌
  python tools/sync_quote_to_node1.py --dry-run  # 只统计，不写
"""
import argparse
import os
import sys
import time

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

LOCAL = {
    "host": os.environ.get("MYSQL_HOST", "127.0.0.1"),
    "port": int(os.environ.get("MYSQL_PORT", 3306)),
    "user": os.environ.get("MYSQL_USER", "root"),
    "password": os.environ.get("MYSQL_PASSWORD", "217291"),
    "database": os.environ.get("MYSQL_DATABASE", "noveldata"),
    "charset": "utf8mb4",
}

REMOTE = {
    "host": os.environ.get("BIGDATA_DB_HOST", "192.168.88.101"),
    "port": int(os.environ.get("BIGDATA_DB_PORT", 3306)),
    "user": os.environ.get("BIGDATA_DB_USER", "root"),
    "password": os.environ.get("BIGDATA_DB_PASSWORD", "root"),
    "database": os.environ.get("BIGDATA_DB_NAME", "bigdata"),
    "charset": "utf8mb4",
}

DDL = """
CREATE TABLE IF NOT EXISTS `market_quote` (
  `id` bigint NOT NULL AUTO_INCREMENT,
  `source` varchar(32) NOT NULL DEFAULT 'cnhnb',
  `product` varchar(64) NOT NULL,
  `place` varchar(128) NOT NULL,
  `price` decimal(10,2) DEFAULT NULL,
  `unit` varchar(32) DEFAULT NULL,
  `change_text` varchar(32) DEFAULT NULL,
  `quote_date` date NOT NULL,
  `url` varchar(255) DEFAULT NULL,
  `first_seen` datetime NOT NULL,
  `last_seen` datetime NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_quote` (`source`,`product`,`place`,`quote_date`),
  KEY `idx_date` (`quote_date`),
  KEY `idx_product` (`product`),
  KEY `idx_place` (`place`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

COLS = ["source", "product", "place", "price", "unit", "change_text",
        "quote_date", "url", "first_seen", "last_seen",
        "prev_price", "prev_date"]

BATCH = 2000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="先清空远端再全量灌")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    t0 = time.time()

    src = pymysql.connect(cursorclass=pymysql.cursors.DictCursor, **LOCAL)
    with src.cursor() as cur:
        cur.execute("SELECT %s FROM market_quote ORDER BY id" % ",".join(COLS))
        rows = cur.fetchall()
    src.close()
    print("[1/3] 本机待同步 %d 行" % len(rows))

    if args.dry_run:
        print("（dry-run，未写入远端）")
        return

    dst = pymysql.connect(autocommit=False, **REMOTE)
    try:
        with dst.cursor() as cur:
            cur.execute(DDL)
            if args.full:
                cur.execute("TRUNCATE TABLE market_quote")
                print("[2/3] 已清空远端表")
            else:
                print("[2/3] 增量 upsert")

        sql = ("INSERT INTO market_quote (%s) VALUES (%s) "
               "ON DUPLICATE KEY UPDATE price=VALUES(price), unit=VALUES(unit), "
               "change_text=VALUES(change_text), url=VALUES(url), last_seen=VALUES(last_seen), "
               "prev_price=VALUES(prev_price), prev_date=VALUES(prev_date)"
               % (",".join(COLS), ",".join(["%s"] * len(COLS))))

        done = 0
        with dst.cursor() as cur:
            for i in range(0, len(rows), BATCH):
                chunk = rows[i:i + BATCH]
                cur.executemany(sql, [[r[c] for c in COLS] for r in chunk])
                dst.commit()
                done += len(chunk)
                print("      已同步 %d/%d" % (done, len(rows)))

        with dst.cursor() as cur:
            cur.execute("SELECT COUNT(*), MAX(quote_date) FROM market_quote")
            cnt, mx = cur.fetchone()
        print("[3/3] 远端现有 %d 行，最新日期 %s（耗时 %.1fs）"
              % (cnt, mx, time.time() - t0))
    finally:
        dst.close()


if __name__ == "__main__":
    main()
