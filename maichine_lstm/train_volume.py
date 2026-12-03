# -*- coding: utf-8 -*-
"""用「真实成交量（吨）+ 真实价格」重训销量预测 LSTM。

数据来源（全部真实、可回溯）：
  market_volume_ton  重庆双福日报「批发量前十（吨）」，2017-06 ~ 2021-12
  market_quote       同期的品种价格（元/斤）

模型：Embedding + LSTM + Attention，双输出（成交量 / 价格），与项目原架构一致。
产物：
  model_volume.pth   模型权重 + 配置
  meta_volume.pkl    scaler / 品种表 / 特征名 / lookback
"""
import os
import pickle
import random
import sys
import time

import numpy as np
import pymysql
import torch
import torch.nn as nn
from sklearn.preprocessing import LabelEncoder, StandardScaler
from torch.utils.data import DataLoader, Dataset

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "system.settings")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

SEED = 42
random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

LOOKBACK = 6
HIDDEN = 64
EMBED_DIM = 8
EPOCHS = 150
BATCH = 32
LR = 1e-3
DROPOUT = 0.35

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

FEATURES = ["avg_price", "min_price", "max_price", "vol_lag1", "days",
            "month_sin", "month_cos", "year_norm"]


# ---------------------------------------------------------------- 数据
def load_monthly():
    """品种 × 月份：成交量(吨) 与 价格。"""
    conn = pymysql.connect(**DB)
    vol = {}
    with conn.cursor() as cur:
        cur.execute("""
            SELECT product, DATE_FORMAT(quote_date,'%Y-%m') ym,
                   SUM(volume_ton), COUNT(*)
            FROM market_volume_ton
            GROUP BY product, ym
        """)
        for p, ym, ton, days in cur.fetchall():
            vol[(p, ym)] = (float(ton or 0), int(days or 0))

        price = {}
        cur.execute("""
            SELECT product, DATE_FORMAT(quote_date,'%Y-%m') ym,
                   AVG(price), MIN(price), MAX(price)
            FROM market_quote
            WHERE price > 0 AND price < 100 AND CHAR_LENGTH(product) >= 2
            GROUP BY product, ym
        """)
        for p, ym, a, mi, ma in cur.fetchall():
            price[(p, ym)] = (float(a), float(mi), float(ma))
    conn.close()

    rows = []
    for (p, ym), (ton, days) in vol.items():
        pr = price.get((p, ym))
        if not pr:
            continue
        rows.append((p, ym, pr[0], pr[1], pr[2], ton, days))
    rows.sort(key=lambda r: (r[0], r[1]))
    return rows


def build_frame(rows):
    import pandas as pd
    df = pd.DataFrame(rows, columns=["name", "ym", "avg_price", "min_price",
                                     "max_price", "volume", "days"])
    df["year"] = df["ym"].str[:4].astype(int)
    df["month"] = df["ym"].str[5:7].astype(int)
    df["month_sin"] = np.sin(2 * np.pi * df["month"] / 12)
    df["month_cos"] = np.cos(2 * np.pi * df["month"] / 12)
    df["year_norm"] = df["year"] - df["year"].min()
    df["vol_lag1"] = df.groupby("name")["volume"].shift(1)
    df = df.dropna(subset=["vol_lag1"])
    return df


def make_windows(df, le, lookback):
    """按品种均值归一化：目标 = log1p(当月量 / 该品种均值)，消除量级差异。"""
    means = df.groupby("name")["volume"].mean().to_dict()
    X, veg, yv, yp, prev, mvec = [], [], [], [], [], []
    for name, g in df.groupby("name"):
        g = g.sort_values("ym")
        if len(g) <= lookback:
            continue
        m = float(means.get(name) or 1.0) or 1.0
        feat = g[FEATURES].values.astype(np.float32)
        ratio = (g["volume"].values.astype(np.float32) / m)
        vol = np.log1p(ratio)
        price = g["avg_price"].values.astype(np.float32)
        vid = le.transform([name])[0]
        for i in range(lookback, len(g)):
            X.append(feat[i - lookback:i])
            veg.append(vid)
            yv.append(vol[i])
            yp.append(price[i])
            prev.append(float(g["volume"].values[i - 1]))
            mvec.append(m)
    return (np.array(X, dtype=np.float32), np.array(veg, dtype=np.int64),
            np.array(yv, dtype=np.float32), np.array(yp, dtype=np.float32),
            np.array(prev, dtype=np.float32), np.array(mvec, dtype=np.float32))


# ---------------------------------------------------------------- 模型
class Attention(nn.Module):
    def __init__(self, hidden):
        super().__init__()
        self.fc = nn.Linear(hidden, 1)

    def forward(self, out):
        w = torch.softmax(self.fc(out).squeeze(-1), dim=1)
        return (out * w.unsqueeze(-1)).sum(dim=1)


class VolLSTM(nn.Module):
    def __init__(self, n_feat, n_veg):
        super().__init__()
        self.emb = nn.Embedding(n_veg, EMBED_DIM)
        self.lstm = nn.LSTM(n_feat + EMBED_DIM, HIDDEN, batch_first=True)
        self.attn = Attention(HIDDEN)
        self.drop = nn.Dropout(DROPOUT)
        self.out_vol = nn.Linear(HIDDEN, 1)
        self.out_price = nn.Linear(HIDDEN, 1)

    def forward(self, x, veg):
        e = self.emb(veg).unsqueeze(1).repeat(1, x.size(1), 1)
        h, _ = self.lstm(torch.cat([x, e], dim=-1))
        ctx = self.attn(h)
        ctx = self.drop(ctx)
        return self.out_vol(ctx).squeeze(-1), self.out_price(ctx).squeeze(-1)


