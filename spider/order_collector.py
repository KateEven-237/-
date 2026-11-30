# -*- coding: utf-8 -*-
"""惠农网「在线成交」逐笔采集器 —— 真实成交量（斤）。

数据来源
  商品详情页 SSR 内嵌的 DetailOrderObj.list：每笔成交含
      qty（数量）、unit（斤/袋/件…）、completeTime（成交时间）、specName、buyer（脱敏）
  以及 detailTab 里「在线成交」的总笔数。

为什么可信
  这是平台展示的**逐笔成交记录**，不是估算值。qty+unit 直接给出成交量；
  只有单位是「斤/公斤」的才计入 volume（换算成斤），袋/件/箱因无统一重量只计笔数。

局限
  * 每个商品只能拿到最新 10 笔（翻页走 XHR，接口未公开），所以要**每天跑**才能攒全；
  * 覆盖范围 = 惠农网供应列表前 N 页的在售商品（全国口径）。

用法：
  python order_collector.py --pages 10            # 扫 10 页商品，抓各自最新成交
  python order_collector.py --pages 10 --max-items 200
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import pymysql
import requests
from lxml import etree

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

BASE_URL = "https://www.cnhnb.com/p/sczw-0-0-0-0-{page}/"
DETAIL_URL = "https://www.cnhnb.com/gongying/{id}/"
HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "accept-language": "zh-CN,zh;q=0.9",
    "referer": "https://www.cnhnb.com/",
}
DB = {
    "host": os.environ.get("REALTIME_DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("REALTIME_DB_PORT", 3306)),
    "user": os.environ.get("REALTIME_DB_USER", "root"),
    "password": os.environ.get("REALTIME_DB_PASSWORD", "217291"),
    "database": os.environ.get("REALTIME_DB_NAME", "noveldata"),
    "charset": "utf8mb4",
}

NODE = os.environ.get("NODE_BIN") or "node"
NODE_JS = ("const fs=require('fs');const s=fs.readFileSync(process.argv[2],'utf8');"
           "process.stdout.write(JSON.stringify(new Function('return '+s)()))")

DDL = """
CREATE TABLE IF NOT EXISTS item_order (
  id BIGINT NOT NULL AUTO_INCREMENT,
  item_id VARCHAR(32) NOT NULL,
  product VARCHAR(64) NOT NULL,
  qty DECIMAL(12,2) DEFAULT NULL,
  unit VARCHAR(16) DEFAULT NULL,
  buyer VARCHAR(32) DEFAULT NULL,
  spec VARCHAR(160) DEFAULT NULL,
  complete_time DATETIME DEFAULT NULL,
  complete_date DATE DEFAULT NULL,
  price DECIMAL(10,2) DEFAULT NULL,
  url VARCHAR(255) DEFAULT NULL,
  collected_at DATETIME NOT NULL,
  order_key CHAR(40) NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_order (order_key),
  KEY idx_odate (complete_date),
  KEY idx_oprod (product)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

_NAME_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "utils", "veg_categories.json")
VEG_NAMES = []
try:
    with open(_NAME_FILE, encoding="utf-8") as f:
        _tree = json.load(f)
    for _cat, _items in _tree.items():
        if _cat == "地区":
            continue
        VEG_NAMES.extend([n.strip() for n in _items if n and n.strip()])
    VEG_NAMES = sorted(set(VEG_NAMES), key=len, reverse=True)
except Exception:
    VEG_NAMES = []


def db_conn():
    return pymysql.connect(**DB, autocommit=False)


def guess_product(title):
    title = (title or "").strip()
    for name in VEG_NAMES:
        if name in title:
            return name
    # 官方树里没有的叫法，按关键词归到最接近的品种
    for kw, name in (
        ("彩椒", "辣椒"), ("辣椒", "辣椒"), ("尖椒", "辣椒"), ("椒", "辣椒"),
        ("蒜", "大蒜"), ("姜", "生姜"), ("葱", "大葱"),
        ("笋", "竹笋"), ("百合", "鲜百合"), ("虫草", "北虫草"),
        ("木耳", "木耳"), ("香菇", "香菇"), ("菇", "香菇"), ("菌", "香菇"),
        ("番茄", "番茄"), ("土豆", "土豆"), ("白菜", "大白菜"), ("萝卜", "萝卜"),
        ("黄瓜", "黄瓜"), ("南瓜", "南瓜"), ("豆", "豆角"),
    ):
        if kw in title:
            return name
    return None


def norm_qty_jin(qty, unit):
    """把数量换算成斤；无法换算的单位返回 None。"""
    if qty is None:
        return None
    try:
        q = float(qty)
    except (TypeError, ValueError):
        return None
    u = (unit or "").strip()
    if u in ("斤",):
        return q
    if u in ("公斤", "千克", "kg", "KG"):
        return q * 2
    if u in ("克", "g", "G"):
        return q / 500.0
    if u in ("吨", "t", "T"):
        return q * 2000.0
    return None


