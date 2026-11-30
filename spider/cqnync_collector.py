# -*- coding: utf-8 -*-
"""重庆农业信息网 —— 双福国际农贸城每日蔬菜批发价采集器。

页面：http://www.cqnync.cn/zt/snhbs/details.aspx?topicId={id}&ci=4098&psi=117
正文里有："价格排在前十位的大宗蔬菜品种的批发价（单位：元/公斤）分别为
大蒜10.50，红小米辣7.50，莲藕5.50 ..."
按 topicId 递减抓历史日报，写入 noveldata.market_quote（source='cqnync'）。
"""
import argparse
import io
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

URL = "http://www.cqnync.cn/zt/snhbs/details.aspx?topicId=%d&ci=4098&psi=117"
H = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}


def db_conn():
    return pymysql.connect(**DB, autocommit=False)


def parse_page(html):
    e = etree.HTML(html)
    text = "\n".join(t.strip() for t in e.xpath("//body//text()") if t.strip())
    title = (e.xpath("//title/text()") or [""])[0]
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", title) or re.search(r"发布时间：\s*(20\d{2}-\d{2}-\d{2})", text)
    if not m:
        return None
    if len(m.groups()) == 3:
        date = "%04d-%02d-%02d" % tuple(int(x) for x in m.groups())
    else:
        date = m.group(1)
    # 只取"价格排在前十位...分别为..."这一段
    m2 = re.search(r"前十位.{0,40}分别为(.+?)。", text, re.S)
    if not m2:
        return None
    seg = m2.group(1)
    items = re.findall(r"([\u4e00-\u9fa5A-Za-z]+?)(\d+(?:\.\d+)?)", seg)
    rows = []
    for name, price in items:
        name = name.strip()
        if not name or len(name) > 10:
            continue
        try:
            p = float(price) / 2.0  # 元/公斤 -> 元/斤
        except ValueError:
            continue
        rows.append({"product": name, "price": round(p, 2), "date": date})
    return {"date": date, "title": title, "rows": rows}


def save(db, date, rows):
    now = datetime.now()
    ins = upd = 0
    qdate = datetime.strptime(date, "%Y-%m-%d").date()
    with db.cursor() as cur:
        for row in rows:
            cur.execute(
                "SELECT id FROM market_quote WHERE source=%s AND product=%s AND place=%s AND quote_date=%s",
                ("cqnync", row["product"], "重庆双福国际农贸城", qdate),
            )
            found = cur.fetchone()
            if found:
                cur.execute("UPDATE market_quote SET price=%s, last_seen=%s WHERE id=%s",
                            (row["price"], now, found[0]))
                upd += 1
            else:
                cur.execute(
                    "INSERT INTO market_quote(source,product,place,price,unit,change_text,quote_date,url,"
                    "first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    ("cqnync", row["product"], "重庆双福国际农贸城", row["price"], "元/斤", None,
                     qdate, URL % 0, now, now),
                )
                ins += 1
    db.commit()
    return ins, upd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=796534)
    ap.add_argument("--count", type=int, default=150)
    ap.add_argument("--delay", type=float, default=0.8)
    args = ap.parse_args()

    db = db_conn()
    total = 0
    for i in range(args.count):
        tid = args.start - i
        url = URL % tid
        try:
            r = requests.get(url, headers=H, timeout=20)
            r.encoding = r.apparent_encoding
            parsed = parse_page(r.text)
        except Exception as exc:
            print("topicId %d 失败: %s" % (tid, exc))
            continue
        if not parsed or not parsed["rows"]:
            continue
        ins, upd = save(db, parsed["date"], parsed["rows"])
        total += len(parsed["rows"])
        print("%s topicId=%d：%d 个品种（新增 %d/更新 %d）"
              % (parsed["date"], tid, len(parsed["rows"]), ins, upd))
        time.sleep(args.delay)
    print("[%s] 完成：双福日报 %d 条" % (datetime.now().strftime("%H:%M:%S"), total))
    db.close()


if __name__ == "__main__":
    main()
