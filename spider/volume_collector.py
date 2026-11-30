# -*- coding: utf-8 -*-
"""惠农网供应「成交量」采集器 —— 真实成交额 / 估算成交量 / 成交笔数。

数据来源
  * 列表页 https://www.cnhnb.com/p/sczw-0-0-0-0-{page}/ 每个在售商品带「成交 X 万元」
  * 详情页 https://www.cnhnb.com/gongying/{id}/ 带「N 成交」（成交笔数，需逐条请求）

口径说明（重要）
  * 惠农网只公开**成交额**，不公开品种级成交量，也无法按重庆筛选（列表按店铺所在地），
    重庆双福日报只发布「价格前十」和加权均价、不发布单品种交易量；
  * 所以本采集器算的是**全国口径**：
        volume = Σ(该商品成交额 / 该商品单价)   # 估算斤数，单价单位 元/斤
        gmv    = Σ 成交额（元）
        orders = 抽样详情页的成交笔数之和（--detail N 控制抽样品种数，0 = 不采）
  * 写入 noveldata.market_volume，scope='全国'，供 build_dataset.py 补齐月度 volume/orders。

用法：
  python volume_collector.py --pages 5              # 抓 5 页列表，写当日汇总
  python volume_collector.py --pages 5 --detail 10  # 再抽样 10 个品种的详情取成交笔数
  python volume_collector.py --date 2026-11-30      # 指定日期（补采）
"""
import argparse
import os
import re
import sys
import time
from datetime import date, datetime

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

DDL = """
CREATE TABLE IF NOT EXISTS market_volume (
  id BIGINT NOT NULL AUTO_INCREMENT,
  source VARCHAR(32) NOT NULL DEFAULT 'cnhnb_supply',
  product VARCHAR(64) NOT NULL,
  quote_date DATE NOT NULL,
  scope VARCHAR(16) NOT NULL DEFAULT '全国',
  gmv DECIMAL(16,2) DEFAULT NULL,
  volume DECIMAL(16,2) DEFAULT NULL,
  orders INT DEFAULT NULL,
  items INT DEFAULT NULL,
  updated_at DATETIME NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_vol (source, product, quote_date, scope),
  KEY idx_vol_date (quote_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

_NAME_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "utils", "veg_categories.json")
VEG_NAMES = []
try:
    import json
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


def ensure(db):
    with db.cursor() as cur:
        cur.execute(DDL)
    db.commit()


def guess_product(title):
    """从营销标题里认出蔬菜品种（最长匹配）。"""
    title = (title or "").strip()
    if not title:
        return None
    for name in VEG_NAMES:
        if name in title:
            return name
    for kw in ("木耳", "香菇", "辣椒", "番茄", "土豆", "白菜", "萝卜", "黄瓜"):
        if kw in title:
            return kw
    return None


def parse_money(text):
    """'成交66.5万元' -> 665000.0 ; '成交5000元' -> 5000.0"""
    if not text:
        return None
    m = re.search(r"成交\s*([\d.]+)\s*(万元|万|元)", text)
    if not m:
        return None
    val = float(m.group(1))
    return val * 10000 if "万" in m.group(2) else val


def fetch_list(page):
    r = requests.get(BASE_URL.format(page=page), headers=HEADERS, timeout=30)
    r.raise_for_status()
    r.encoding = r.apparent_encoding or "utf-8"
    return etree.HTML(r.text)


def parse_cards(html):
    """返回 [{title, price, gmv, id}]。"""
    out = []
    for item in html.xpath('//div[contains(@class,"supply-item")]'):
        try:
            price_txt = item.xpath('.//span[contains(@class,"sp1")]/text()')
            price = float(price_txt[0]) if price_txt else None
            turnover = item.xpath('.//div[contains(@class,"turnover")]/text()')
            gmv = parse_money(" ".join(turnover) if turnover else "")
            title = "".join(item.xpath('.//h2//text()')).strip()
            href = item.xpath('.//a[contains(@href,"/gongying/")]/@href')
            gid = re.search(r"/gongying/(\d+)/", href[0]).group(1) if href else None
            if price and gmv and title:
                out.append({"title": title, "price": price, "gmv": gmv, "id": gid})
        except Exception:
            continue
    return out


def fetch_orders(item_id):
    """详情页「N 成交」-> N（成交笔数）；失败返回 None。"""
    if not item_id:
        return None
    try:
        r = requests.get(DETAIL_URL.format(id=item_id), headers=HEADERS, timeout=25)
        r.encoding = r.apparent_encoding or "utf-8"
        m = re.search(r'<span class="s1"[^>]*>(\d+)</span>\s*成交', r.text)
        if not m:
            m = re.search(r"(\d+)\s*成交", r.text)
        return int(m.group(1)) if m else None
    except Exception:
        return None


def collect(pages, detail_n, target_date, delay=1.0):
    db = db_conn()
    ensure(db)
    # product -> {"gmv": float, "volume": float, "items": int, "ids": [str]}
    agg = {}
    seen = 0

    for page in range(1, pages + 1):
        try:
            html = fetch_list(page)
        except Exception as exc:
            print("第 %d 页失败: %s" % (page, exc))
            break
        cards = parse_cards(html)
        if not cards:
            print("第 %d 页无商品卡，停止" % page)
            break
        for c in cards:
            name = guess_product(c["title"])
            if not name:
                continue
            a = agg.setdefault(name, {"gmv": 0.0, "volume": 0.0, "items": 0, "ids": []})
            a["gmv"] += c["gmv"]
            a["volume"] += c["gmv"] / c["price"]
            a["items"] += 1
            if c["id"] and len(a["ids"]) < 3:
                a["ids"].append(c["id"])
            seen += 1
        print("第 %d 页：%d 个商品，已归集 %d 个品种" % (page, len(cards), len(agg)))
        if page < pages:
            time.sleep(delay)

    # 按成交额从大到小，抽样详情页取成交笔数
    orders_map = {}
    if detail_n > 0 and agg:
        top = sorted(agg.items(), key=lambda kv: -kv[1]["gmv"])[:detail_n]
        print("抽样 %d 个品种取成交笔数…" % len(top))
        for name, a in top:
            total = 0
            got = False
            for gid in a["ids"][:1]:
                n = fetch_orders(gid)
                if n is not None:
                    total += n
                    got = True
                time.sleep(0.4)
            orders_map[name] = total if got else None
            print("  %-6s 成交笔数 %s" % (name, orders_map[name]))

    now = datetime.now()
    saved = 0
    with db.cursor() as cur:
        for name, a in agg.items():
            cur.execute(
                "INSERT INTO market_volume(source, product, quote_date, scope, gmv, volume, orders, items, updated_at) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE gmv=VALUES(gmv), volume=VALUES(volume), "
                "orders=VALUES(orders), items=VALUES(items), updated_at=VALUES(updated_at)",
                ("cnhnb_supply", name, target_date, "全国",
                 round(a["gmv"], 2), round(a["volume"], 2),
                 orders_map.get(name), a["items"], now),
            )
            saved += 1
    db.commit()
    db.close()
    print("[%s] 完成：%d 个品种、%d 个商品样本 → market_volume（%s）"
          % (now.strftime("%H:%M:%S"), saved, seen, target_date))
    return saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=5)
    ap.add_argument("--detail", type=int, default=0, help="抽样详情页取成交笔数的品种数，0=不采")
    ap.add_argument("--date", default=None, help="指定日期 YYYY-MM-DD，默认今天")
    args = ap.parse_args()
    collect(args.pages, args.detail, args.date or date.today().isoformat())


if __name__ == "__main__":
    main()
