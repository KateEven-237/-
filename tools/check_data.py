# -*- coding: utf-8 -*-
"""一键检查数据是否更新：本机源库 + node1 的 Spark 结果库。"""
import os
import sys

import pymysql

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HOSTS = {
    "本机 noveldata（采集源数据）": dict(host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
                                      port=3306, user="root", password="217291",
                                      database="noveldata"),
    "node1 bigdata（Spark 结果）": dict(host="192.168.88.101", port=3306, user="root",
                                     password="root", database="bigdata"),
}

TABLES = [
    ("market_quote", "quote_date", "源数据/行情明细"),
    ("market_daily", "quote_date", "每日每品种均价"),
    ("market_month", "ym", "月度汇总"),
    ("market_top", "product", "热门品种"),
    ("market_band", "band", "价格区间"),
    ("market_place", "place", "产地分布"),
    ("market_category", "category", "品类分布"),
]


def check(label, cfg):
    print("\n【%s】" % label)
    try:
        conn = pymysql.connect(charset="utf8mb4", connect_timeout=6, **cfg)
    except Exception as e:
        print("  连接失败：%s" % str(e)[:80])
        return
    try:
        with conn.cursor() as cur:
            print("  %-18s %8s  %s" % ("表", "行数", "最新"))
            for tbl, datecol, _desc in TABLES:
                try:
                    cur.execute("SELECT COUNT(*) FROM %s" % tbl)
                    cnt = cur.fetchone()[0]
                    mx = "-"
                    if datecol:
                        cur.execute("SELECT MAX(%s) FROM %s" % (datecol, tbl))
                        mx = cur.fetchone()[0]
                    print("  %-18s %8d  %s" % (tbl, cnt, mx))
                except Exception:
                    print("  %-18s %8s  %s" % (tbl, "-", "（无此表）"))
    finally:
        conn.close()


for label, cfg in HOSTS.items():
    check(label, cfg)
