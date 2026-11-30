# -*- coding: utf-8 -*-
"""
惠农网蔬菜供应「实时采集器」。

特点：
  * 真实数据：直接抓取 https://www.cnhnb.com/p/sczw-0-0-0-0-{page}/ 当前在售的蔬菜供应信息；
  * 实时：默认每 120 秒采集一轮（可调），每轮抓取前 N 页（默认 3 页 ≈ 60 条）；
  * 幂等：按 (source, item_id) 去重，同一商品只保留最新价格，价格变化写入历史表；
  * 可观测：每轮写入一条 realtime_stat 统计（条数/均价/新增），供前端画趋势。

用法：
  python realtime_collector.py                 # 循环采集，默认 120 秒一轮
  python realtime_collector.py --interval 60   # 60 秒一轮
  python realtime_collector.py --pages 5       # 每轮抓 5 页
  python realtime_collector.py --once          # 只采一轮（用于测试）

表结构（自动创建，库 noveldata）：
  realtime_quote  当前在售报价（一条商品一行，价格随采集更新）
  realtime_price  价格变动历史（价格变化时追加）
  realtime_stat   每轮采集统计
"""
import argparse
import io
import os
import random
import re
import sys
import time
from datetime import datetime

import pymysql
import requests
from lxml import etree

# Windows 控制台 GBK 下避免 print 崩溃
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

BASE_URL = "https://www.cnhnb.com/p/sczw-0-0-0-0-{page}/"
HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "accept-language": "zh-CN,zh;q=0.9",
    "referer": "https://www.cnhnb.com/",
}

