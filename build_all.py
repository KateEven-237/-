# -*- coding: utf-8 -*-
"""一键构建：训练 iTransformer 销量/价格联合模型、生成预测与种植推荐。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from models.itransformer import load_data, build_forecasts  # noqa: E402
from planting_recommend import model as recommend_model  # noqa: E402

OUT_FC = os.path.join(ROOT, "localData", "json", "forecasts.json")
OUT_REC = os.path.join(ROOT, "localData", "json", "recommendations.json")


def main():
    df = load_data()
    print("训练 iTransformer 销量/价格联合模型（3 种子集成）...")
    payload = build_forecasts(df)
    print("销量:", payload["metrics"]["volume"])
    print("价格:", payload["metrics"]["price"])
    with open(OUT_FC, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

    print("生成种植推荐...")
    rec = recommend_model.build(df, payload)
    with open(OUT_REC, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    top = rec["items"][:5]
    print("推荐前5:", ", ".join("%s(%.2f)" % (x["name"], x["score"]) for x in top))
    print("输出:", OUT_FC, "|", OUT_REC)


if __name__ == "__main__":
    main()
