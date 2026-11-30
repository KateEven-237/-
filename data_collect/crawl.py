# -*- coding: utf-8 -*-
"""
知耘智农 · 蔬菜数据采集
原则：只保存页面上真实存在的数据，逐条带来源 URL 与原始快照，不做插值/推算。

用法：
    python data_collect/crawl.py all
    python data_collect/crawl.py shuangfu
    python data_collect/crawl.py nyncw
"""
import argparse
import csv
import hashlib
import json
import os
import re
import time
from datetime import datetime

import requests
from lxml import etree

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
RAW_DIR = os.path.join(BASE_DIR, "raw")
OUT_DIR = os.path.join(BASE_DIR, "output")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
SLEEP = 0.6

SHUANGFU_BASE = "https://www.sfgjnm.com/information/mrhq/sc/"
NYNCW_LIST = "https://nyncw.cq.gov.cn/wsdw/nyjstg/jcxx/scjce/"


def session():
    s = requests.Session()
    s.trust_env = False
    return s


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_dir(path):
    if not os.path.isdir(path):
        os.makedirs(path)


def rel(path):
    return os.path.relpath(path, ROOT_DIR).replace("\\", "/")


def fetch(s, url, timeout=25):
    r = s.get(url, timeout=timeout, headers=HEADERS)
    r.encoding = r.apparent_encoding or "utf-8"
    return r