DB_CONFIG = {
    "host": os.environ.get("REALTIME_DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("REALTIME_DB_PORT", 3306)),
    "user": os.environ.get("REALTIME_DB_USER", "root"),
    "password": os.environ.get("REALTIME_DB_PASSWORD", "217291"),
    "database": os.environ.get("REALTIME_DB_NAME", "noveldata"),
    "charset": "utf8mb4",
}

DDL = [
    """
    CREATE TABLE IF NOT EXISTS realtime_quote (
      id BIGINT NOT NULL AUTO_INCREMENT,
      source VARCHAR(32) NOT NULL DEFAULT 'cnhnb',
      item_id VARCHAR(64) NOT NULL,
      title VARCHAR(255) NOT NULL,
      price DECIMAL(10,2) DEFAULT NULL,
      unit VARCHAR(32) DEFAULT NULL,
      turnover VARCHAR(64) DEFAULT NULL,
      shop VARCHAR(128) DEFAULT NULL,
      region VARCHAR(64) DEFAULT NULL,
      url VARCHAR(255) DEFAULT NULL,
      img VARCHAR(512) DEFAULT NULL,
      page_no INT DEFAULT NULL,
      first_seen DATETIME NOT NULL,
      last_seen DATETIME NOT NULL,
      price_changes INT NOT NULL DEFAULT 0,
      PRIMARY KEY (id),
      UNIQUE KEY uk_source_item (source, item_id),
      KEY idx_last_seen (last_seen),
      KEY idx_price (price)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS realtime_price (
      id BIGINT NOT NULL AUTO_INCREMENT,
      item_id VARCHAR(64) NOT NULL,
      title VARCHAR(255) DEFAULT NULL,
      old_price DECIMAL(10,2) DEFAULT NULL,
      new_price DECIMAL(10,2) DEFAULT NULL,
      changed_at DATETIME NOT NULL,
      PRIMARY KEY (id),
      KEY idx_item (item_id),
      KEY idx_changed (changed_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS realtime_stat (
      id BIGINT NOT NULL AUTO_INCREMENT,
      collected_at DATETIME NOT NULL,
      pages INT NOT NULL DEFAULT 0,
      parsed INT NOT NULL DEFAULT 0,
      inserted INT NOT NULL DEFAULT 0,
      updated INT NOT NULL DEFAULT 0,
      price_changed INT NOT NULL DEFAULT 0,
      avg_price DECIMAL(10,2) DEFAULT NULL,
      min_price DECIMAL(10,2) DEFAULT NULL,
      max_price DECIMAL(10,2) DEFAULT NULL,
      cost_ms INT NOT NULL DEFAULT 0,
      PRIMARY KEY (id),
      KEY idx_collected (collected_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
]


def get_conn():
    return pymysql.connect(**DB_CONFIG, autocommit=False)


def ensure_tables(conn):
    with conn.cursor() as cur:
        for sql in DDL:
            cur.execute(sql)
    conn.commit()


def text_of(node, path, default=""):
    found = node.xpath(path)
    if not found:
        return default
    value = found[0]
    if isinstance(value, str):
        return value.strip()
    return "".join(value.itertext()).strip()


def parse_price(price_text):
    m = re.search(r"(\d+(?:\.\d+)?)", price_text or "")
    return float(m.group(1)) if m else None


def parse_unit(price_node):
    """从 .shops-price 的文本里取单位，如 元/斤、元/公斤。"""
    if price_node is None:
        return None
    raw = "".join(price_node.itertext())
    m = re.search(r"(元\s*/\s*[^\s<>]+)", raw)
    if m:
        return m.group(1).replace(" ", "")
    return None


def parse_page(page_no):
    url = BASE_URL.format(page=page_no)
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    tree = etree.HTML(resp.text)
    items = tree.xpath('//div[@class="supply-item"]')
    rows = []
    for item in items:
        href = text_of(item, './/a[@class="com-bg"]/@href')
        if not href:
            continue
        item_id = href.rstrip("/").split("/")[-1]
        title = text_of(item, './/div[@class="title"]/h2')
        if not title:
            continue
        price_node = item.xpath('.//div[@class="shops-price"]')
        price = parse_price(text_of(item, './/div[@class="shops-price"]/span[1]'))
        unit = parse_unit(price_node[0] if price_node else None)
        rows.append({
            "item_id": item_id,
            "title": title,
            "price": price,
            "unit": unit,
            "turnover": text_of(item, './/div[@class="turnover"]') or None,
            "shop": text_of(item, './/a[@class="l-shop-btm"]') or None,
            "region": text_of(item, './/div[@class="r-shop-btm"]') or None,
            "url": "https://www.cnhnb.com" + href,
            "img": text_of(item, './/div[@class="shop-image"]//img/@src') or None,
            "page_no": page_no,
        })
    return rows


def collect_once(pages, conn):
    started = time.time()
    now = datetime.now()
    all_rows = []
    for page_no in range(1, pages + 1):
        try:
            rows = parse_page(page_no)
            all_rows.extend(rows)
            print("  第 %d 页解析 %d 条" % (page_no, len(rows)))
        except Exception as exc:
            print("  第 %d 页失败: %s" % (page_no, exc))
        time.sleep(random.uniform(1.0, 2.0))  # 控制频率，避免给站点压力

    inserted = updated = price_changed = 0
    prices = []
    with conn.cursor() as cur:
        for row in all_rows:
            # 统计口径统一为「元/斤」，避免斤/箱/袋混算均价
            if row["price"] is not None and row["unit"] and "斤" in row["unit"]:
                prices.append(row["price"])
            cur.execute(
                "SELECT id, price FROM realtime_quote WHERE source=%s AND item_id=%s",
                ("cnhnb", row["item_id"]),
            )
            found = cur.fetchone()
            if found:
                old_price = found[1]
                change = 0
                if old_price is not None and row["price"] is not None and float(old_price) != row["price"]:
                    change = 1
                    price_changed += 1
                    cur.execute(
                        "INSERT INTO realtime_price(item_id,title,old_price,new_price,changed_at) VALUES(%s,%s,%s,%s,%s)",
                        (row["item_id"], row["title"], old_price, row["price"], now),
                    )
                cur.execute(
                    """UPDATE realtime_quote
                       SET title=%s, price=%s, unit=%s, turnover=%s, shop=%s, region=%s,
                           url=%s, img=%s, page_no=%s, last_seen=%s, price_changes=price_changes+%s
                       WHERE id=%s""",
                    (row["title"], row["price"], row["unit"], row["turnover"], row["shop"],
                     row["region"], row["url"], row["img"], row["page_no"], now, change, found[0]),
                )
                updated += 1
            else:
                cur.execute(
                    """INSERT INTO realtime_quote
                       (source,item_id,title,price,unit,turnover,shop,region,url,img,page_no,
                        first_seen,last_seen,price_changes)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0)""",
                    ("cnhnb", row["item_id"], row["title"], row["price"], row["unit"],
                     row["turnover"], row["shop"], row["region"], row["url"], row["img"],
                     row["page_no"], now, now),
                )
                inserted += 1
        cost_ms = int((time.time() - started) * 1000)
        cur.execute(
            """INSERT INTO realtime_stat
               (collected_at,pages,parsed,inserted,updated,price_changed,avg_price,min_price,max_price,cost_ms)
               VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (now, pages, len(all_rows), inserted, updated, price_changed,
             round(sum(prices) / len(prices), 2) if prices else None,
             min(prices) if prices else None, max(prices) if prices else None, cost_ms),
        )
    conn.commit()

    print("[%s] 本轮完成：解析 %d，新增 %d，更新 %d，价格变化 %d，均价 %s，耗时 %.1fs"
          % (now.strftime("%H:%M:%S"), len(all_rows), inserted, updated, price_changed,
             ("%.2f" % (sum(prices) / len(prices))) if prices else "-", cost_ms / 1000.0))
    return len(all_rows)


def main():
    parser = argparse.ArgumentParser(description="惠农网蔬菜供应实时采集器")
    parser.add_argument("--pages", type=int, default=3, help="每轮抓取页数，默认 3")
    parser.add_argument("--interval", type=int, default=120, help="循环间隔秒数，默认 120")
    parser.add_argument("--once", action="store_true", help="只采集一轮")
    args = parser.parse_args()

    conn = get_conn()
    ensure_tables(conn)
    print("实时采集启动：每 %d 秒一轮，每轮 %d 页，数据库 %s@%s"
          % (args.interval, args.pages, DB_CONFIG["database"], DB_CONFIG["host"]))

    if args.once:
        collect_once(args.pages, conn)
        conn.close()
        return

    try:
        while True:
            try:
                collect_once(args.pages, conn)
            except Exception as exc:
                print("采集异常（下一轮重试）: %s" % exc)
                try:
                    conn.ping(reconnect=True)
                except Exception:
                    conn = get_conn()
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("已停止")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
