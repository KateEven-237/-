# -*- coding: utf-8 -*-
"""从双福日报正文提取「可用锚点」：监测品种数、算术/加权均价、价格分布、
≥100 吨品种数、量前十（名称+价格 或 名称+吨位）。

这些锚点在 2017–2026 的报告里都存在，可用于：
  * 有吨位的年份（2017–2021）-> 训练「锚点 -> 各名次吨位」的模型
  * 无吨位的年份（2022–2026）-> 用模型反解吨位
"""
import re

CN = r"\u4e00-\u9fa5"


def norm(text):
    t = text.replace("\u3000", "").replace("　", "")
    t = re.sub(r"\s+", "", t)
    return t.replace("，", ",").replace("；", ";").replace("：", ":")


def _num(s, default=0.0):
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def _items(seg):
    """'A11.0,B7.88,C、D5.5' -> [('A',11.0), ('B',7.88), ('C',5.5), ('D',5.5)]"""
    out = []
    for part in re.split(r"[,;]", seg):
        part = part.strip().rstrip("。")
        if not part:
            continue
        m = re.match(r"^([%s、A-Za-z（）()]+?)(\d+(?:\.\d+)?)$" % CN, part)
        if not m:
            continue
        names = [x.strip() for x in re.split("、", m.group(1)) if x.strip()]
        try:
            val = float(m.group(2))
        except ValueError:
            continue
        for n in names:
            if 1 < len(n) <= 8:
                out.append((n, val))
    return out


def parse_features(text):
    t = norm(text)
    f = {}

    m = re.search(r"当日市场(\d+)个监测品种|(\d+)个监测品种", t)
    if m:
        f["n_varieties"] = int(m.group(1) or m.group(2))

    # 总体算数均价（可能写成 算术/算数）
    m = re.search(r"总体(?:算数|算术)均价(\d+(?:\.\d+)?)元", t) or \
        re.search(r"(?:算数|算术)均价(\d+(?:\.\d+)?)元", t)
    if m:
        f["avg_arith"] = _num(m.group(1))

    # 总体加权均价（排除"大宗...加权均价"）
    for mm in re.finditer(r"加权均价(\d+(?:\.\d+)?)元", t):
        lead = t[max(0, mm.start() - 6):mm.start()]
        if "大宗" in lead:
            continue
        f["avg_weighted"] = _num(mm.group(1))
        break

    # 价格分布
    for label, key in (("2元及以下", "b_le2"), ("2元以上4元及以下", "b_2_4"),
                       ("4元以上6元及以下", "b_4_6"), ("6元以上", "b_gt6")):
        mm = re.search(re.escape(label) + r"品种(\d+)个", t)
        if mm:
            f[key] = int(mm.group(1))

    # 批发量 ≥100 吨 的品种占比 -> 个数
    mm = re.search(r"100吨以上的大宗蔬菜品种个数占总个数的(\d+(?:\.\d+)?)%", t)
    if mm and f.get("n_varieties"):
        f["n_ge100"] = round(f["n_varieties"] * float(mm.group(1)) / 100.0)

    # 量前十：价格版
    m = re.search(r"单位:元/公斤[^。]{0,40}?分别为(.+?)。", t)
    if m:
        f["top10"] = [{"name": n, "price": round(v / 2.0, 2)} for n, v in _items(m.group(1))]
        f["top10_kind"] = "price"
    # 量前十：吨位版
    if "top10" not in f:
        m = re.search(r"单位:吨[^。]{0,40}?分别为(.+?)。", t)
        if m:
            f["top10"] = [{"name": n, "ton": v} for n, v in _items(m.group(1))]
            f["top10_kind"] = "ton"
    return f


if __name__ == "__main__":
    import sys

    import requests
    from lxml import etree

    sys.path.insert(0, "spider")
    from cqnync_archive import DETAIL, H  # noqa: E402

    for tid, label in ((703302, "2017"), (743347, "2019"), (796534, "2026")):
        r = requests.get(DETAIL % tid, headers=H, timeout=20)
        r.encoding = r.apparent_encoding
        e = etree.HTML(r.text)
        text = "\n".join(x.strip() for x in e.xpath("//body//text()") if x.strip())
        f = parse_features(text)
        print("=" * 60)
        print(label, tid, {k: v for k, v in f.items() if k != "top10"})
        print("  top10:", f.get("top10_kind"), f.get("top10", [])[:3])
