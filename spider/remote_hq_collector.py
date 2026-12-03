# -*- coding: utf-8 -*-
"""在 node1 上运行的惠农网蔬菜行情采集器（输出 JSONL，供回传）。

用法（node1）：
  nohup python3 remote_hq_collector.py --pages 375 --delay 20 > /tmp/cnhnb.log 2>&1 &
"""
import argparse
import json
REGION = "0"
import random
import re
import sys
import time

import requests
from lxml import etree

COOKIE = "PUT_COOKIE_HERE"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0")
PAGE_URL = "https://www.cnhnb.com/hangqing/cdlist-2003192-0-%s-0-0-%d/"
OUT = "/tmp/cnhnb_quotes.jsonl"
PROGRESS = "/tmp/cnhnb_progress.json"


def fetch(page, region="0", retries=3):
    url = PAGE_URL % (region, page)
    for attempt in range(retries):
        try:
            r = requests.get(url, headers={
                "user-agent": UA, "cookie": COOKIE,
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "accept-language": "zh-CN,zh;q=0.9",
                "referer": "https://www.cnhnb.com/hangqing/sczw/",
            }, timeout=30)
            r.encoding = "utf-8"
            if r.status_code == 200 and "请验证" not in r.text:
                return r.text
            print("page %d status %d" % (page, r.status_code), flush=True)
        except Exception as exc:
            print("page %d err %s" % (page, exc), flush=True)
        time.sleep(120 + attempt * 60)
    return None


def parse(html):
    e = etree.HTML(html)
    rows = []
    for it in e.xpath('//li[contains(@class,"market-list-item")]'):
        def txt(xp):
            v = it.xpath(xp)
            if not v:
                return ""
            if isinstance(v[0], str):
                return v[0].strip()
            return "".join(v[0].itertext()).strip()

        product = txt('.//span[contains(@class,"product")]')
        place = txt('.//span[contains(@class,"place")]')
        price_text = txt('.//span[contains(@class,"price")]')
        if not product or not place:
            continue
        m = re.search(r"(\d+(?:\.\d+)?)", price_text)
        u = re.search(r"元\s*/\s*(\S+)", price_text)
        rows.append({
            "product": product, "place": place,
            "price": float(m.group(1)) if m else None,
            "unit": "元/" + u.group(1) if u else None,
            "change": txt('.//span[contains(@class,"lifting")]') or "-",
            "date": txt('.//span[contains(@class,"time")]'),
            "url": ("https://www.cnhnb.com" + it.xpath(".//a/@href")[0]) if it.xpath(".//a/@href") else None,
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--pages", type=int, default=375)
    ap.add_argument("--delay", type=float, default=20)
    ap.add_argument("--region", default="0")
    ap.add_argument("--out", default="/tmp/cnhnb_quotes.jsonl")
    ap.add_argument("--progress", default="/tmp/cnhnb_progress.json")
    args = ap.parse_args()

    total = 0
    global OUT, PROGRESS, REGION
    OUT = args.out
    PROGRESS = args.progress
    REGION = args.region
    with open(OUT, "a", encoding="utf-8") as f:
        for page in range(args.start, args.start + args.pages):
            html = fetch(page, REGION)
            if html is None:
                print("stop at page %d" % page, flush=True)
                break
            rows = parse(html)
            if not rows:
                print("no rows at page %d, stop" % page, flush=True)
                break
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            total += len(rows)
            with open(PROGRESS, "w") as pf:
                json.dump({"last_page": page, "rows": total, "updated": time.strftime("%Y-%m-%d %H:%M:%S")}, pf)
            print("page %d rows %d total %d" % (page, len(rows), total), flush=True)
            time.sleep(args.delay + random.uniform(0, 5))


if __name__ == "__main__":
    main()
