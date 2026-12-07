# -*- coding: utf-8 -*-
"""实时数据统一读取层。

优先读惠农网蔬菜行情表 market_quote（品种/产地/价格/日期，干净品种名）；
没有数据时回退到重点农产品平台写入的 realtime_quote。
"""
import re
import time
from datetime import datetime, timedelta

import json
import os

import pymysql
from django.conf import settings

# ---------------------------------------------------------------------------
# 行情数据的读取来源：
#   auto  = 优先读 node1 公共库 bigdata.market_quote（多人共享同一批爬虫数据），
#           连不上时自动退回本机 noveldata，保证离线可用；
#   local = 只读本机；node1 = 只读公共库。
#   set QUOTE_SERVING=local 可强制走本机。
# ---------------------------------------------------------------------------
SERVING_MODE = os.environ.get("QUOTE_SERVING", "auto").lower()
_REMOTE_TTL = 300          # 探测结果缓存 5 分钟
_remote_state = {"ok": None, "at": 0.0}


def _local_cfg():
    db = settings.DATABASES["default"]
    return {
        "host": db["HOST"], "port": int(db["PORT"] or 3306),
        "user": db["USER"], "password": db["PASSWORD"], "database": db["NAME"],
        "charset": "utf8mb4",
    }


def _remote_cfg():
    return {
        "host": os.environ.get("BIGDATA_DB_HOST", "192.168.88.101"),
        "port": int(os.environ.get("BIGDATA_DB_PORT", 3306)),
        "user": os.environ.get("BIGDATA_DB_USER", "root"),
        "password": os.environ.get("BIGDATA_DB_PASSWORD", "root"),
        "database": os.environ.get("BIGDATA_DB_NAME", "bigdata"),
        "charset": "utf8mb4",
    }


def _remote_ready():
    """公共库里是否有 market_quote 且可连（结果缓存 5 分钟）。"""
    now = time.time()
    if _remote_state["ok"] is not None and now - _remote_state["at"] < _REMOTE_TTL:
        return _remote_state["ok"]
    ok = False
    try:
        conn = pymysql.connect(connect_timeout=2, **_remote_cfg())
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM market_quote LIMIT 1")
                cur.fetchone()
            ok = True
        finally:
            conn.close()
    except Exception:
        ok = False
    _remote_state["ok"] = ok
    _remote_state["at"] = now
    return ok


def _serving_cfg():
    if SERVING_MODE == "local":
        return _local_cfg()
    if SERVING_MODE == "node1":
        return _remote_cfg()
    return _remote_cfg() if _remote_ready() else _local_cfg()


# 数据来源的中文名称（表格「来源」列使用）
SOURCE_LABELS = {
    "cnhnb_cq": "惠农网重庆",
    "cnhnb": "惠农网全国",
    "cqnync": "双福日报",
    "pfsc": "农业农村部",
    "realtime": "重点平台",
}

# 各来源的官网地址（来源列点击可跳转）
SOURCE_HOME = {
    "cnhnb_cq": "https://www.cnhnb.com/hangqing/sczw/",
    "cnhnb": "https://www.cnhnb.com/hangqing/sczw/",
    "cqnync": "http://www.cqnync.cn/zt/snhbs/List.aspx?psi=117&ci=4098",
    "pfsc": "https://pfsc.agri.cn/",
    "realtime": "https://ncpscxx.moa.gov.cn/",
}

# 惠农网官方蔬菜分类树：13 个子类 / 422 个品种（spider/fetch_veg_tree.py 生成）
VEG_TREE = {}
_CATEGORY_BY_NAME = {}
_tree_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "utils", "veg_categories.json")
try:
    with open(_tree_file, encoding="utf-8") as _f:
        VEG_TREE = json.load(_f)
    for _cat, _items in VEG_TREE.items():
        if _cat == "地区":
            continue
        for _name in _items:
            _CATEGORY_BY_NAME[_name.strip()] = _cat
except Exception:
    VEG_TREE = {}

NAME_KEYWORDS = [
    "白玉菇", "茶树菇", "鹿茸菇", "黑木耳", "银耳", "竹荪", "松茸", "香菇", "平菇", "金针菇", "杏鲍菇",
    "冬笋", "春笋", "莲藕", "山药", "芋头", "红薯", "土豆", "马铃薯", "萝卜", "胡萝卜", "洋葱", "大蒜", "生姜",
    "黄瓜", "西红柿", "番茄", "茄子", "南瓜", "冬瓜", "苦瓜", "丝瓜", "西葫芦", "秋葵",
    "豆角", "豇豆", "四季豆", "豌豆", "毛豆", "荷兰豆",
    "辣椒", "尖椒", "螺丝椒", "线椒", "小米椒", "彩椒",
    "白菜", "菠菜", "生菜", "芹菜", "油麦菜", "空心菜", "苋菜", "韭菜", "香菜", "甘蓝", "娃娃菜",
    "菜心", "芥菜", "茼蒿", "紫苏", "薄荷", "大葱", "小葱", "蒜苗",
]

