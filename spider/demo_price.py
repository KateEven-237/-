# -*- coding: utf-8 -*-
"""知耘智农 · 现场演示：从惠农网商品页取价格（最小可运行示例）。

演示用：只保留"取页面 → 解析价格 → 打印"三步，方便现场边讲边敲。
    python spider/demo_price.py                       # 用默认商品页
    python spider/demo_price.py https://www.cnhnb.com/gongying/3311162/

解析顺序：
    1) 列表/详情页里的 d-p-value 节点（旧版页面结构）
    2) 详情页 JSON-LD 里的 offers.price（新版页面，价格改成异步加载后走这里）
"""
import json
import re
import sys

import requests
from lxml import etree

URL = sys.argv[1] if len(sys.argv) > 1 else "https://www.cnhnb.com/gongying/3311162/"

headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0"}
html = requests.get(URL, headers=headers, timeout=20).text
e = etree.HTML(html)

# 方式一：页面节点
nodes = e.xpath('//div[@class="d-p-value"]/div[@class="active-p"]/text()')
if nodes:
    nums = re.findall(r"\d+\.\d+", nodes[0])
    print("节点解析：", nums[0], "~", nums[-1], "元/斤")

# 方式二：JSON-LD（兜底，页面改版后走这里）
for s in e.xpath('//script[@type="application/ld+json"]'):
    try:
        data = json.loads(s.text)
    except Exception:
        continue
    offer = (data.get("offers") or {}) if isinstance(data, dict) else {}
    if offer.get("price"):
        print("JSON-LD 解析：", offer["price"], "元/斤")
        break
else:
    print("两种方式都没取到价格，请检查页面结构是否再次改版")