class DS(Dataset):
    def __init__(self, X, veg, yv, yp):
        self.X, self.veg, self.yv, self.yp = X, veg, yv, yp

    def __len__(self):
        return len(self.X)

    def __getitem__(self, i):
        return self.X[i], self.veg[i], self.yv[i], self.yp[i]


def main():
    rows = load_monthly()
    print("月度样本:", len(rows), "| 品种:", len({r[0] for r in rows}))
    df = build_frame(rows)
    print("建模行数:", len(df), "| 月份范围:", df["ym"].min(), "~", df["ym"].max())

    le = LabelEncoder()
    le.fit(sorted(df["name"].unique()))
    X, veg, yv, yp, prev_vol, mean_vec = make_windows(df, le, LOOKBACK)
    print("训练窗口:", len(X), "| 品种数:", len(le.classes_))

    # 按时间切分：最后 20% 的月份做验证
    cut = sorted(df["ym"].unique())[int(len(sorted(df["ym"].unique())) * 0.8)]
    idx = df.reset_index(drop=True)
    ym_list = []
    for name, g in df.groupby("name"):
        g = g.sort_values("ym")
        if len(g) <= LOOKBACK:
            continue
        ym_list.extend(g["ym"].values[LOOKBACK:])
    ym_arr = np.array(ym_list)
    train_mask = ym_arr < cut
    val_mask = ~train_mask
    print("切分点:", cut, "| 训练:", train_mask.sum(), "验证:", val_mask.sum())

    sx = StandardScaler().fit(X[train_mask].reshape(-1, len(FEATURES)))
    syv = StandardScaler().fit(yv[train_mask].reshape(-1, 1))
    syp = StandardScaler().fit(yp[train_mask].reshape(-1, 1))

    def prep(mask):
        x = sx.transform(X[mask].reshape(-1, len(FEATURES))).reshape(-1, LOOKBACK, len(FEATURES))
        return (torch.tensor(x, dtype=torch.float32),
                torch.tensor(veg[mask], dtype=torch.long))

    Xtr, Vtr = prep(train_mask)
    ytr_v = torch.tensor(syv.transform(yv[train_mask].reshape(-1, 1)), dtype=torch.float32)
    ytr_p = torch.tensor(syp.transform(yp[train_mask].reshape(-1, 1)), dtype=torch.float32)
    Xva, Vva = prep(val_mask)
    yva_v, yva_p = yv[val_mask], yp[val_mask]

    model = VolLSTM(len(FEATURES), len(le.classes_)).to(DEVICE)
    opt = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=1e-4)
    lossf = nn.SmoothL1Loss()
    train_dl = DataLoader(DS(Xtr, Vtr, ytr_v, ytr_p), batch_size=BATCH, shuffle=True)

    best = 1e9
    best_state = None
    for ep in range(1, EPOCHS + 1):
        model.train()
        tot = 0.0
        for xb, vb, yvb, ypb in train_dl:
            xb, vb = xb.to(DEVICE), vb.to(DEVICE)
            yvb, ypb = yvb.to(DEVICE).squeeze(-1), ypb.to(DEVICE).squeeze(-1)
            opt.zero_grad()
            pv, pp = model(xb, vb)
            loss = lossf(pv, yvb) + 0.5 * lossf(pp, ypb)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            tot += loss.item() * len(xb)
        if ep % 10 == 0 or ep == 1:
            model.eval()
            with torch.no_grad():
                pv, _ = model(Xva.to(DEVICE), Vva.to(DEVICE))
                pv = np.expm1(syv.inverse_transform(pv.cpu().numpy().reshape(-1, 1)).ravel()) * mean_vec[val_mask]
            true_ton = np.expm1(yva_v) * mean_vec[val_mask]
            mae = float(np.mean(np.abs(pv - true_ton)))
            mape = float(np.mean(np.abs(pv - true_ton) / np.clip(true_ton, 1, None)) * 100)
            naive = float(np.mean(np.abs(prev_vol[val_mask] - true_ton)))
            print("epoch %3d | loss %.4f | 模型MAE %.0f 吨 (MAPE %.0f%%) | 朴素基线MAE %.0f 吨"
                  % (ep, tot / len(Xtr), mae, mape, naive))
            if mae < best:
                best = mae
                best_state = {k: v.clone() for k, v in model.state_dict().items()}

    if best_state:
        model.load_state_dict(best_state)
    torch.save({"state": model.state_dict(),
                "n_feat": len(FEATURES), "n_veg": len(le.classes_)},
               os.path.join(BASE, "maichine_lstm", "model_volume.pth"))
    with open(os.path.join(BASE, "maichine_lstm", "meta_volume.pkl"), "wb") as f:
        pickle.dump({"scaler_X": sx, "scaler_y_vol": syv, "scaler_y_price": syp,
                     "label_encoder": le, "features": FEATURES, "lookback": LOOKBACK,
                     "last_ym": df["ym"].max()}, f)
    print("\n训练完成，最佳 val MAE = %.1f 吨" % best)
    print("已保存 model_volume.pth / meta_volume.pkl")


if __name__ == "__main__":
    main()