# 官方 12 个蔬菜子类 + 兜底
ALIASES = {
    "大白菜": "叶菜类", "小白菜": "叶菜类", "瓢儿白": "叶菜类", "瓢儿菜": "叶菜类", "油菜": "叶菜类",
    "洗葱": "葱姜蒜类", "老姜": "葱姜蒜类", "姜种": "葱姜蒜类", "大黄姜": "葱姜蒜类",
    "小黄姜": "葱姜蒜类", "生姜": "葱姜蒜类", "蒜薹": "葱姜蒜类", "蒜苔": "葱姜蒜类",
    "红小米辣": "茄果菜类", "小米辣": "茄果菜类", "菜玉米": "茄果菜类", "鲜玉米": "茄果菜类",
    "小瓜": "瓜菜类", "贡菜": "根茎菜类", "鱼腥草根": "根茎菜类",
    "迷迭香": "野菜特菜", "蕨菜": "野菜特菜",
    "青椒": "茄果菜类", "藤藤菜": "叶菜类", "红苕": "根茎菜类", "苕尖": "野菜特菜",
}

KEYWORD_CATEGORY = [
    ("食用菌", ["菇", "菌", "蘑", "木耳", "银耳", "竹荪", "松茸", "松露"]),
    ("甘蓝类", ["甘蓝", "花菜", "西兰花", "包菜", "苤蓝", "芥蓝", "西兰苔", "莲花白"]),
    ("水生菜类", ["莲藕", "藕带", "茭白", "菱角", "慈菇", "芡实"]),
    ("根茎菜类", ["萝卜", "胡萝卜", "土豆", "马铃薯", "山药", "芋", "笋", "莴笋", "葛根", "百合"]),
    ("瓜菜类", ["黄瓜", "南瓜", "冬瓜", "丝瓜", "苦瓜", "西葫芦", "小瓜", "佛手瓜", "葫芦"]),
    ("茄果菜类", ["番茄", "西红柿", "茄子", "辣椒", "小米辣", "尖椒", "螺丝椒", "线椒", "彩椒", "玉米", "秋葵", "青椒"]),
    ("豆菜类", ["豆角", "豇豆", "四季豆", "豌豆", "毛豆", "扁豆", "刀豆", "荷兰豆"]),
    ("葱姜蒜类", ["葱", "姜", "蒜", "蒜薹", "蒜苔"]),
    ("菜用花类", ["黄花菜", "南瓜花", "夜香花", "夜兰花", "槐花", "槐树花"]),
    ("芽苗类", ["苗", "芽", "香椿"]),
    ("野菜特菜", ["蕨菜", "马兰头", "紫背天葵", "野菜", "薄荷", "紫苏", "刺芹", "金花菜"]),
    ("叶菜类", ["白菜", "生菜", "菠菜", "芹菜", "油麦", "苋菜", "香菜", "茼蒿", "菜心", "芥菜", "娃娃菜", "木耳菜", "空心菜", "韭菜"]),
]


def _conn():
    cfg = _serving_cfg()
    return pymysql.connect(
        cursorclass=pymysql.cursors.DictCursor, connect_timeout=5, **cfg
    )


def classify(title):
    title = (title or "").strip()
    # 1) 官方分类树优先（品种名完全匹配）
    if title in _CATEGORY_BY_NAME:
        return title, _CATEGORY_BY_NAME[title]
    # 2) 品种名包含在标题里，按官方树映射
    for name in sorted(_CATEGORY_BY_NAME, key=len, reverse=True):
        if name in title:
            return name, _CATEGORY_BY_NAME[name]
    # 3) 常见别名（库里出现但树里没有的名字）
    if title in ALIASES:
        return title, ALIASES[title]
    # 4) 关键词兜底，只返回官方 12 类
    for cat, words in KEYWORD_CATEGORY:
        if any(w in title for w in words):
            return title, cat
    return title, "其他蔬菜"


