# -*- coding: utf-8 -*-
"""销量表（market_volume_ton / market_volume_est）的同物异名合并。"""
import pymysql

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}
MERGE = {"西红柿": "番茄", "菜花": "花菜", "尖椒": "青椒", "黄秧白": "大白菜"}

conn = pymysql.connect(**DB, autocommit=False)
with conn.cursor() as cur:
    for alias, canon in MERGE.items():
        for table, key in (("market_volume_ton", "source"), ("market_volume_est", "source")):
            cur.execute("SELECT COUNT(*) FROM %s WHERE product=%%s" % table, (alias,))
            n = cur.fetchone()[0]
            if not n:
                continue
            cur.execute("""
                DELETE a FROM %(t)s a
                JOIN %(t)s b ON b.source=a.source AND b.quote_date=a.quote_date
                            AND b.product=%%s
                WHERE a.product=%%s
            """ % {"t": table}, (canon, alias))
            dup = cur.rowcount
            cur.execute("UPDATE %s SET product=%%s WHERE product=%%s" % table, (canon, alias))
            moved = cur.rowcount
            print("%-14s %-6s -> %-5s 移动 %3d 行, 去重 %2d 行" % (table, alias, canon, moved, dup))
conn.commit()

with conn.cursor() as cur:
    cur.execute("SELECT COUNT(*), COUNT(DISTINCT product) FROM market_volume_ton")
    print("market_volume_ton:", cur.fetchone())
    cur.execute("SELECT COUNT(*), COUNT(DISTINCT product) FROM market_volume_est")
    print("market_volume_est:", cur.fetchone())
conn.close()
