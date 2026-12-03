# -*- coding: utf-8 -*-
"""样本外检验：只用 2022 年之前的数据训练，预测 2022 年，与真实吨位对比。"""
import json
import os
import sys

import numpy as np
import pandas as pd
import pymysql
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from infer_volume import DB, FEATS, explode, features, load  # noqa: E402


def main():
    df = load()
    price = explode(df, "top_price", "price").rename(columns={"value": "price"})
    ton = explode(df, "top_ton", "ton").rename(columns={"value": "ton"})
    fe = features(df)

    tr = ton.merge(price, on=["d", "rank"], how="inner", suffixes=("", "_p"))
    for _c in ("name_p", "name_x", "name_y"):
        if _c in tr.columns:
            tr = tr.drop(columns=[_c])
    tr = tr.merge(fe, on="d", how="left")
    tr["price_rel"] = tr["price"] / tr["avg_arith"].replace(0, np.nan)
    tr = tr[tr["ton"] > 0].copy()
    for c in FEATS:
        tr[c] = pd.to_numeric(tr[c], errors="coerce")
    med = tr[FEATS].median()
    tr[FEATS] = tr[FEATS].fillna(med)
    tr["y"] = np.log1p(tr["ton"])

    train = tr[tr["d"] < "2022-01-01"]
    test = tr[(tr["d"] >= "2022-01-01") & (tr["d"] < "2023-01-01")]
    print("训练(<=2021):", len(train), "| 2022 检验:", len(test), "| 品种:", test["name"].nunique())

    model = HistGradientBoostingRegressor(max_depth=6, max_iter=400,
                                          learning_rate=0.06, random_state=42)
    model.fit(train[FEATS], train["y"])
    pred = np.expm1(model.predict(test[FEATS]))
    mae = mean_absolute_error(test["ton"], pred)
    mape = float(np.mean(np.abs(pred - test["ton"]) / np.clip(test["ton"], 1, None)) * 100)
    med_by_name = train.groupby("name")["ton"].median()
    base = test["name"].map(med_by_name).fillna(train["ton"].median())
    print("2022 样本外：模型 MAE %.1f 吨 / MAPE %.1f%% | 中位数基线 MAE %.1f 吨"
          % (mae, mape, mean_absolute_error(test["ton"], base)))

    # 按名次看误差
    test2 = test.copy()
    test2["pred"] = pred
    g = test2.groupby("rank").apply(lambda x: pd.Series({
        "n": len(x),
        "真实均值": x["ton"].mean(),
        "预测均值": x["pred"].mean(),
        "MAE": np.mean(np.abs(x["pred"] - x["ton"])),
    }))
    print("\n按名次的误差：")
    print(g.round(1).to_string())

    # 主要品种误差
    g2 = test2.groupby("name").apply(lambda x: pd.Series({
        "n": len(x),
        "真实均值": x["ton"].mean(),
        "预测均值": x["pred"].mean(),
        "MAPE%": np.mean(np.abs(x["pred"] - x["ton"]) / np.clip(x["ton"], 1, None)) * 100,
    })).sort_values("n", ascending=False).head(10)
    print("\n主要品种：")
    print(g2.round(1).to_string())

    # 月度总量对比
    test2["ym"] = test2["d"].dt.strftime("%Y-%m")
    m = test2.groupby("ym").agg(真实=("ton", "sum"), 预测=("pred", "sum"))
    m["误差%"] = (m["预测"] - m["真实"]).abs() / m["真实"] * 100
    print("\n2022 各月总量对比（吨）：")
    print(m.round(0).to_string())


if __name__ == "__main__":
    main()