def _change_text(cur_price, prev_price, prev_date, raw_text):
    """涨跌：源站带明确方向就用源站；否则按上一交易日的同品种同产地价格算百分比。"""
    txt = (raw_text or "").strip()
    txt = txt.replace("↑", "+").replace("↓", "-").replace("▲", "+").replace("▼", "-")

    # 源站给了明确涨跌方向，直接采用
    if re.match(r"^[+\-]\s*\d", txt):
        return txt.replace(" ", "")
    if txt in ("持平", "平"):
        return "持平"

    # 其余情况（"-"、纯数字百分比、空）都用价格差自己算
    if cur_price is not None and prev_price is not None and prev_date is not None:
        try:
            cur_price, prev_price = float(cur_price), float(prev_price)
        except (TypeError, ValueError):
            cur_price, prev_price = None, None
        if cur_price is not None and prev_price and prev_price > 0:
            pct = (cur_price - prev_price) / prev_price * 100.0
            if abs(pct) < 0.005:
                return "持平"
            return ("+" if pct > 0 else "") + "%.2f%%" % pct

    # 算不出来时退回源站原值
    return txt if txt and txt not in ("-", "--", "—") else "-"


def _load_market_quote(limit, source=None, cq=False, date=None):
    """行情表（惠农网按品种/产地，或官方每日均价）。cq=True 只看重庆。

    用窗口函数取『同一品种+产地的上一条报价』，据此计算涨跌。
    """
    try:
        conn = _conn()
    except Exception:
        return []

    # node1 的 MySQL 5.7 不支持窗口函数，prev_price/prev_date 由同步脚本预先算好
    inner = ("SELECT product,place,price,unit,change_text,quote_date,url,source,"
             "first_seen,last_seen,id,prev_price,prev_date "
             "FROM market_quote ")
    outer = "SELECT * FROM (%s) t ORDER BY quote_date DESC, id DESC LIMIT %%s"

    try:
        with conn.cursor() as cur:
            if cq:
                if date:
                    cur.execute(outer % (inner + "WHERE (source=%s OR place LIKE %s) AND quote_date=%s"),
                                ("cnhnb_cq", "重庆%", date, limit))
                else:
                    cur.execute(outer % (inner + "WHERE (source=%s OR place LIKE %s)"),
                                ("cnhnb_cq", "重庆%", limit))
            else:
                if date:
                    cur.execute(outer % (inner + "WHERE (%s IS NULL OR source=%s) AND quote_date=%s"),
                                (source, source, date, limit))
                else:
                    cur.execute(outer % (inner + "WHERE (%s IS NULL OR source=%s)"),
                                (source, source, limit))
            raw = cur.fetchall() or []
    except Exception:
        return []
    finally:
        conn.close()

    rows = []
    for r in raw:
        name, category = classify(r["product"])
        seen = r["last_seen"] or datetime.combine(r["quote_date"], datetime.min.time())
        cur_price = float(r["price"]) if r["price"] is not None else None
        change = _change_text(cur_price, r.get("prev_price"), r.get("prev_date"),
                              r["change_text"])
        rows.append({
            "item_id": "%s-%s" % (r["product"], r["place"]),
            "title": r["product"], "name": name, "category": category,
            "price": cur_price,
            "unit": r["unit"] or "",
            "turnover": change,
            "change": change,
            "turnover_num": 0.0,
            "shop": "", "region": r["place"] or "",
            "url": r["url"] or "", "source": r.get("source") or "",
            "source_label": SOURCE_LABELS.get(r.get("source") or "", r.get("source") or "-"),
            "source_url": SOURCE_HOME.get(r.get("source") or "", ""),
            "img": "",
            "first_seen": r["first_seen"], "last_seen": seen,
            "is_new": False, "price_changes": 0,
            "date": (r["quote_date"] or seen.date()).strftime("%Y-%m-%d"),
            "year": (r["quote_date"] or seen.date()).year,
            "month": (r["quote_date"] or seen.date()).month,
        })
    return rows


def _load_realtime_quote(limit):
    """重点农产品平台数据（回退）。"""
    try:
        conn = _conn()
    except Exception:
        return []
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT item_id,title,price,unit,turnover,shop,region,url,img,"
                "first_seen,last_seen,price_changes FROM realtime_quote "
                "ORDER BY last_seen DESC, id DESC LIMIT %s", (limit,)
            )
            raw = cur.fetchall() or []
    except Exception:
        return []
    finally:
        conn.close()

    rows = []
    for r in raw:
        name, category = classify(r["title"])
        seen = r["last_seen"] or datetime.now()
        price = float(r["price"]) if r["price"] is not None else None
        unit = r["unit"] or ""
        # 官方平台是元/公斤，折算成元/斤，和惠农网口径统一
        if price is not None and "公斤" in unit:
            price = round(price / 2, 2)
            unit = "元/斤"
        rows.append({
            "item_id": r["item_id"], "title": r["title"], "name": name, "category": category,
            "price": price,
            "unit": unit, "turnover": r["turnover"] or "-", "turnover_num": 0.0,
            "shop": r["shop"] or "", "region": r["region"] or "",
            "url": r["url"] or "", "img": r["img"] or "",
            "first_seen": r["first_seen"], "last_seen": seen,
            "is_new": (r["first_seen"] or seen) >= datetime.now() - timedelta(hours=24),
            "price_changes": r["price_changes"] or 0,
            "date": seen.strftime("%Y-%m-%d"), "year": seen.year, "month": seen.month,
        })
    return rows