def save_html(path, html):
    ensure_dir(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


def text_of(node):
    return re.sub(r"\s+", "", "".join(node.xpath(".//text()")))


# ---------------------------------------------------------------- 双福每日行情
def parse_shuangfu(html):
    tree = etree.HTML(html)
    rows = []
    for li in tree.xpath("//li[.//p[@class='p1']]"):
        ps = {"".join(p.get("class").split()): text_of(p) for p in li.xpath("./p")}
        name = ps.get("p1", "")
        if not name or name == "品名":
            continue
        rows.append({
            "name": name,
            "minPrice": ps.get("p2", ""),
            "maxPrice": ps.get("p4", ""),
            "unit": ps.get("p6", ""),
            "quoteDate": ps.get("p7", ""),
        })
    return rows


def crawl_shuangfu():
    s = session()
    stamp = datetime.now().strftime("%Y%m%d")
    raw_dir = os.path.join(RAW_DIR, "shuangfu", stamp)
    records, pages = [], []
    miss_streak = 0
    for idx in range(1, 15):
        page = "index.html" if idx == 1 else "index_%d.html" % idx
        url = SHUANGFU_BASE + page
        try:
            r = fetch(s, url)
        except Exception as e:
            print("[双福] 请求失败", url, e)
            miss_streak += 1
            if miss_streak >= 2:
                break
            continue
        if r.status_code != 200:
            print("[双福] HTTP", r.status_code, url)
            miss_streak += 1
            if miss_streak >= 2:
                break
            continue
        rows = parse_shuangfu(r.text)
        if not rows:
            miss_streak += 1
            if miss_streak >= 2:
                break
            continue
        miss_streak = 0
        fname = ("index.html" if idx == 1 else "index_%d.html" % idx)
        save_html(os.path.join(raw_dir, fname), r.text)
        pages.append({
            "page": idx, "url": url, "file": rel(os.path.join(raw_dir, fname)),
            "rows": len(rows), "sha256": hashlib.sha256(r.text.encode("utf-8")).hexdigest()[:16],
            "fetchedAt": now_str(),
        })
        for row in rows:
            row["sourceUrl"] = url
            row["fetchedAt"] = now_str()
            records.append(row)
        print("[双福] 第%d页 %d 条 %s" % (idx, len(rows), sorted({x["quoteDate"] for x in rows})))
        time.sleep(SLEEP)

    # 校验 + 去重
    valid, invalid, seen, duplicates = [], [], set(), 0
    for row in records:
        key = (row["name"], row["quoteDate"], row["unit"])
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        try:
            mn, mx = float(row["minPrice"]), float(row["maxPrice"])
            if mn <= 0 or mx <= 0 or mn > mx or not re.match(r"^\d{4}-\d{2}-\d{2}$", row["quoteDate"]):
                invalid.append(row)
                continue
            row["minPrice"], row["maxPrice"] = mn, mx
            valid.append(row)
        except (TypeError, ValueError):
            invalid.append(row)

    valid.sort(key=lambda x: (x["quoteDate"], x["name"]))
    out = os.path.join(OUT_DIR, "shuangfu_daily_prices.csv")
    ensure_dir(OUT_DIR)
    cols = ["name", "minPrice", "maxPrice", "unit", "quoteDate", "sourceUrl", "fetchedAt"]
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(valid)

    print("[双福] 有效 %d 条，重复 %d 条，异常 %d 条" % (len(valid), duplicates, len(invalid)))
    return {
        "valid": len(valid), "duplicates": duplicates, "invalid": len(invalid),
        "pages": pages,
        "dates": sorted({x["quoteDate"] for x in valid}),
    }


# ---------------------------------------------------------------- 农业农村委市场监测
def parse_nyncw_list(html):
    tree = etree.HTML(html)
    items = []
    for a in tree.xpath("//a[contains(@href,'/t20')]"):
        title = re.sub(r"\s+", "", "".join(a.xpath(".//text()")))
        href = a.get("href") or ""
        if not title or len(title) < 8:
            continue
        if ("蔬菜" in title) or ("农产品及农资价格周报" in title):
            items.append({"title": title, "href": href})
    return items


def extract_prices(text):
    found = {}
    for m in re.finditer(r"(产地|批发|零售)(?:市场)?(?:均价|价格)为?\s*([0-9]+(?:\.[0-9]+)?)\s*元", text):
        key = {"产地": "produceAvgPrice", "批发": "wholesaleAvgPrice", "零售": "retailAvgPrice"}[m.group(1)]
        if key not in found:
            found[key] = float(m.group(2))
            start = max(0, text.rfind("。", 0, m.start()) + 1)
            end = text.find("。", m.end())
            found.setdefault("evidenceText", text[start:end if end != -1 else m.end() + 40][:200])
    return found


def extract_veg_prices(text):
    """只从“蔬菜”段落提取，避免误取水果/生猪等其它章节的均价。"""
    start = -1
    for anchor in ("蔬菜产地", "蔬菜主要品种", "蔬菜产地价"):
        i = text.find(anchor)
        if i != -1:
            start = i if start == -1 else min(start, i)
    if start == -1:
        return {}
    seg = text[start:start + 2500]
    cut = re.search(r"(四、|五、|水果主要品种|水果产地)", seg[200:])
    if cut:
        seg = seg[:200 + cut.start()]
    found = {}
    for m in re.finditer(r"(产地|批发|零售)(?:市场)?(?:均价|价格)为?\s*([0-9]+(?:\.[0-9]+)?)\s*元", seg):
        key = {"产地": "produceAvgPrice", "批发": "wholesaleAvgPrice", "零售": "retailAvgPrice"}[m.group(1)]
        if key in found:
            continue
        found[key] = float(m.group(2))
        s = max(0, seg.rfind("。", 0, m.start()) + 1)
        e = seg.find("。", m.end())
        found.setdefault("evidenceText", seg[s:e if e != -1 else m.end() + 40][:200])
    return found


def veg_flag(p):
    if not (p.get("produceAvgPrice") or p.get("wholesaleAvgPrice") or p.get("retailAvgPrice")):
        return "未提取到价格"
    if not (p.get("produceAvgPrice") and p.get("wholesaleAvgPrice") and p.get("retailAvgPrice")):
        return "缺项"
    pr, wh = p["produceAvgPrice"], p["wholesaleAvgPrice"]
    if wh < pr:
        return "批发低于产地"
    if pr / wh > 3:
        return "产地口径可疑"
    return ""


def crawl_nyncw(max_index=12):
    s = session()
    stamp = datetime.now().strftime("%Y%m%d")
    raw_dir = os.path.join(RAW_DIR, "nyncw", stamp)
    seen_urls, articles, list_pages = set(), [], []
    for idx in range(0, max_index + 1):
        page = "index.html" if idx == 0 else "index_%d.html" % idx
        url = NYNCW_LIST + page
        try:
            r = fetch(s, url)
        except Exception as e:
            print("[农委] 列表失败", url, e)
            break
        if r.status_code != 200:
            print("[农委] 列表 HTTP", r.status_code, url)
            break
        save_html(os.path.join(raw_dir, "list_%d.html" % idx), r.text)
        items = parse_nyncw_list(r.text)
        list_pages.append({"page": idx, "url": url, "items": len(items), "fetchedAt": now_str()})
        new = 0
        for it in items:
            href = it["href"]
            full = href if href.startswith("http") else NYNCW_LIST + href.lstrip("./")
            if full in seen_urls:
                continue
            seen_urls.add(full)
            new += 1
            try:
                ar = fetch(s, full)
                if ar.status_code != 200:
                    continue
                m_slug = re.search(r"(t\d{8}_\d+)", full)
                slug = m_slug.group(1) if m_slug else hashlib.md5(full.encode()).hexdigest()[:10]
                fname = slug + ".html"
                save_html(os.path.join(raw_dir, fname), ar.text)
                tree = etree.HTML(ar.text)
                body = re.sub(r"\s+", " ", "".join(tree.xpath("//div[contains(@class,'TRS_Editor')]//text()")))
                if not body:
                    body = re.sub(r"\s+", " ", "".join(tree.xpath("//body//text()")))
                prices = extract_prices(body)
                mdate = re.search(r"/t(20\d{6})_", full)
                articles.append({
                    "title": it["title"],
                    "publishDate": mdate.group(1) if mdate else "",
                    "url": full,
                    "localFile": rel(os.path.join(raw_dir, fname)),
                    "produceAvgPrice": prices.get("produceAvgPrice", ""),
                    "wholesaleAvgPrice": prices.get("wholesaleAvgPrice", ""),
                    "retailAvgPrice": prices.get("retailAvgPrice", ""),
                    "evidenceText": prices.get("evidenceText", ""),
                    "fetchedAt": now_str(),
                })
                print("[农委] %s | 产地=%s 批发=%s 零售=%s" % (
                    it["title"][:26], prices.get("produceAvgPrice", "-"),
                    prices.get("wholesaleAvgPrice", "-"), prices.get("retailAvgPrice", "-")))
            except Exception as e:
                print("[农委] 文章失败", full, str(e)[:60])
            time.sleep(SLEEP)
        print("[农委] 列表第%d页，新增链接 %d" % (idx, new))
        time.sleep(SLEEP)
        if new == 0:
            break

    out = os.path.join(OUT_DIR, "nyncw_veg_reports.csv")
    ensure_dir(OUT_DIR)
    cols = ["title", "publishDate", "produceAvgPrice", "wholesaleAvgPrice", "retailAvgPrice",
            "url", "localFile", "evidenceText", "fetchedAt"]
    articles.sort(key=lambda x: x["publishDate"], reverse=True)
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(articles)
    with_price = sum(1 for a in articles if a["produceAvgPrice"] or a["wholesaleAvgPrice"] or a["retailAvgPrice"])
    print("[农委] 报告 %d 篇，含均价 %d 篇" % (len(articles), with_price))
    return {"reports": len(articles), "withPrices": with_price, "listPages": list_pages, "articles": articles}


# ---------------------------------------------------------------- 农业农村委价格周报（产地/批发/零售）
WEEKLY_LIST = "https://nyncw.cq.gov.cn/xxgk_161/sczx/"


def parse_weekly_list(html):
    tree = etree.HTML(html)
    items = []
    for a in tree.xpath("//a[contains(@href,'/t20')]"):
        title = re.sub(r"\s+", "", "".join(a.xpath(".//text()")))
        if "农产品及农资价格周报" in title:
            items.append({"title": title, "href": a.get("href") or ""})
    return items


def crawl_weekly(max_index=45):
    s = session()
    stamp = datetime.now().strftime("%Y%m%d")
    raw_dir = os.path.join(RAW_DIR, "nyncw_weekly", stamp)
    seen_urls, articles, list_pages = set(), [], []
    for idx in range(0, max_index + 1):
        page = "index.html" if idx == 0 else "index_%d.html" % idx
        url = WEEKLY_LIST + page
        try:
            r = fetch(s, url)
        except Exception as e:
            print("[周报] 列表失败", url, type(e).__name__)
            break
        if r.status_code != 200:
            print("[周报] 列表 HTTP", r.status_code, "，停止翻页")
            break
        save_html(os.path.join(raw_dir, "list_%d.html" % idx), r.text)
        items = parse_weekly_list(r.text)
        list_pages.append({"page": idx, "url": url, "items": len(items), "fetchedAt": now_str()})
        new = 0
        for it in items:
            href = it["href"]
            full = href if href.startswith("http") else WEEKLY_LIST + href.lstrip("./")
            if full in seen_urls:
                continue
            seen_urls.add(full)
            new += 1
            try:
                ar = fetch(s, full)
                if ar.status_code != 200:
                    continue
                m_slug = re.search(r"(t\d{8}_\d+)", full)
                fname = (m_slug.group(1) if m_slug else hashlib.md5(full.encode()).hexdigest()[:10]) + ".html"
                save_html(os.path.join(raw_dir, fname), ar.text)
                tree = etree.HTML(ar.text)
                body = re.sub(r"\s+", " ", "".join(tree.xpath("//div[contains(@class,'TRS_Editor')]//text()")))
                if not body:
                    body = re.sub(r"\s+", " ", "".join(tree.xpath("//body//text()")))
                prices = extract_veg_prices(body)
                mdate = re.search(r"/t(20\d{6})_", full)
                mweek = re.search(r"第(\d+)期", it["title"])
                articles.append({
                    "title": it["title"],
                    "weekNo": int(mweek.group(1)) if mweek else "",
                    "publishDate": mdate.group(1) if mdate else "",
                    "produceAvgPrice": prices.get("produceAvgPrice", ""),
                    "wholesaleAvgPrice": prices.get("wholesaleAvgPrice", ""),
                    "retailAvgPrice": prices.get("retailAvgPrice", ""),
                    "qualityFlag": veg_flag(prices),
                    "url": full,
                    "localFile": rel(os.path.join(raw_dir, fname)),
                    "evidenceText": prices.get("evidenceText", ""),
                    "fetchedAt": now_str(),
                })
            except Exception as e:
                print("[周报] 文章失败", full, str(e)[:60])
            time.sleep(SLEEP)
        print("[周报] 列表第%d页，新增 %d 篇" % (idx, new))
        time.sleep(SLEEP)
        if new == 0:
            break

    out = os.path.join(OUT_DIR, "nyncw_weekly_veg_prices.csv")
    ensure_dir(OUT_DIR)
    cols = ["title", "weekNo", "publishDate", "produceAvgPrice", "wholesaleAvgPrice",
            "retailAvgPrice", "qualityFlag", "url", "localFile", "evidenceText", "fetchedAt"]
    articles.sort(key=lambda x: x["publishDate"], reverse=True)
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(articles)
    filled = sum(1 for a in articles if a["produceAvgPrice"] and a["wholesaleAvgPrice"] and a["retailAvgPrice"])
    print("[周报] 共 %d 篇，三项均价齐全 %d 篇" % (len(articles), filled))
    return {"reports": len(articles), "filled": filled, "listPages": list_pages,
            "dates": sorted({a["publishDate"] for a in articles if a["publishDate"]})}


def reparse_weekly():
    """基于已保存的原始 HTML 重新提取，不重新抓取。"""
    path = os.path.join(OUT_DIR, "nyncw_weekly_veg_prices.csv")
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    changed = 0
    for r in rows:
        local = os.path.join(ROOT_DIR, r["localFile"])
        try:
            with open(local, encoding="utf-8", errors="ignore") as fh:
                html = fh.read()
        except Exception:
            continue
        tree = etree.HTML(html)
        body = re.sub(r"\s+", " ", "".join(tree.xpath("//div[contains(@class,'TRS_Editor')]//text()")))
        if not body:
            body = re.sub(r"\s+", " ", "".join(tree.xpath("//body//text()")))
        prices = extract_veg_prices(body)
        new = {k: prices.get(k, "") for k in ("produceAvgPrice", "wholesaleAvgPrice", "retailAvgPrice")}
        if any(str(r[k]) != str(new[k]) for k in new):
            changed += 1
        r.update(new)
        r["qualityFlag"] = veg_flag(prices)
        r["evidenceText"] = prices.get("evidenceText", "")
    cols = ["title", "weekNo", "publishDate", "produceAvgPrice", "wholesaleAvgPrice",
            "retailAvgPrice", "qualityFlag", "url", "localFile", "evidenceText", "fetchedAt"]
    rows.sort(key=lambda x: x["publishDate"], reverse=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    flags = {}
    for r in rows:
        flags[r["qualityFlag"] or "正常"] = flags.get(r["qualityFlag"] or "正常", 0) + 1
    print("[重解析] %d 篇，字段变化 %d 篇，标记统计 %s" % (len(rows), changed, flags))


def write_quality(sf, ny, wk):
    rows = [
        ["采集项", "指标", "数值", "说明"],
        ["双福官网", "有效记录数", sf["valid"], "按(品种,日期,单位)去重后"],
        ["双福官网", "重复记录数", sf["duplicates"], "已剔除"],
        ["双福官网", "异常记录数", sf["invalid"], "价格非数字/最低>最高"],
        ["双福官网", "覆盖日期", ";".join(sf["dates"]), "官网仅保留少量快照日期"],
        ["双福官网", "抓取页数", len(sf["pages"]), "每页约21条"],
        ["农业农村委", "报告篇数", ny["reports"], "市场监测栏目内蔬菜相关"],
        ["农业农村委", "含均价报告数", ny["withPrices"], "可从正文提取产地均价"],
        ["农委周报", "周报篇数", wk["reports"], "农产品及农资价格周报"],
        ["农委周报", "三项均价齐全", wk["filled"], "产地/批发/零售均可提取"],
        ["农委周报", "覆盖日期", "%s ~ %s" % (wk["dates"][0], wk["dates"][-1]) if wk["dates"] else "", "按发布日期"],
        ["说明", "数据来源", "官方公开页面", "原始HTML已保存至 raw/"],
        ["说明", "缺失处理", "不做填充/推算", "缺失即留空"],
    ]
    path = os.path.join(OUT_DIR, "data_quality.csv")
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=["all", "shuangfu", "nyncw", "weekly", "reparse"])
    parser.add_argument("--max-index", type=int, default=12)
    parser.add_argument("--max-weekly-index", type=int, default=45)
    args = parser.parse_args()

    if args.target == "reparse":
        reparse_weekly()
        return

    sf = crawl_shuangfu() if args.target in ("all", "shuangfu") else {"valid": 0, "duplicates": 0, "invalid": 0, "pages": [], "dates": []}
    ny = crawl_nyncw(args.max_index) if args.target in ("all", "nyncw") else {"reports": 0, "withPrices": 0, "listPages": []}
    wk = crawl_weekly(args.max_weekly_index) if args.target in ("all", "weekly") else {"reports": 0, "filled": 0, "listPages": [], "dates": []}

    ensure_dir(OUT_DIR)
    with open(os.path.join(OUT_DIR, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump({
            "generatedAt": now_str(),
            "sources": [
                {"name": "重庆双福农产品批发市场·每日行情", "url": SHUANGFU_BASE,
                 "robots": "robots.txt 未禁止 /information/ 路径", "policy": "0.6s/请求，保留原始快照"},
                {"name": "重庆市农业农村委员会·市场监测", "url": NYNCW_LIST,
                 "robots": "站点无 robots.txt，低频采集", "policy": "0.6s/请求，保留原始快照"},
                {"name": "重庆市农业农村委员会·农产品及农资价格周报", "url": WEEKLY_LIST,
                 "robots": "站点无 robots.txt，低频采集", "policy": "0.6s/请求，保留原始快照"},
            ],
            "shuangfu": sf,
            "nyncw": {"reports": ny["reports"], "withPrices": ny["withPrices"], "listPages": ny["listPages"]},
            "weekly": {"reports": wk["reports"], "filled": wk["filled"], "coverage": wk["dates"][:1] + wk["dates"][-1:]},
        }, f, ensure_ascii=False, indent=2)
    write_quality(sf, ny, wk)
    print("\n输出目录:", OUT_DIR)


if __name__ == "__main__":
    main()
