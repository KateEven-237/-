# -*- coding: utf-8 -*-
"""基于 2026 年数据生成月度蔬菜词云图（权重=当月成交量，树形轮廓）。"""
import json
import os

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw
from wordcloud import WordCloud

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(ROOT, "localData", "csv", "VegetableDate（2021-2026）.csv")
OUT_DIR = os.path.join(ROOT, "static", "cloudImg2026")
JSON_OUT = os.path.join(ROOT, "localData", "json", "wordcloud.json")
FONT = r"C:\Windows\Fonts\msyh.ttc"
YEAR = 2026
W, H = 1100, 900


def tree_mask():
    """白底黑树的蒙版：词云只填充黑色区域（树冠+树干）。"""
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    # 树冠：三个交叠圆，形成蓬松轮廓
    d.ellipse([W // 2 - 330, 60, W // 2 + 330, 560], fill=0)
    d.ellipse([W // 2 - 460, 200, W // 2 - 20, 560], fill=0)
    d.ellipse([W // 2 + 20, 200, W // 2 + 460, 560], fill=0)
    # 主干
    d.rectangle([W // 2 - 42, 540, W // 2 + 42, 830], fill=0)
    # 树根外扩
    d.polygon([(W // 2 - 42, 830), (W // 2 + 42, 830),
               (W // 2 + 120, 878), (W // 2 - 120, 878)], fill=0)
    # 两根主枝
    d.line([(W // 2, 600), (W // 2 - 220, 430)], fill=0, width=46)
    d.line([(W // 2, 560), (W // 2 + 230, 400)], fill=0, width=46)
    return np.array(img)


MASK = tree_mask()


def main():
    df = pd.read_csv(CSV, encoding="utf-8-sig")
    df = df[df["year"] == YEAR]
    os.makedirs(OUT_DIR, exist_ok=True)
    months = {}
    for m in range(1, 13):
        g = df[df["month"] == m]
        if g.empty:
            continue
        freq = g.groupby("name")["volume"].sum().sort_values(ascending=False)
        freq_dict = {str(k): float(v) for k, v in freq.items()}
        wc = WordCloud(
            font_path=FONT, background_color="white", mask=MASK,
            max_words=160, prefer_horizontal=0.88, colormap="viridis",
            relative_scaling=0.5, random_state=2026, margin=2,
        ).generate_from_frequencies(freq_dict)
        path = os.path.join(OUT_DIR, "cloudWord_%d_%d.png" % (YEAR, m))
        wc.to_file(path)
        months[str(m)] = [{"name": k, "value": int(round(v))} for k, v in freq.head(20).items()]
        print("月份", m, "->", os.path.basename(path), "| 品种", len(freq_dict))
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump({"year": YEAR, "months": months,
                   "generatedAt": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")},
                  f, ensure_ascii=False, indent=1)
    print("输出目录:", OUT_DIR)


if __name__ == "__main__":
    main()
