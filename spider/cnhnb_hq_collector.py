# -*- coding: utf-8 -*-
"""惠农网「蔬菜产地行情」采集器（真实、全量、可断点续爬）。

数据来源：https://www.cnhnb.com/hangqing/sczw/  （蔬菜行情频道，375 页 × 15 条）
字段：日期 / 品种 / 产地 / 价格 / 涨跌 / 详情链接
需要 Cookie（网页登录后复制），通过环境变量或本文件常量配置。

用法：
  python cnhnb_hq_collector.py --pages 60 --start 1 --delay 5
  python cnhnb_hq_collector.py --loop --pages 60 --interval 3600
"""
import argparse
import io
import json
import os
import random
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

BASE = "https://www.cnhnb.com/hangqing/sczw/"
CATEGORY_ID = "2003192"   # 蔬菜；0 = 全品类（重庆全品类采集用）
SOURCE = "cnhnb"          # 数据来源标记：cnhnb=全国，cnhnb_cq=重庆
PAGE_URL = "https://www.cnhnb.com/hangqing/cdlist-" + CATEGORY_ID + "-0-%s-0-0-%d/"

# 官方蔬菜品种集合（用于"重庆全品类"采集时过滤出蔬菜）
_VEG_NAMES = set()
try:
    _tree_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "utils", "veg_categories.json")
    if os.path.exists(_tree_path):
        with open(_tree_path, encoding="utf-8") as _f:
            import json as _json
            for _cat, _items in _json.load(_f).items():
                if _cat != "地区":
                    _VEG_NAMES.update(n.strip() for n in _items)
except Exception:
    _VEG_NAMES = set()
VEG_ONLY = False
DEFAULT_COOKIE = os.environ.get("CNHNB_COOKIE", "")
UA = os.environ.get(
    "CNHNB_UA",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0",
)

# 真实浏览器 UA 池（轮换用；设置 CNHNB_UA 时只用指定值）
_UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.6 Safari/605.1.15",
]


def _pick_ua():
    """指定 CNHNB_UA 就固定；否则每次随机挑一个。"""
    if os.environ.get("CNHNB_UA"):
        return UA
    return random.choice(_UA_POOL)


# 复用连接与 cookie，模拟同一个浏览器连续浏览
_SESSION = requests.Session()
_warm = False


def _warmup():
    """首次请求前先访问频道首页，拿到服务端下发的 cookie。"""
    global _warm
    if _warm:
        return
    _warm = True
    try:
        _SESSION.get("https://www.cnhnb.com/hangqing/",
                     headers=build_headers(referer="https://www.cnhnb.com/"),
                     timeout=20)
    except Exception:
        pass
