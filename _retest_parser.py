# -*- coding: utf-8 -*-
"""复测：重点看之前失败/误判的几篇。"""
import sys

import requests
from lxml import etree

sys.path.insert(0, "spider")
from cqnync_archive import DETAIL, H  # noqa: E402
from cqnync_old_parser import parse_price, parse_volume  # noqa: E402

CASES = [743347, 696017, 728472, 773776, 773775, 751303]
for tid in CASES:
    r = requests.get(DETAIL % tid, headers=H, timeout=20)
    r.encoding = r.apparent_encoding
    e = etree.HTML(r.text)
    text = "\n".join(t.strip() for t in e.xpath("//body//text()") if t.strip())
    price, volume = parse_price(text), parse_volume(text)
    print("%s | 价格 %2d %s | 吨位 %2d %s" % (
        tid, len(price), price[:3], len(volume), volume[:3]))
