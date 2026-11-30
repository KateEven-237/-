# -*- coding: utf-8 -*-
"""共享预测核心：全局多步回归（sklearn HistGradientBoosting）。"""
import os
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_CSV = os.path.join(ROOT, "localData", "vegetable_monthly.csv")
MAX_H = 12
LOOKBACK = 12

FEATURES = [
    "vegId", "horizon", "monthSin", "monthCos",
    "lag1", "lag3", "lag6", "lag12",
    "rollMean3", "rollMean6", "rollMean12", "rollStd6",
    "lastPrice", "lastVolume", "lastOrders", "lastPopularity", "yearIndex",
]


def load_data():
    df = pd.read_csv(DATA_CSV, encoding="utf-8-sig")
    df["name"] = df["name"].astype(str).str.strip()
    df["ym"] = pd.to_datetime(df["ym"] + "-01")
    df = df.sort_values(["name", "ym"]).reset_index(drop=True)
    df["vegId"] = pd.factorize(df["name"])[0]
    return df


def _build(df, target):
    X, y, tgt_ym, names = [], [], [], []
    for name, g in df.groupby("name"):
        g = g.sort_values("ym").reset_index(drop=True)
        v = g[target].astype(float).values
        n = len(g)
        if n <= LOOKBACK + 1:
            continue
        for i in range(LOOKBACK, n):
            for h in range(1, min(MAX_H, n - 1 - i) + 1):
                j = i + h
                tm = g["ym"].iloc[j]
                win = v[i - LOOKBACK + 1:i + 1]
                X.append([
                    int(g["vegId"].iloc[i]), h,
                    np.sin(2 * np.pi * tm.month / 12), np.cos(2 * np.pi * tm.month / 12),
                    v[i], v[i - 2], v[i - 5], v[i - 11],
                    win[-3:].mean(), win[-6:].mean(), win.mean(), win[-6:].std(),
                    float(g["avgPrice"].iloc[i]), float(g["volume"].iloc[i]),
                    float(g["orders"].iloc[i]), float(g["popularity"].iloc[i]),
                    i,
                ])
                y.append(float(v[j]))
                tgt_ym.append(tm)
                names.append(name)
    X = pd.DataFrame(X, columns=FEATURES)
    X["vegId"] = X["vegId"].astype(int)
    return X, np.array(y), pd.Series(tgt_ym), np.array(names)


def forecast_target(df, target, seed=42):
    X, y, tgt_ym, names = _build(df, target)
    train_mask = tgt_ym <= pd.Timestamp("2025-12-01")
    test_mask = tgt_ym >= pd.Timestamp("2026-01-01")
    if train_mask.sum() < 500:
        raise RuntimeError("训练样本不足: %d" % int(train_mask.sum()))

    model = HistGradientBoostingRegressor(
        max_iter=300, learning_rate=0.06, max_depth=6, l2_regularization=1.0,
        min_samples_leaf=20, random_state=seed,
        categorical_features=np.array([f == "vegId" for f in FEATURES]),
    )
    model.fit(X[train_mask], y[train_mask])

    pred_test = model.predict(X[test_mask])
    true_test = y[test_mask]
    wape = float(np.sum(np.abs(pred_test - true_test)) / max(np.sum(np.abs(true_test)), 1e-9))
    mae = float(np.mean(np.abs(pred_test - true_test)))
    rmse = float(np.sqrt(np.mean((pred_test - true_test) ** 2)))
    resid_std = []
    horizons = X.loc[test_mask, "horizon"].values
    for h in range(1, MAX_H + 1):
        m = horizons == h
        resid_std.append(float(np.std(pred_test[m] - true_test[m])) if m.sum() > 3 else float(np.std(pred_test - true_test)))

    # 用最近一个月作为起点，预测未来 12 个月
    series = {}
    for name, g in df.groupby("name"):
        g = g.sort_values("ym").reset_index(drop=True)
        v = g[target].astype(float).values
        i = len(g) - 1
        origin = g["ym"].iloc[i]
        win = v[i - LOOKBACK + 1:i + 1]
        base = {
            "vegId": int(g["vegId"].iloc[i]),
            "monthSin": 0, "monthCos": 0,
            "lag1": v[i], "lag3": v[i - 2], "lag6": v[i - 5], "lag12": v[i - 11],
            "rollMean3": win[-3:].mean(), "rollMean6": win[-6:].mean(),
            "rollMean12": win.mean(), "rollStd6": win[-6:].std(),
            "lastPrice": float(g["avgPrice"].iloc[i]), "lastVolume": float(g["volume"].iloc[i]),
            "lastOrders": float(g["orders"].iloc[i]), "lastPopularity": float(g["popularity"].iloc[i]),
            "yearIndex": i,
            "horizon": 1,
        }
        fc_rows, Xh = [], []
        for h in range(1, MAX_H + 1):
            tm = origin + pd.DateOffset(months=h)
            row = dict(base)
            row["horizon"] = h
            row["monthSin"] = np.sin(2 * np.pi * tm.month / 12)
            row["monthCos"] = np.cos(2 * np.pi * tm.month / 12)
            Xh.append([row[f] for f in FEATURES])
            fc_rows.append(tm)
        preds = model.predict(pd.DataFrame(Xh, columns=FEATURES))
        forecast = []
        for h, (tm, p) in enumerate(zip(fc_rows, preds), start=1):
            s = resid_std[h - 1]
            val = max(float(p), 0.0)
            forecast.append({
                "ym": tm.strftime("%Y-%m"),
                "value": round(val, 2) if target == "avgPrice" else int(round(val)),
                "low": round(max(0.0, val - 1.28 * s), 2) if target == "avgPrice" else int(round(max(0.0, val - 1.28 * s))),
                "high": round(val + 1.28 * s, 2) if target == "avgPrice" else int(round(val + 1.28 * s)),
            })
        history = [
            {"ym": g["ym"].iloc[k].strftime("%Y-%m"),
             "price": round(float(g["avgPrice"].iloc[k]), 2),
             "volume": int(round(float(g["volume"].iloc[k])))}
            for k in range(max(0, len(g) - 24), len(g))
        ]
        series[name] = {
            "category": g["category"].iloc[0],
            "history": history,
            "forecast": forecast,
        }

    return {
        "target": target,
        "metrics": {"wape": round(wape, 4), "mae": round(mae, 2), "rmse": round(rmse, 2),
                    "trainRows": int(train_mask.sum()), "testRows": int(test_mask.sum())},
        "residualStd": [round(s, 3) for s in resid_std],
        "series": series,
    }
