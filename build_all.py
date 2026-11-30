# -*- coding: utf-8 -*-
"""一键构建：训练销量/价格模型、生成预测与种植推荐。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ml_core.forecast import load_data  # noqa: E402
from sales_forecast import model as sales_model  # noqa: E402
from market_forecast import model as market_model  # noqa: E402
from planting_recommend import model as recommend_model  # noqa: E402

OUT_FC = os.path.join(ROOT, "localData", "forecasts.json")
OUT_REC = os.path.join(ROOT, "localData", "recommendations.json")


def merge_series(vol, price):
    series = {}
    for name, v in vol["series"].items():
        p = price["series"].get(name, {})
        series[name] = {
            "category": v["category"],
            "history": v["history"],
            "volumeForecast": v["forecast"],
            "priceForecast": p.get("forecast", []),
        }
    return series


def main():
    df = load_data()
    print("训练销量模型...")
    vol = sales_model.build(df)
    print("销量:", vol["metrics"])
    print("训练价格模型...")
    price = market_model.build(df)
    print("价格:", price["metrics"])

    payload = {
        "generatedAt": pd_now(),
        "horizon": 12,
        "metrics": {"volume": vol["metrics"], "price": price["metrics"]},
        "residualStd": {"volume": vol["residualStd"], "price": price["residualStd"]},
        "series": merge_series(vol, price),
    }
    with open(OUT_FC, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

    print("生成种植推荐...")
    rec = recommend_model.build(df, payload)
    with open(OUT_REC, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    top = rec["items"][:5]
    print("推荐前5:", ", ".join("%s(%.2f)" % (x["name"], x["score"]) for x in top))
    print("输出:", OUT_FC, "|", OUT_REC)


def pd_now():
    import pandas as pd
    return pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")


if __name__ == "__main__":
    main()
