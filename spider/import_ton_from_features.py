# -*- coding: utf-8 -*-
"""把 cqnync_daily 里尚未入库的真实吨位（主要是 2022 年）补进 market_volume_ton。"""
import json

import pymysql

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

conn = pymysql.connect(**DB, autocommit=False)
with conn.cursor() as cur:
    cur.execute("SELECT d, top_ton, url FROM cqnync_daily WHERE top_ton IS NOT NULL")
    rows = cur.fetchall()

inserted = 0
with conn.cursor() as cur:
    for d, raw, url in rows:
        try:
            items = json.loads(raw)
        except Exception:
            continue
        for it in items:
            name, ton = it.get("name"), it.get("ton")
            if not name or ton is None:
                continue
            cur.execute("""
                INSERT INTO market_volume_ton(source,product,quote_date,volume_ton,url,updated_at)
                VALUES('cqnync',%s,%s,%s,%s,NOW())
                ON DUPLICATE KEY UPDATE volume_ton=VALUES(volume_ton), url=VALUES(url)
            """, (name, d, float(ton), url))
            inserted += cur.rowcount
conn.commit()

with conn.cursor() as cur:
    cur.execute("SELECT COUNT(*), MIN(quote_date), MAX(quote_date) FROM market_volume_ton")
    print("market_volume_ton 现在:", cur.fetchone())
conn.close()
print("本次写入行数:", inserted)
