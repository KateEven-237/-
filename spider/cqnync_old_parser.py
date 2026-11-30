# -*- coding: utf-8 -*-
"""双福日报「老格式」（2017–2021）解析器。

老报告有两种句式：
  A) 价格版：…当日批发价排在前十位的品种和价格（单位：元/公斤，以下同）分别为
             小米椒11.00，仔姜7.88，丝瓜、大蒜、韭菜5.50，洗葱4.85…
  B) 吨位版：…排在前十位的大宗蔬菜品种和批发量（单位：吨）分别为
             土豆816，西红柿457，茄子405，老南瓜290…
特点：数字中间常带空格（如 11.0 0、4 0 个），多个品种可共用同一个数值。
"""
import re

CN = r"\u4e00-\u9fa5"


def normalize(text):
    """去掉所有空白（中文场景安全），并把全角标点统一。"""
    t = text.replace("\u3000", "").replace("　", "")
    t = re.sub(r"\s+", "", t)
    t = t.replace("，", ",").replace("；", ";").replace("：", ":")
    return t


def _split_items(seg):
    """把 'A11.00,B7.88,C、D5.50' 拆成 [(['A'],11.0), (['B'],7.88), (['C','D'],5.5)]"""
    out = []
    for part in re.split(r"[,;]", seg):
        part = part.strip().rstrip("。")
        if not part:
            continue
        m = re.match(r"^([%s、A-Za-z（）()]+?)(\d+(?:\.\d+)?)$" % CN, part)
        if not m:
            m = re.match(r"^([%s、A-Za-z（）()]+?)(\d+(?:\.\d+)?)" % CN, part)
        if not m:
            continue
        names = [n.strip() for n in re.split(r"[、]", m.group(1)) if n.strip()]
        try:
            val = float(m.group(2))
        except ValueError:
            continue
        for n in names:
            if 1 < len(n) <= 8:
                out.append((n, val))
    return out


def parse_price(text):
    """返回 [(品种, 元/斤)]；元/公斤会折算成元/斤。

    只认带单位的句子：'…（单位：元/公斤…）…分别为…'，避免把'涨幅分别为'误当价格。
    """
    t = normalize(text)
    m = re.search(r"（?单位[:]?元/公斤[^。]{0,40}?分别为(.+?)。", t)
    if not m:
        m = re.search(r"批发价[^。]{0,40}分别为(.+?)。", t)
    if not m:
        return []
    rows = []
    for name, val in _split_items(m.group(1)):
        yuan_per_jin = round(val / 2.0, 2)      # 元/公斤 -> 元/斤
        if 0.05 < yuan_per_jin < 100:           # 过滤明显异常
            rows.append((name, yuan_per_jin))
    return rows


def parse_volume(text):
    """返回 [(品种, 吨)]。只认带'（单位：吨）'的句子。"""
    t = normalize(text)
    m = re.search(r"单位[:]?吨[^。]{0,40}?分别为(.+?)。", t)
    if not m:
        return []
    rows = []
    for name, val in _split_items(m.group(1)):
        if 0 < val < 100000:
            rows.append((name, val))
    return rows

