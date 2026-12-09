# -*- coding: utf-8 -*-
"""生成「知耘智农」大数据平台技术架构图（SVG，第二版）。

环境数据来自实测：
  node1：1 核 / 3GB / 18GB 盘，HDFS 配置容量 17.7GB，bigdata 库 35 张表
  行情：3.1 万条 / 110 品种（2017-06 ~ 2026-12）
  硬件：STM32 + ESP8266 → MQTT 47.109.89.8:1883，topic sub555554，约 2 秒一包
"""
import io

W, H = 1680, 1080

LAYERS = [
    ("数据源层", 70, 150, "#FEF9E7", "#F5E6B3", "#B7950B"),
    ("数据传输层", 252, 128, "#FEF9E7", "#F5E6B3", "#B7950B"),
    ("数据存储层", 412, 200, "#EAF3FB", "#BBD9F2", "#1F6FB2"),
    ("数据计算层", 644, 172, "#EFF7EA", "#C6E2B3", "#3C7D2E"),
    ("应用服务层", 848, 152, "#FBEFEF", "#F2C9C9", "#A33"),
]

BOXES = [
    (0, 70, 108, 300, 92, "🌐", "网络爬虫数据",
     ["· 双福日报 + 惠农网行情",
      "· 2017-06 ~ 2026-12，3.1 万条 / 110 品种"], "定向爬虫，只采公开数据"),
    (0, 420, 108, 300, 92, "📡", "物联网传感器数据",
     ["· 土壤温湿度 / pH / CO₂ / 光照",
      "· STM32 + ESP8266，约 2 秒一包"], "田间实采"),
    (0, 770, 108, 300, 92, "📚", "本地结构化数据",
     ["· 调研报告 / 病虫害图库",
      "· 栽培参数、技术规程知识库"], "人工整理 + 定时同步"),

    (1, 70, 290, 300, 86, "🐍", "Python 采集器",
     ["requests + lxml 解析", "单品种每天 1 次、限速 1 秒"], "输出 7 字段 CSV"),
    (1, 420, 290, 300, 86, "🔌", "MQTT Broker",
     ["47.109.89.8:1883", "只订阅 sub555554 主题"], "阿里云域名 + Cloudflare DNS"),
    (1, 770, 290, 300, 86, "📤", "批量上传",
     ["scp 上传 → hdfs dfs -put", "upload_market_to_node1.py"], "一键导出 上传 建表 跑 Spark"),

    (2, 70, 450, 300, 132, "🗄️", "Hadoop HDFS（单节点伪分布式）",
     ["· NameNode + DataNode 同机部署",
      "· 配置容量 17.7 GB，副本数 1",
      "· /user/hadoop 存清洗后的 CSV"], ""),
    (2, 420, 450, 300, 132, "🗃️", "MySQL 服务层",
     ["· noveldata：业务库（行情 3.1 万条）",
      "· bigdata：Spark 结果库，35 张表",
      "· 另：Django 缓存存最新读数 5 分钟"], "web 默认读这里，快且稳"),
    (2, 770, 450, 300, 132, "🐝", "Hive 数据仓库",
     ["· market_quote 等明细表",
      "· 按日期 / 品类 / 产地分区",
      "· HiveServer2 供 Spark SQL 查询"], ""),

    (3, 70, 682, 300, 112, "⚡", "Spark 3.2.0 计算引擎",
     ["· local[2]，driver 1.5G",
      "· 清洗：去重 / 去空 / 补字段",
      "· 聚合：日、月、品类、产地、价格带"], ""),
    (3, 420, 682, 300, 112, "🧮", "Hive 数仓聚合",
     ["· market_daily 29,606 行",
      "· market_month 2,569 行",
      "· top / band / place / category"], ""),
    (3, 770, 682, 300, 112, "🤖", "iTransformer 训练",
     ["· 71 品种 × 72 个月，输入窗 24",
      "· 销量 + 价格联合预测",
      "· 三档分位数 + 多种子集成"], ""),

    (4, 70, 882, 300, 98, "📊", "可视化大屏",
     ["市场热度 / 价格走势 / 地区气象 / 价值矩阵"], "Django + ECharts"),
    (4, 420, 882, 300, 98, "🌾", "农业智能体（扣子）",
     ["方言语音问答、病虫害识别、知识库检索"], "经 HTTP 插件读实时数据"),
    (4, 770, 882, 300, 98, "📈", "销量 / 行情预测",
     ["单月预测 + 趋势预测，给出种植面积建议"], "iTransformer 推理结果"),
]

