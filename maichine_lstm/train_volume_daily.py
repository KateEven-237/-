# -*- coding: utf-8 -*-
"""日级销量预测：用 1,247 天真实吨位训练（样本量比月度多 20 倍以上）。

产物：model_volume_daily.pth / meta_volume_daily.pkl
用法：python train_volume_daily.py
"""
import os
import pickle
import random
import sys

import numpy as np
import pymysql
import torch
import torch.nn as nn
from sklearn.preprocessing import StandardScaler

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = 42
random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)
DEVICE = "cpu"

LOOKBACK = 7
HIDDEN = 48
EPOCHS = 60
BATCH = 128
LR = 1e-3

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}
FEATURES = ["price", "dow_sin", "dow_cos", "month_sin", "month_cos",
            "vol_lag1", "vol_ma7"]


def load_daily():
    conn = pymysql.connect(**DB)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT v.product, v.quote_date, v.volume_ton,
                   (SELECT AVG(m.price) FROM market_quote m
                     WHERE m.product=v.product AND m.quote_date=v.quote_date
                       AND m.price>0 AND m.price<100) AS price
            FROM market_volume_ton v
            ORDER BY v.product, v.quote_date
        """)
        rows = cur.fetchall()
    conn.close()
    return rows


def build(rows):
    import pandas as pd
    df = pd.DataFrame(rows, columns=["name", "date", "volume", "price"])
    df["date"] = pd.to_datetime(df["date"])
    df["price"] = df["price"].fillna(df.groupby("name")["price"].transform("median")).fillna(1.0)
    df["dow"] = df["date"].dt.dayofweek
    df["month"] = df["date"].dt.month
    df["dow_sin"] = np.sin(2 * np.pi * df["dow"] / 7)
    df["dow_cos"] = np.cos(2 * np.pi * df["dow"] / 7)
    df["month_sin"] = np.sin(2 * np.pi * df["month"] / 12)
    df["month_cos"] = np.cos(2 * np.pi * df["month"] / 12)
    df["vol_lag1"] = df.groupby("name")["volume"].shift(1)
    df["vol_ma7"] = df.groupby("name")["volume"].transform(
        lambda s: s.shift(1).rolling(7, min_periods=1).mean())
    df = df.dropna(subset=["vol_lag1", "vol_ma7"])
    return df


def windows(df):
    names = sorted(df["name"].unique())
    idx = {n: i for i, n in enumerate(names)}
    X, V, Y, prev = [], [], [], []
    for name, g in df.groupby("name"):
        g = g.sort_values("date")
        if len(g) <= LOOKBACK:
            continue
        f = g[FEATURES].values.astype(np.float32)
        y = np.log1p(g["volume"].values.astype(np.float32))
        raw = g["volume"].values.astype(np.float32)
        for i in range(LOOKBACK, len(g)):
            X.append(f[i - LOOKBACK:i])
            V.append(idx[name])
            Y.append(y[i])
            prev.append(float(raw[i - 1]))
    return (np.array(X), np.array(V), np.array(Y), np.array(prev), names)


class Attn(nn.Module):
    def __init__(self, h):
        super().__init__()
        self.fc = nn.Linear(h, 1)

    def forward(self, o):
        w = torch.softmax(self.fc(o).squeeze(-1), dim=1)
        return (o * w.unsqueeze(-1)).sum(1)


class Net(nn.Module):
    def __init__(self, nf, nv):
        super().__init__()
        self.emb = nn.Embedding(nv, 6)
        self.lstm = nn.LSTM(nf + 6, HIDDEN, batch_first=True)
        self.attn = Attn(HIDDEN)
        self.drop = nn.Dropout(0.3)
        self.out = nn.Linear(HIDDEN, 1)

    def forward(self, x, v):
        e = self.emb(v).unsqueeze(1).repeat(1, x.size(1), 1)
        h, _ = self.lstm(torch.cat([x, e], -1))
        return self.out(self.drop(self.attn(h))).squeeze(-1)


def main():
    rows = load_daily()
    print("日级原始记录:", len(rows))
    df = build(rows)
    X, V, Y, prev, names = windows(df)
    print("样本窗口:", len(X), "| 品种:", len(names))

    dates = []
    for name, g in df.groupby("name"):
        g = g.sort_values("date")
        if len(g) <= LOOKBACK:
            continue
        dates.extend(g["date"].values[LOOKBACK:])
    dates = np.array(dates)
    cut = np.quantile(dates.astype("datetime64[D]").astype(int), 0.8)
    tr = dates.astype("datetime64[D]").astype(int) < cut
    va = ~tr
    print("训练:", tr.sum(), "验证:", va.sum())

    sx = StandardScaler().fit(X[tr].reshape(-1, len(FEATURES)))
    sy = StandardScaler().fit(Y[tr].reshape(-1, 1))
    xt = torch.tensor(sx.transform(X[tr].reshape(-1, len(FEATURES))).reshape(-1, LOOKBACK, len(FEATURES)),
                      dtype=torch.float32)
    vt = torch.tensor(V[tr], dtype=torch.long)
    yt = torch.tensor(sy.transform(Y[tr].reshape(-1, 1)), dtype=torch.float32)
    xv = torch.tensor(sx.transform(X[va].reshape(-1, len(FEATURES))).reshape(-1, LOOKBACK, len(FEATURES)),
                      dtype=torch.float32)
    vv = torch.tensor(V[va], dtype=torch.long)

    model = Net(len(FEATURES), len(names))
    opt = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=1e-4)
    lossf = nn.SmoothL1Loss()
    n = len(xt)
    best, best_state = 1e9, None
    for ep in range(1, EPOCHS + 1):
        model.train()
        perm = torch.randperm(n)
        tot = 0.0
        for i in range(0, n, BATCH):
            b = perm[i:i + BATCH]
            opt.zero_grad()
            p = model(xt[b], vt[b])
            loss = lossf(p, yt[b].squeeze(-1))
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            tot += loss.item() * len(b)
        if ep % 5 == 0:
            model.eval()
            with torch.no_grad():
                pv = np.expm1(sy.inverse_transform(model(xv, vv).numpy().reshape(-1, 1)).ravel())
            true = np.expm1(Y[va])
            mae = float(np.mean(np.abs(pv - true)))
            mape = float(np.mean(np.abs(pv - true) / np.clip(true, 1, None)) * 100)
            naive = float(np.mean(np.abs(prev[va] - true)))
            print("ep %2d | loss %.4f | 模型MAE %.1f 吨 (MAPE %.1f%%) | 朴素基线 %.1f 吨"
                  % (ep, tot / n, mae, mape, naive))
            if mae < best:
                best, best_state = mae, {k: v.clone() for k, v in model.state_dict().items()}
    if best_state:
        model.load_state_dict(best_state)
    torch.save({"state": model.state_dict(), "nf": len(FEATURES), "nv": len(names)},
               os.path.join(BASE, "maichine_lstm", "model_volume_daily.pth"))
    with open(os.path.join(BASE, "maichine_lstm", "meta_volume_daily.pkl"), "wb") as f:
        pickle.dump({"scaler_X": sx, "scaler_y": sy, "names": names,
                     "features": FEATURES, "lookback": LOOKBACK}, f)
    print("\n最佳 val MAE = %.1f 吨，已保存 model_volume_daily.pth" % best)


if __name__ == "__main__":
    main()
