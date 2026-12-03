# -*- coding: utf-8 -*-
"""重庆双福日报归档采集器：从列表页回溯所有历史日报。

列表：http://www.cqnync.cn/zt/snhbs/List.aspx?psi=117&ci=4098&pageIndex={n}
      （共 348 页，每页 20 条，含 topicId + 发布日期）
只取标题含"双福"和"蔬菜"的日报，进详情解析"价格前十品种"。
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

BASE = "http://www.cqnync.cn/zt/snhbs/"
LIST = BASE + "List.aspx?psi=117&ci=4098&pageIndex=%d"
DETAIL = BASE + "details.aspx?topicId=%d&ci=4098&psi=117"
H = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}


def db_conn():
    return pymysql.connect(**DB, autocommit=False)


def list_page(page_index):
    try:
        r = requests.get(LIST % page_index, headers=H, timeout=20)
        r.encoding = r.apparent_encoding
        e = etree.HTML(r.text)
        out = []
        for li in e.xpath('//li[a[contains(@href,"details.aspx?topicId=")]]'):
            a = li.xpath(".//a")[0]
            href = a.get("href") or ""
            m = re.search(r"topicId=(\d+)", href)
            if not m:
                continue
            title = "".join(a.itertext()).strip()
            date_span = li.xpath('.//span[contains(@class,"pubTime")]/text()')
            date = date_span[0].strip() if date_span else ""
            out.append({"topic_id": int(m.group(1)), "title": title, "date": date})
        return out
    except Exception:
        return []


def parse_detail(topic_id, fallback_date):
    try:
        r = requests.get(DETAIL % topic_id, headers=H, timeout=20)
        r.encoding = r.apparent_encoding
        e = etree.HTML(r.text)
        text = "\n".join(t.strip() for t in e.xpath("//body//text()") if t.strip())
        m = re.search(r"前十位.{0,40}分别为(.+?)。", text, re.S)
        if not m:
            return None
        rows = []
        for name, price in re.findall(r"([\u4e00-\u9fa5A-Za-z]+?)(\d+(?:\.\d+)?)", m.group(1)):
            name = name.strip()
            if not name or len(name) > 10:
                continue
            try:
                p = round(float(price) / 2.0, 2)
            except ValueError:
                continue
            rows.append({"product": name, "price": p})
        date = fallback_date
        dm = re.search(r"发布时间：\s*(20\d{2}-\d{2}-\d{2})", text)
        if dm:
            date = dm.group(1)
        return {"date": date, "rows": rows}
    except Exception:
        return None


def save(db, date, rows, topic_id=None):
    now = datetime.now()
    try:
        qdate = datetime.strptime(date, "%Y-%m-%d").date()
    except Exception:
        return 0, 0
    ins = upd = 0
    url = DETAIL % topic_id if topic_id else (DETAIL % 0)
    with db.cursor() as cur:
        for row in rows:
            cur.execute(
                "SELECT id FROM market_quote WHERE source=%s AND product=%s AND place=%s AND quote_date=%s",
                ("cqnync", row["product"], "重庆双福国际农贸城", qdate),
            )
            found = cur.fetchone()
            if found:
                cur.execute("UPDATE market_quote SET price=%s, url=COALESCE(%s, url), last_seen=%s WHERE id=%s",
                            (row["price"], url, now, found[0]))
                upd += 1
            else:
                cur.execute(
                    "INSERT INTO market_quote(source,product,place,price,unit,change_text,quote_date,url,"
                    "first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    ("cqnync", row["product"], "重庆双福国际农贸城", row["price"], "元/斤", None,
                     qdate, url, now, now),
                )
                ins += 1
    db.commit()
    return ins, upd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start-page", type=int, default=0)
    ap.add_argument("--pages", type=int, default=348)
    ap.add_argument("--stop-date", default="2024-01-01")
    args = ap.parse_args()

    db = db_conn()
    total = 0
    for pi in range(args.start_page, args.start_page + args.pages):
        items = list_page(pi)
        reports = [x for x in items if "双福" in x["title"] and "蔬菜" in x["title"] and x["date"]]
        if reports and max(x["date"] for x in reports) < args.stop_date:
            print("pageIndex %d 已早于 %s，停止" % (pi, args.stop_date))
            break
        got = 0
        for it in reports:
            parsed = parse_detail(it["topic_id"], it["date"])
            if not parsed or not parsed["rows"]:
                continue
            ins, upd = save(db, parsed["date"], parsed["rows"], it["topic_id"])
            got += len(parsed["rows"])
            if got % 30 == 0:
                print("   ...%s 累计 %d" % (parsed["date"], total + got))
        total += got
        if reports:
            print("pageIndex %d：日报 %d 篇，入库 %d 条，累计 %d" % (pi, len(reports), got, total))
        time.sleep(0.4)
    print("[%s] 归档完成：%d 条" % (datetime.now().strftime("%H:%M:%S"), total))
    db.close()


if __name__ == "__main__":
    main()