ARROWS = [
    (220, 200, 220, 290, "实时采集"),
    (570, 200, 570, 290, "MQTT 推送"),
    (920, 200, 920, 290, "定时同步"),
    (220, 362, 220, 450, "写入 noveldata"),
    (570, 362, 570, 450, "解析后写缓存"),
    (920, 362, 920, 450, "并发写入"),
    (220, 582, 220, 682, "Spark 读取清洗"),
    (920, 582, 920, 682, "数仓查询"),
    (220, 794, 220, 882, "结果表"),
    (570, 794, 570, 882, "数据调用"),
    (920, 794, 920, 882, "模型调用"),
]


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
    'font-family="Microsoft YaHei, PingFang SC, sans-serif">' % (W, H, W, H),
    '<defs><marker id="ah" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">'
    '<path d="M0,0 L6,3 L0,6 z" fill="#5B8C6E"/></marker></defs>',
    '<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H),
    '<text x="%d" y="42" font-size="24" font-weight="bold" fill="#14261A" '
    'text-anchor="middle">知耘智农 · 大数据平台部署整体技术架构</text>' % (W // 2),
    '<text x="%d" y="62" font-size="16" fill="#7B8F83" text-anchor="middle">'
    '数据源 → 传输 → 存储 → 计算 → 应用（Hadoop + Hive + Spark + MySQL）</text>' % (W // 2),
]

for title, y, h, fill, stroke, tcolor in LAYERS:
    svg.append('<rect x="40" y="%d" width="%d" height="%d" rx="10" fill="%s" stroke="%s"/>'
               % (y, W - 80, h, fill, stroke))
    svg.append('<text x="%d" y="%d" font-size="13" fill="%s" text-anchor="end">%s</text>'
               % (W - 60, y + 20, tcolor, esc(title)))

for (li, x, y, w, h, icon, title, lines, note) in BOXES:
    svg.append('<rect x="%d" y="%d" width="%d" height="%d" rx="8" fill="#FFFFFF" '
               'stroke="#BFE0CB" stroke-width="1.2"/>' % (x, y, w, h))
    svg.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#20402F" '
               'text-anchor="middle">%s %s</text>' % (x + w // 2, y + 24, icon, esc(title)))
    for i, ln in enumerate(lines):
        svg.append('<text x="%d" y="%d" font-size="12" fill="#3F5A4A">%s</text>'
                   % (x + 14, y + 46 + i * 19, esc(ln)))
    if note:
        svg.append('<text x="%d" y="%d" font-size="11" fill="#8A9A90">备注：%s</text>'
                   % (x + 14, y + h - 8, esc(note)))

for x1, y1, x2, y2, label in ARROWS:
    svg.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#5B8C6E" stroke-width="1.6" '
               'marker-end="url(#ah)"/>' % (x1, y1, x2, y2 - 6))
    svg.append('<text x="%d" y="%d" font-size="11" fill="#5B8C6E" text-anchor="middle">%s</text>'
               % ((x1 + x2) // 2, (y1 + y2) // 2, esc(label)))

# 底部环境说明
svg.append('<rect x="60" y="1012" width="1560" height="46" rx="8" fill="#F7FAF8" stroke="#DCE9E1"/>')
svg.append('<text x="80" y="1032" font-size="12" fill="#4B5F53">'
           '运行环境：VMware 单节点 node1（1 核 / 3 GB / 18 GB 盘，IP 192.168.88.101）　·　'
           'HDFS 配置容量 17.7 GB、副本 1　·　Spark 3.2.0（local[2]）　·　MySQL 8.0（noveldata 业务库 / bigdata 结果库 35 表）'
           '</text>')
svg.append('<text x="80" y="1050" font-size="12" fill="#4B5F53">'
           '数据规模：行情 3.1 万条 / 110 品种（2017-06 ~ 2026-12）　·　气象 2161 条　·　'
           '38 个区县土壤数据　·　传感器约 2 秒一包，缓存 5 分钟过期'
           '</text>')

svg.append('</svg>')

out = r"D:\浏览器\大数据平台技术架构图.svg"
io.open(out, "w", encoding="utf-8").write("\n".join(svg))
print("已生成:", out)