def _source_count(source):
    """统计某个来源的行情条数；表不存在时返回 0。"""
    try:
        conn = _conn()
    except Exception:
        return 0
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES LIKE 'market_quote'")
            if not cur.fetchone():
                return 0
            cur.execute("SELECT COUNT(*) c FROM market_quote WHERE source=%s", (source,))
            return (cur.fetchone() or {}).get("c") or 0
    except Exception:
        return 0
    finally:
        conn.close()


def dates(scope="all", limit=400):
    """可选日期列表（直接从库里取，支持翻历史）。"""
    try:
        conn = _conn()
        with conn.cursor() as cur:
            if scope == "cq":
                cur.execute("SELECT DISTINCT quote_date FROM market_quote WHERE (source=%s OR place LIKE %s) ORDER BY quote_date DESC LIMIT %s", ("cnhnb_cq", "重庆%", limit))
            else:
                cur.execute("SELECT DISTINCT quote_date FROM market_quote ORDER BY quote_date DESC LIMIT %s", (limit,))
            return [r["quote_date"].strftime("%Y-%m-%d") for r in (cur.fetchall() or [])]
    except Exception:
        return []
    finally:
        try:
            conn.close()
        except Exception:
            pass

def load_quotes(limit=700, scope="all", date=None):
    # 重庆专区：惠农网重庆行情 + 全国数据里产地为重庆的记录，不足时补官方重庆市场价
    if scope == "cq":
        rows = _load_market_quote(limit, cq=True, date=date)
        extra = [r for r in _load_realtime_quote(limit) if "重庆" in (r["region"] or "")]
        seen = {(r["title"], r["region"]) for r in rows}
        for r in extra:
            if (r["title"], r["region"]) not in seen:
                rows.append(r)
        return rows
    # 惠农网全量行情优先（至少 300 条才切换），否则用官方每日均价，最后回退重点平台
    if _source_count("cnhnb") >= 300:
        return _load_market_quote(limit, "cnhnb", date=date)
    if _source_count("pfsc") >= 20:
        return _load_market_quote(limit, "pfsc", date=date)
    rows = _load_market_quote(limit)
    if len(rows) >= 20:
        return rows
    return _load_realtime_quote(limit)


def summary(scope="all"):
    rows = load_quotes(700, scope)
    now = datetime.now()
    data = {
        "total": len(rows), "last_collected": None,
        "avg_price_jin": None, "min_price_jin": None, "max_price_jin": None,
        "new_today": 0, "price_changed_24h": 0, "cycles": 0,
        "categories": [], "regions": [],
        "trend": {"labels": [], "avg": [], "count": []}, "latest": [],
    }
    if not rows:
        return data

    data["last_collected"] = max(r["last_seen"] for r in rows if r["last_seen"]).strftime("%Y-%m-%d %H:%M:%S")
    data["new_today"] = sum(1 for r in rows if r["date"] == now.strftime("%Y-%m-%d"))
    data["price_changed_24h"] = sum(
        1 for r in rows if r["turnover"] and r["turnover"] not in ("-", "0.00%", "0%")
    )

    jin = [r["price"] for r in rows if r["price"] and ("斤" in (r["unit"] or ""))]
    if jin:
        data["avg_price_jin"] = round(sum(jin) / len(jin), 2)
        data["min_price_jin"] = min(jin)
        data["max_price_jin"] = max(jin)

    cat = {}
    reg = {}
    for r in rows:
        cat[r["category"]] = cat.get(r["category"], 0) + 1
        if r["region"]:
            reg[r["region"]] = reg.get(r["region"], 0) + 1
    data["categories"] = sorted([{"name": k, "value": v} for k, v in cat.items()], key=lambda x: -x["value"])[:8]
    data["regions"] = sorted([{"name": k, "value": v} for k, v in reg.items()], key=lambda x: -x["value"])[:8]

    by_date = {}
    for r in rows:
        by_date.setdefault(r["date"], []).append(r["price"])
    for d in sorted(by_date)[-14:]:
        prices = [p for p in by_date[d] if p]
        data["trend"]["labels"].append(d[5:])
        data["trend"]["count"].append(len(by_date[d]))
        data["trend"]["avg"].append(round(sum(prices) / len(prices), 2) if prices else None)

    data["latest"] = rows[:8]
    return data
