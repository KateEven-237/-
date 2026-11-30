# -*- coding: utf-8 -*-
"""把 node1 上采集到的惠农网行情 JSONL 回传到本机 MySQL。

用法：python import_remote_quotes.py [--loop 300]
"""
import argparse
import io
import json
import os
import sys
import time
from datetime import datetime

import paramiko
import pymysql

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

HOST, USER, PWD = "192.168.88.101", "root", "123456"
REMOTE = "/tmp/cnhnb_quotes.jsonl"
DB = {
    "host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
    "database": "noveldata", "charset": "utf8mb4",
}


def db_conn():
    return pymysql.connect(**DB, autocommit=False)


def import_once(remote=REMOTE, source="cnhnb"):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PWD, timeout=15)
    sftp = c.open_sftp()
    try:
        with sftp.open(remote, "r") as f:
            raw = f.read().decode("utf-8", "replace")
    except IOError:
        raw = ""
    # 清空远端文件，避免重复导入
    if raw.strip():
        with sftp.open(remote, "w") as f:
            f.write(b"")
    sftp.close()
    c.close()

    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return 0, 0

    db = db_conn()
    now = datetime.now()
    ins = upd = 0
    with db.cursor() as cur:
        for ln in lines:
            try:
                row = json.loads(ln)
            except Exception:
                continue
            product = (row.get("product") or "").strip()
            place = (row.get("place") or "").strip()
            if not product or not place:
                continue
            try:
                qdate = datetime.strptime((row.get("date") or "")[:10], "%Y-%m-%d").date()
            except Exception:
                qdate = now.date()
            cur.execute(
                "SELECT id FROM market_quote WHERE source=%s AND product=%s AND place=%s AND quote_date=%s",
                (source, product, place, qdate),
            )
            found = cur.fetchone()
            if found:
                cur.execute(
                    "UPDATE market_quote SET price=%s, unit=%s, change_text=%s, url=%s, last_seen=%s WHERE id=%s",
                    (row.get("price"), row.get("unit"), row.get("change"), row.get("url"), now, found[0]),
                )
                upd += 1
            else:
                cur.execute(
                    "INSERT INTO market_quote(source,product,place,price,unit,change_text,quote_date,url,"
                    "first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (source, product, place, row.get("price"), row.get("unit"), row.get("change"),
                     qdate, row.get("url"), now, now),
                )
                ins += 1
    db.commit()
    db.close()
    return ins, upd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, default=0)
    ap.add_argument("--file", default=REMOTE)
    ap.add_argument("--source", default="cnhnb")
    args = ap.parse_args()
    while True:
        try:
            ins, upd = import_once(args.file, args.source)
            print("[%s] 导入完成：新增 %d，更新 %d" % (datetime.now().strftime("%H:%M:%S"), ins, upd))
        except Exception as exc:
            print("导入失败: %s" % exc)
        if not args.loop:
            break
        time.sleep(args.loop)


if __name__ == "__main__":
    main()