def fetch_list(page):
    r = requests.get(BASE_URL.format(page=page), headers=HEADERS, timeout=30)
    r.raise_for_status()
    r.encoding = r.apparent_encoding or "utf-8"
    return etree.HTML(r.text)


def parse_cards(html):
    out = []
    for item in html.xpath('//div[contains(@class,"supply-item")]'):
        try:
            price_txt = item.xpath('.//span[contains(@class,"sp1")]/text()')
            price = float(price_txt[0]) if price_txt else None
            title = "".join(item.xpath('.//h2//text()')).strip()
            href = item.xpath('.//a[contains(@href,"/gongying/")]/@href')
            gid = re.search(r"/gongying/(\d+)/", href[0]).group(1) if href else None
            if title and gid:
                out.append({"id": gid, "title": title, "price": price})
        except Exception:
            continue
    return out


def fetch_detail_orders(item_id):
    """返回 (orders, total_orders)。orders 为 list[dict]。"""
    r = requests.get(DETAIL_URL.format(id=item_id), headers=HEADERS, timeout=25)
    r.encoding = r.apparent_encoding or "utf-8"
    html = r.text
    m = re.search(r"window\.__NUXT__\s*=\s*(.*?)\s*</script>", html, re.S)
    if not m:
        return [], None
    expr = m.group(1).rstrip().rstrip(";")
    with tempfile.TemporaryDirectory() as td:
        e = Path(td) / "e.js"
        n = Path(td) / "n.js"
        e.write_text(expr, encoding="utf-8")
        n.write_text(NODE_JS, encoding="utf-8")
        p = subprocess.run([NODE, str(n), str(e)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        if p.returncode != 0:
            return [], None
        data = json.loads(p.stdout)
    d0 = (data.get("data") or [{}])[0]
    obj = d0.get("DetailOrderObj") or {}
    return obj.get("list") or [], obj.get("total")


def collect(pages, max_items, delay=0.6):
    db = db_conn()
    with db.cursor() as cur:
        cur.execute(DDL)
    db.commit()

    cards = []
    for page in range(1, pages + 1):
        try:
            html = fetch_list(page)
        except Exception as exc:
            print("列表第 %d 页失败: %s" % (page, exc))
            break
        got = parse_cards(html)
        if not got:
            break
        cards.extend(got)
        print("列表第 %d 页：%d 个商品（累计 %d）" % (page, len(got), len(cards)))
        if page < pages:
            time.sleep(delay)

    # 去重
    seen, items = set(), []
    for c in cards:
        if c["id"] in seen:
            continue
        seen.add(c["id"])
        items.append(c)
    items = items[:max_items]
    print("待抓详情商品数:", len(items))

    now = datetime.now()
    inserted = 0
    with_orders = 0
    for idx, c in enumerate(items, 1):
        product = guess_product(c["title"])
        try:
            orders, total = fetch_detail_orders(c["id"])
        except Exception as exc:
            print("  [%d/%d] %s 详情失败: %s" % (idx, len(items), c["id"], exc))
            continue
        if orders:
            with_orders += 1
        with db.cursor() as cur:
            for o in orders:
                ct = (o.get("completeTime") or "").strip()
                try:
                    dt = datetime.strptime(ct, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                # 优先用成交记录自带的商品名，其次用列表卡标题
                prod = guess_product(o.get("productName") or "") or product
                qty = o.get("qty")
                unit = (o.get("unit") or "").strip()
                key_src = "%s|%s|%s|%s|%s" % (c["id"], ct, o.get("buyer", ""),
                                              qty, o.get("specName", ""))
                key = hashlib.sha1(key_src.encode("utf-8")).hexdigest()
                cur.execute(
                    "INSERT IGNORE INTO item_order(item_id, product, qty, unit, buyer, spec, "
                    "complete_time, complete_date, price, url, collected_at, order_key) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (c["id"], prod or "", qty, unit, o.get("buyer"),
                     (o.get("specName") or "")[:160], dt, dt.date(), c["price"],
                     DETAIL_URL.format(id=c["id"]), now, key),
                )
                inserted += cur.rowcount
        db.commit()
        if idx % 20 == 0:
            print("  进度 %d/%d，已入库 %d 笔" % (idx, len(items), inserted))
        time.sleep(delay)

    db.close()
    print("[%s] 完成：%d 个商品（%d 个有成交记录），新增 %d 笔真实成交"
          % (now.strftime("%H:%M:%S"), len(items), with_orders, inserted))
    return inserted


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=10)
    ap.add_argument("--max-items", type=int, default=200)
    args = ap.parse_args()
    collect(args.pages, args.max_items)


if __name__ == "__main__":
    main()