DB = {
    "host": os.environ.get("REALTIME_DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("REALTIME_DB_PORT", 3306)),
    "user": os.environ.get("REALTIME_DB_USER", "root"),
    "password": os.environ.get("REALTIME_DB_PASSWORD", "217291"),
    "database": os.environ.get("REALTIME_DB_NAME", "noveldata"),
    "charset": "utf8mb4",
}

DDL = """
CREATE TABLE IF NOT EXISTS market_quote (
  id BIGINT NOT NULL AUTO_INCREMENT,
  source VARCHAR(32) NOT NULL DEFAULT 'cnhnb',
  product VARCHAR(64) NOT NULL,
  place VARCHAR(128) NOT NULL,
  price DECIMAL(10,2) DEFAULT NULL,
  unit VARCHAR(32) DEFAULT NULL,
  change_text VARCHAR(32) DEFAULT NULL,
  quote_date DATE NOT NULL,
  url VARCHAR(255) DEFAULT NULL,
  first_seen DATETIME NOT NULL,
  last_seen DATETIME NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_quote (source, product, place, quote_date),
  KEY idx_date (quote_date),
  KEY idx_product (product),
  KEY idx_place (place)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def db_conn():
    return pymysql.connect(**DB, autocommit=False)


def ensure(db):
    with db.cursor() as cur:
        cur.execute(DDL)
    db.commit()


def headers():
    """兼容旧调用：返回默认 Referer 下的请求头。"""
    return build_headers()


def build_headers(referer=None):
    """构造接近真实浏览器的请求头（每次调用可轮换 UA）。"""
    cookie = DEFAULT_COOKIE or os.environ.get("CNHNB_COOKIE", "")
    if not cookie:
        cookie_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cnhnb_cookie.txt")
        if os.path.exists(cookie_file):
            with open(cookie_file, encoding="utf-8") as f:
                cookie = f.read().strip()

    ua = _pick_ua()
    h = {
        "user-agent": ua,
        "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                   "image/avif,image/webp,image/apng,*/*;q=0.8"),
        "accept-language": random.choice([
            "zh-CN,zh-Hans;q=0.9", "zh-CN,zh;q=0.9,en;q=0.8",
            "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        ]),
        "accept-encoding": "gzip, deflate, br",
        "cache-control": random.choice(["no-cache", "max-age=0"]),
        "upgrade-insecure-requests": "1",
        "referer": referer or BASE,
        "sec-fetch-dest": "document",
        "sec-fetch-mode": "navigate",
        "sec-fetch-site": "same-origin" if referer else "none",
        "sec-fetch-user": "?1",
        "connection": "keep-alive",
    }
    if "Chrome/" in ua:
        ver = re.search(r"Chrome/(\d+)", ua)
        h["sec-ch-ua"] = ('"Chromium";v="%s", "Not(A:Brand";v="24", "Google Chrome";v="%s"'
                          % (ver.group(1), ver.group(1))) if ver else '"Chromium";v="131"'
        h["sec-ch-ua-mobile"] = "?0"
        h["sec-ch-ua-platform"] = '"Windows"' if "Windows" in ua else '"macOS"'
    if cookie:
        h["cookie"] = cookie
    return h


def _sleep_between(delay, page=None):
    """页间随机停顿：基础 delay ±40%，每 3 页再额外歇一会儿。"""
    base = max(1.0, float(delay))
    wait = base * random.uniform(0.75, 1.45)
    if page and page % 3 == 0:
        wait += random.uniform(6, 14)        # 模拟翻页间“看看别的”
    print("  …等待 %.1fs" % wait)
    time.sleep(wait)


def fetch(page, region="0", retries=4):
    """抓取列表页；遇 429/503 走指数退避，并轮换 UA 重试。"""
    _warmup()
    url = PAGE_URL % (region, page)
    for attempt in range(retries):
        try:
            r = _SESSION.get(url, headers=build_headers(referer=BASE), timeout=25)
            r.encoding = "utf-8"
            if r.status_code == 200 and "请验证" not in r.text:
                return r.text
            if r.status_code in (429, 503):
                retry_after = r.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else 0
                except ValueError:
                    wait = 0
                if wait <= 0:
                    wait = (25 * (attempt + 1)) + random.uniform(5, 20)
                print("  第 %d 页返回 %d（限流），%.0fs 后重试…" % (page, r.status_code, wait))
            else:
                wait = 10 + attempt * 12 + random.uniform(2, 8)
                print("  第 %d 页返回 %d，%.0fs 后重试…" % (page, r.status_code, wait))
        except Exception as exc:
            wait = 12 + attempt * 15 + random.uniform(2, 8)
            print("  第 %d 页请求异常: %s（%.0fs 后重试）" % (page, str(exc)[:70], wait))
        time.sleep(wait)
    return None


def fetch_detail(url, retries=2):
    """抓商品/行情详情页；失败返回 None，不影响主流程。"""
    for attempt in range(retries):
        try:
            r = _SESSION.get(url, headers=build_headers(referer=BASE), timeout=25)
            r.encoding = "utf-8"
            if r.status_code == 200 and len(r.text) > 2000:
                return r.text
            print("  详情页返回 %d：%s" % (r.status_code, url))
        except Exception as exc:
            print("  详情页请求异常：%s" % exc)
        time.sleep(random.uniform(6, 12) + attempt * 6)
    return None


def parse_detail_price(html):
    """从详情页解析价格。

    依次尝试：行情页“当日均价” → 商品页 JSON-LD(offers.price) → 正文“元/斤”。
    返回 (price, unit)，解析不到返回 (None, None)。
    """
    if not html:
        return None, None
    e = etree.HTML(html)

    # 1) 行情详情页：div.trending-data 里的“当日均价”
    for b in e.xpath('//div[contains(@class,"trending-data")]'):
        text = "".join(b.itertext()).strip()
        if "当日均价" not in text:
            continue
        m = re.search(r"(\d+(?:\.\d+)?)", text)
        u = re.search(r"元\s*/\s*(\S+)", text)
        if m:
            return float(m.group(1)), ("元/" + u.group(1) if u else None)

    # 2) 商品详情页：JSON-LD 的 Product.offers.price
    for s in e.xpath('//script[@type="application/ld+json"]'):
        raw = "".join(s.itertext()).strip()
        try:
            data = json.loads(raw)
        except Exception:
            continue
        if data.get("@type") != "Product":
            continue
        price = (data.get("offers") or {}).get("price")
        if not price:
            continue
        try:
            price = float(price)
        except Exception:
            continue
        blob = raw + " " + (data.get("description") or "")
        u = re.search(r"元\s*/\s*([^\s,，。]+)", blob)
        return price, ("元/" + u.group(1) if u else None)

    # 3) 兜底：正文里的“数字 元/单位”
    text = "".join(e.xpath("//body//text()"))
    m = re.search(r"(\d+(?:\.\d+)?)\s*元\s*/\s*([^\s,，。]+)", text)
    if m:
        return float(m.group(1)), "元/" + m.group(2)
    return None, None


def parse_page(html, page):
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

        date_text = txt('.//span[contains(@class,"time")]')
        product = txt('.//span[contains(@class,"product")]')
        place = txt('.//span[contains(@class,"place")]')
        price_text = txt('.//span[contains(@class,"price")]')
        change = txt('.//span[contains(@class,"lifting")]')
        href = (it.xpath(".//a/@href") or [""])[0]
        if not product or not place:
            continue
        m = re.search(r"(\d+(?:\.\d+)?)", price_text)
        price = float(m.group(1)) if m else None
        u = re.search(r"元\s*/\s*(\S+)", price_text)
        unit = "元/" + u.group(1) if u else None
        rows.append({
            "product": product, "place": place, "price": price, "unit": unit,
            "change": change or "-", "date": date_text,
            "url": "https://www.cnhnb.com" + href if href else None,
        })
    return rows


def save(db, rows):
    now = datetime.now()
    inserted = updated = 0
    with db.cursor() as cur:
        for row in rows:
            if VEG_ONLY and row["product"] not in _VEG_NAMES:
                continue
            try:
                qdate = datetime.strptime(row["date"], "%Y-%m-%d").date()
            except Exception:
                qdate = now.date()
            cur.execute(
                "SELECT id FROM market_quote WHERE source=%s AND product=%s AND place=%s AND quote_date=%s",
                (SOURCE, row["product"], row["place"], qdate),
            )
            found = cur.fetchone()
            if found:
                cur.execute(
                    "UPDATE market_quote SET price=%s, unit=%s, change_text=%s, url=%s, last_seen=%s WHERE id=%s",
                    (row["price"], row["unit"], row["change"], row["url"], now, found[0]),
                )
                updated += 1
            else:
                cur.execute(
                    "INSERT INTO market_quote(source,product,place,price,unit,change_text,quote_date,url,"
                    "first_seen,last_seen) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (SOURCE, row["product"], row["place"], row["price"], row["unit"],
                     row["change"], qdate, row["url"], now, now),
                )
                inserted += 1
    db.commit()
    return inserted, updated


def run(db, start, pages, delay, region="0"):
    total = 0
    for page in range(start, start + pages):
        html = fetch(page, region)
        if html is None:
            print("第 %d 页连续失败，停止本轮（可稍后续爬）" % page)
            break
        rows = parse_page(html, page)
        if not rows:
            print("第 %d 页没有数据，可能已到末页" % page)
            break
        # 列表页价格缺失时，用详情页兜底（最多 10 条，避免拖慢整轮）
        missing = [r for r in rows if r["price"] is None and r.get("url")]
        for row in missing[:10]:
            url = row["url"]
            if url.startswith("/"):
                url = "https://www.cnhnb.com" + url
            price, unit = parse_detail_price(fetch_detail(url))
            if price is not None:
                row["price"], row["unit"] = price, unit
                print("  详情页兜底：%s %.2f %s" % (row["product"], price, unit or ""))
        ins, upd = save(db, rows)
        total += len(rows)
        print("第 %d 页：解析 %d 条（新增 %d / 更新 %d）" % (page, len(rows), ins, upd))
        _sleep_between(delay, page)
    print("[%s] 本轮完成，共 %d 条" % (datetime.now().strftime("%H:%M:%S"), total))
    return total


def main():
    global SOURCE, CATEGORY_ID, PAGE_URL, VEG_ONLY
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="0", help="地区编码，0=全国，45084=重庆")
    ap.add_argument("--source", default="cnhnb", help="来源标记：cnhnb=全国，cnhnb_cq=重庆")
    ap.add_argument("--category", default="2003192", help="品类编码，0=全品类")
    ap.add_argument("--veg-only", action="store_true", help="只保留官方分类树里的蔬菜")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--pages", type=int, default=60)
    ap.add_argument("--delay", type=float, default=5)
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=3600)
    ap.add_argument("--detail-check", default="", help="只解析一个详情页 URL，打印价格后退出")
    args = ap.parse_args()
    SOURCE = args.source
    CATEGORY_ID = args.category
    PAGE_URL = "https://www.cnhnb.com/hangqing/cdlist-" + CATEGORY_ID + "-0-%s-0-0-%d/"
    VEG_ONLY = args.veg_only

    if args.detail_check:
        price, unit = parse_detail_price(fetch_detail(args.detail_check))
        if price is None:
            print("未解析到价格：%s" % args.detail_check)
        else:
            print("详情页解析：%.2f %s  <- %s" % (price, unit or "", args.detail_check))
        return

    db = db_conn()
    ensure(db)
    if args.loop:
        while True:
            run(db, args.start, args.pages, args.delay, args.region)
            time.sleep(args.interval)
    else:
        run(db, args.start, args.pages, args.delay, args.region)
    db.close()


if __name__ == "__main__":
    main()
