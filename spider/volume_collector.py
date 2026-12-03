# -*- coding: utf-8 -*-
"""惠农网供应「成交」采集器 —— 逐日增量版（真实成交额 / 成交笔数）。

为什么要有「增量」
  惠农网每个商品展示的是**累计**成交额（如「成交66.5万元」）与**累计**成交笔数（详情页「774 成交」）。
  若每天直接把这些累计值按日相加，会严重虚增。所以本采集器：
     1) 每次采集把每个商品的累计值存进 item_snapshot；
     2) 与上一次快照比较，得到**当日增量**（Δ成交额 / Δ成交笔数）；
     3) 增量按品种汇总写入 market_volume（quote_date=今天）。

口径（必须如实标注）
  * 成交额、成交笔数：真实（来自惠农网页面）
  * 成交量(斤)：**估算** = Δ成交额 / 当前单价（平台不公布按品种的成交重量）
  * 覆盖范围：惠农网供应列表前 N 页的在售商品（按店铺所在地，全国口径，无法筛重庆）

用法：
  python volume_collector.py --pages 10            # 采列表 + 计算今日增量
  python volume_collector.py --pages 10 --detail 5 # 另抽样 5 个品种抓成交笔数
  python volume_collector.py --date 2026-11-30     # 指定日期入库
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

DDL = [
    """
    CREATE TABLE IF NOT EXISTS item_snapshot (
      item_id VARCHAR(32) NOT NULL,
      product VARCHAR(64) NOT NULL,
      price DECIMAL(10,2) DEFAULT NULL,
      gmv_cum DECIMAL(16,2) DEFAULT NULL,
      orders_cum INT DEFAULT NULL,
      quote_date DATE NOT NULL,
      url VARCHAR(255) DEFAULT NULL,
      updated_at DATETIME NOT NULL,
      PRIMARY KEY (item_id),
      KEY idx_snap_date (quote_date),
      KEY idx_snap_product (product)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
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
    """,
]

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
        for ddl in DDL:
            cur.execute(ddl)
    db.commit()


def guess_product(title):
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
            if price and gmv and title and gid:
                out.append({"title": title, "price": price, "gmv": gmv, "id": gid})
        except Exception:
            continue
    return out


def fetch_orders(item_id):
    """详情页「N 成交」-> N（累计成交笔数）；失败返回 None。"""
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
    today = date.fromisoformat(target_date) if isinstance(target_date, str) else target_date

    # 读取已有快照（用于算增量）
    prev = {}
    with db.cursor() as cur:
        cur.execute("SELECT item_id, product, gmv_cum, orders_cum, quote_date FROM item_snapshot")
        for iid, prod, gmv, orders, qd in cur.fetchall():
            prev[iid] = {
                "product": prod,
                "gmv": float(gmv or 0),
                "orders": None if orders is None else int(orders),
                "date": qd,
            }

    agg = {}      # product -> {"dgmv": float, "didx": float, "dorders": int|None, "items": int, "ids": []}
    cards = []
    for page in range(1, pages + 1):
        try:
            html = fetch_list(page)
        except Exception as exc:
            print("第 %d 页失败: %s" % (page, exc))
            break
        page_cards = parse_cards(html)
        if not page_cards:
            print("第 %d 页无商品卡，停止" % page)
            break
        cards.extend(page_cards)
        print("第 %d 页：%d 个商品（累计 %d）" % (page, len(page_cards), len(cards)))
        if page < pages:
            time.sleep(delay)

    # 计算增量
    new_items = same_day = 0
    for c in cards:
        name = guess_product(c["title"])
        if not name:
            continue
        p = prev.get(c["id"])
        if p is None:
            new_items += 1
            d_gmv, d_orders = 0.0, None      # 首次见到，无法知道历史，增量记 0
        elif p["date"] == today:
            same_day += 1
            continue                          # 同一天重复采，不重复计增量
        else:
            d_gmv = c["gmv"] - p["gmv"]
            if d_gmv < 0:                     # 商品换了 SKU 或数据回退
                d_gmv = 0.0
            d_orders = None
        a = agg.setdefault(name, {"dgmv": 0.0, "didx": 0.0, "items": 0, "ids": []})
        a["dgmv"] += d_gmv
        a["didx"] += d_gmv / c["price"]
        a["items"] += 1
        if len(a["ids"]) < 3:
            a["ids"].append(c["id"])

    # 抽样详情页取成交笔数（累计值 -> 增量）
    orders_delta = {}
    if detail_n > 0 and agg:
        top = sorted(agg.items(), key=lambda kv: -kv[1]["dgmv"])[:detail_n]
        print("抽样 %d 个品种取成交笔数…" % len(top))
        for name, a in top:
            total, got = 0, False
            for gid in a["ids"][:1]:
                cum = fetch_orders(gid)
                if cum is None:
                    time.sleep(0.3)
                    continue
                p = prev.get(gid)
                if p and p["orders"] is not None and p["date"] != today:
                    delta = max(0, cum - p["orders"])
                elif p and p["orders"] is not None and p["date"] == today:
                    delta = 0
                else:
                    delta = 0                # 首次见到，只有累计值，不知道当天增量
                total += delta
                got = True
                time.sleep(0.3)
            orders_delta[name] = total if got else None
            print("  %-6s 当日成交增量 %s 笔" % (name, orders_delta[name]))

    # 写快照（覆盖为今日累计值）
    now = datetime.now()
    with db.cursor() as cur:
        for c in cards:
            name = guess_product(c["title"])
            if not name:
                continue
            cur.execute(
                "INSERT INTO item_snapshot(item_id, product, price, gmv_cum, orders_cum, quote_date, url, updated_at) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE product=VALUES(product), price=VALUES(price), "
                "gmv_cum=VALUES(gmv_cum), orders_cum=COALESCE(VALUES(orders_cum), orders_cum), "
                "quote_date=VALUES(quote_date), updated_at=VALUES(updated_at)",
                (c["id"], name, round(c["price"], 2), round(c["gmv"], 2),
                 None, today, DETAIL_URL.format(id=c["id"]), now),
            )
        # 写当日增量
        saved = 0
        for name, a in agg.items():
            if a["dgmv"] <= 0:
                continue
            cur.execute(
                "INSERT INTO market_volume(source, product, quote_date, scope, gmv, volume, orders, items, updated_at) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE gmv=VALUES(gmv), volume=VALUES(volume), "
                "orders=VALUES(orders), items=VALUES(items), updated_at=VALUES(updated_at)",
                ("cnhnb_supply", name, today, "全国",
                 round(a["dgmv"], 2), round(a["didx"], 2),
                 orders_delta.get(name), a["items"], now),
            )
            saved += 1
    db.commit()
    db.close()
    print("[%s] 完成：%d 个商品（首次见到 %d、同日重复跳过 %d）→ 当日增量入库 %d 个品种"
          % (now.strftime("%H:%M:%S"), len(cards), new_items, same_day, saved))
    if new_items and saved == 0:
        print("提示：本次主要是新商品，没有历史快照可比，增量按 0 计；明天起才会有当日增量。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=10)
    ap.add_argument("--detail", type=int, default=0)
    ap.add_argument("--date", default=None, help="指定日期 YYYY-MM-DD，默认今天")
    args = ap.parse_args()
    collect(args.pages, args.detail, args.date or date.today().isoformat())


if __name__ == "__main__":
    main()
