# -*- coding: utf-8 -*-
"""给 market_quote 增加 prev_price / prev_date 两列（本机与 node1 都加）。

node1 的 MySQL 5.7 不支持窗口函数，所以把"上一期价格"预先算好存成字段，
网页端只做普通查询即可。
"""
import os
import sys

import pymysql

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LOCAL = dict(host=os.environ.get("MYSQL_HOST", "127.0.0.1"), port=3306,
             user="root", password=os.environ.get("MYSQL_PASSWORD", "217291"),
             database="noveldata", charset="utf8mb4")
REMOTE = dict(host=os.environ.get("BIGDATA_DB_HOST", "192.168.88.101"), port=3306,
              user="root", password="root", database="bigdata", charset="utf8mb4")


def ensure_columns(cfg, label):
    conn = pymysql.connect(**cfg)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME='market_quote'",
                        (cfg["database"],))
            have = {r[0] for r in cur.fetchall()}
            for col, ddl in [("prev_price", "ALTER TABLE market_quote ADD COLUMN prev_price DECIMAL(10,2) NULL"),
                             ("prev_date", "ALTER TABLE market_quote ADD COLUMN prev_date DATE NULL")]:
                if col not in have:
                    cur.execute(ddl)
                    print("  %s: 新增列 %s" % (label, col))
                else:
                    print("  %s: 已存在 %s" % (label, col))
        conn.commit()
    finally:
        conn.close()


def fill_prev_local():
    """用窗口函数（MySQL 8）在本机算好 prev_*。"""
    conn = pymysql.connect(**LOCAL)
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE market_quote m
                JOIN (
                    SELECT id,
                           LAG(price)      OVER (PARTITION BY product, place ORDER BY quote_date) AS pp,
                           LAG(quote_date) OVER (PARTITION BY product, place ORDER BY quote_date) AS pd
                    FROM market_quote
                ) x ON x.id = m.id
                SET m.prev_price = x.pp, m.prev_date = x.pd
            """)
            n = cur.rowcount
        conn.commit()
        print("  本机 prev_* 已刷新，影响 %d 行" % n)
    finally:
        conn.close()


if __name__ == "__main__":
    print("检查列：")
    ensure_columns(LOCAL, "本机")
    ensure_columns(REMOTE, "node1")
    print("\n计算上一期价格：")
    fill_prev_local()
