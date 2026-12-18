# -*- coding: utf-8 -*-
"""知识库脑图（SVG）——第三版：连线不再压字。

要点：叶子从「子标题外侧」的分叉点扇出，标题位置不参与连线，
避免连线穿过文字。
"""
import io

W, H = 1780, 1000
CX, CY = 890, 500

GROUPS = [
    ("智能体专用层", "#8FD19E", "#4F9E68", "left", 40, [
        ("系统指令与角色", ["角色：蔬菜病虫害防治专家", "输出格式约束，禁止编造", "无数据时主动说明"]),
        ("意图识别与分诊", ["病虫害 / 品种 / 行情 / 环境", "带图、带链接走不同分支"]),
        ("问答与追问模板", ["主动问诊：症状持续几天", "处方：药剂 + 用法 + 频次"]),
        ("接口与插件说明", ["coze_plugin_soil_data.yaml", "触发：问温度/湿度/pH/CO₂"]),
        ("阈值与状态配置", ["湿度预警阈值", "数据有效期 5 分钟", "状态：正常/过期/离线"]),
    ]),
    ("非结构化知识层", "#F5A25D", "#D97B2B", "left", 560, [
        ("病虫害图库 20 张", ["白粉病 / 灰霉病 / 霜霉病", "根结线虫 / 蚜虫 / 红蜘蛛", "images/pest/"]),
        ("品种图库 204 张", ["按品种名索引", "static/vegImg/"]),
        ("技术文档 10 份", ["栽培规程 / 灾害防御", "贮藏保鲜，切片 300–500 字"]),
        ("实时传感数据（接口）", ["MQTT 47.109.89.8:1883", "主题 sub555554，2 秒一包"]),
    ]),
    ("结构化数据层", "#F87171", "#C53030", "right", 40, [
        ("品种库", ["386 品种 / 12 品类", "veg_categories.json", "152 种有栽培参数"]),
        ("环境与土壤", ["38 个区县土壤数据", "2161 条气象数据", "chongqingmap.json"]),
        ("历史行情", ["3.1 万条 / 110 品种", "2017-06 ~ 2026-12", "MySQL market_quote"]),
        ("预测结果", ["forecasts.json", "iTransformer 71×72 月"]),
        ("推荐结果", ["recommendations.json", "推荐 / 保供 / 观望 三档"]),
        ("词云与热度", ["wordcloud.json 按月聚合", "大屏热度榜数据源"]),
    ]),
]

LINE_H = 30          # 叶子行高
GAP = 10             # 子节点间距


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text_w(s, fs):
    """粗略估算文字宽度（中文按字号，英文按 0.55 字号）。"""
    return sum(fs if ord(c) > 127 else fs * 0.55 for c in s)


svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
    'font-family="Microsoft YaHei, PingFang SC, sans-serif">' % (W, H, W, H),
    '<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H),
    '<text x="%d" y="34" font-size="20" font-weight="bold" fill="#14261A" '
    'text-anchor="middle">川渝蔬菜种植智能体知识库 · 三层结构</text>' % (W // 2),
]

for title, fill, stroke, direction, y_start, subs in GROUPS:
    left = direction == "left"
    bx = CX - 330 if left else CX + 330
    pw = 148
    title_x = 470 if left else 1310      # 子标题锚点
    leaf_x = 300 if left else 1480       # 叶子锚点
    anchor = "end" if left else "start"

    n_leaves = sum(len(v) for _, v in subs)
    total_h = n_leaves * LINE_H + (len(subs) - 1) * GAP
    by = y_start + total_h / 2

    # 中心 → 分支药丸
    svg.append('<path d="M %d %d Q %d %d %d %d" fill="none" stroke="%s" stroke-width="2"/>'
               % (CX - 62 if left else CX + 62, CY, (CX + bx) // 2, CY, bx, by, stroke))
    svg.append('<rect x="%d" y="%d" width="%d" height="34" rx="17" fill="%s"/>'
               % (bx - pw // 2, by - 17, pw, fill))
    svg.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#123B22" '
               'text-anchor="middle">%s</text>' % (bx, by + 5, esc(title)))

    y = y_start
    for sub_title, leaves in subs:
        n = len(leaves)
        sub_y = y + n * LINE_H / 2
        tw = text_w(sub_title, 12.5)
        # 分叉点：放在标题的外侧，保证连线不压字
        fork_x = title_x - tw - 14 if left else title_x + tw + 14
        # 分支药丸 → 子标题
        svg.append('<path d="M %d %d C %d %d %d %d %d %d" fill="none" stroke="%s" '
                   'stroke-width="1.3" opacity="0.9"/>'
                   % (bx - pw // 2 if left else bx + pw // 2, by,
                      (bx + title_x) / 2, by, (bx + title_x) / 2, sub_y,
                      title_x + (8 if left else -8), sub_y, stroke))
        svg.append('<text x="%d" y="%d" font-size="12.5" font-weight="bold" fill="%s" '
                   'text-anchor="%s">%s</text>'
                   % (title_x, sub_y + 4, "#B4481F" if left else "#9B2C2C", anchor, esc(sub_title)))

        # 叶子：从分叉点扇出
        ly = y
        for leaf in leaves:
            svg.append('<path d="M %d %d C %d %d %d %d %d %d" fill="none" stroke="%s" '
                       'stroke-width="0.9" opacity="0.6"/>'
                       % (fork_x, sub_y, fork_x - 40 if left else fork_x + 40, sub_y,
                          leaf_x + (40 if left else -40), ly + 10, leaf_x, ly + 10, stroke))
            svg.append('<text x="%d" y="%d" font-size="10.5" fill="#5A6B60" '
                       'text-anchor="%s">%s</text>' % (leaf_x, ly + 10, anchor, esc(leaf)))
            ly += LINE_H
        y = ly + GAP

# 中心药丸
svg.append('<rect x="%d" y="%d" width="272" height="74" rx="37" fill="#1F2328"/>'
           % (CX - 136, CY - 37))
svg.append('<text x="%d" y="%d" font-size="15" font-weight="bold" fill="#FFFFFF" '
           'text-anchor="middle">川渝蔬菜种植智能体知识库</text>' % (CX, CY + 6))

svg.append('<text x="%d" y="%d" font-size="11.5" fill="#8A9A90" text-anchor="middle">'
           '说明：结构化与文档类知识存放于扣子知识库；实时传感器读数走插件接口，不塞进知识库'
           '</text>' % (W // 2, H - 14))
svg.append('</svg>')

out = r"D:\浏览器\知识库结构图.svg"
io.open(out, "w", encoding="utf-8").write("\n".join(svg))
print("已生成:", out)
