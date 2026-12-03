# -*- coding: utf-8 -*-
"""基于真实吨位训练的日级销量预测器。

模型：model_volume_daily.pth（LSTM，7 天窗口，42 个品种）
用法：
    from predict_volume import predict_next
    predict_next("土豆", days=7)
"""
import os
import pickle
from datetime import timedelta

import numpy as np
import pymysql
import torch
import torch.nn as nn

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model_volume_daily.pth")
_META_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "meta_volume_daily.pkl")

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4", "cursorclass": pymysql.cursors.DictCursor}

_state = {}


def _load():
    if _state:
        return _state
    with open(_META_PATH, "rb") as f:
        meta = pickle.load(f)
    ckpt = torch.load(_MODEL_PATH, map_location="cpu")
    nf, nv = ckpt["nf"], ckpt["nv"]

    class Attn(nn.Module):
        def __init__(self, h):
            super().__init__()
            self.fc = nn.Linear(h, 1)

        def forward(self, o):
            w = torch.softmax(self.fc(o).squeeze(-1), dim=1)
            return (o * w.unsqueeze(-1)).sum(1)

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.emb = nn.Embedding(nv, 6)
            self.lstm = nn.LSTM(nf + 6, 48, batch_first=True)
            self.attn = Attn(48)
            self.drop = nn.Dropout(0.3)
            self.out = nn.Linear(48, 1)

        def forward(self, x, v):
            e = self.emb(v).unsqueeze(1).repeat(1, x.size(1), 1)
            h, _ = self.lstm(torch.cat([x, e], -1))
            return self.out(self.drop(self.attn(h))).squeeze(-1)

    model = Net()
    model.load_state_dict(ckpt["state"])
    model.eval()
    _state.update({"model": model, "meta": meta, "names": meta["names"]})
    return _state


def products():
    st = _load()
    return list(st["names"])


def _history(name, limit=60):
    conn = pymysql.connect(**DB)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT v.quote_date AS d, v.volume_ton AS v, AVG(m.price) AS p
            FROM market_volume_ton v
            LEFT JOIN market_quote m
              ON m.product=v.product AND m.quote_date=v.quote_date
             AND m.price>0 AND m.price<100
            WHERE v.product=%s
            GROUP BY v.quote_date, v.volume_ton
            ORDER BY v.quote_date DESC LIMIT %s
        """, (name, limit))
        rows = cur.fetchall()
    conn.close()
    rows.reverse()
    return rows


def _feat(price, dow, month, vol_lag1, vol_ma7):
    return [price,
            np.sin(2 * np.pi * dow / 7), np.cos(2 * np.pi * dow / 7),
            np.sin(2 * np.pi * month / 12), np.cos(2 * np.pi * month / 12),
            vol_lag1, vol_ma7]


def predict_next(name, days=7):
    """返回 [{'date': 'YYYY-MM-DD', 'volume_ton': float}, ...]"""
    st = _load()
    meta, model = st["meta"], st["model"]
    names = st["names"]
    if name not in names:
        raise ValueError("模型里没有该品种：%s" % name)
    vid = names.index(name)
    rows = _history(name, 60)
    if len(rows) < meta["lookback"] + 1:
        raise ValueError("历史数据不足：%d 条" % len(rows))

    vols = [float(r["v"] or 0) for r in rows]
    prices = [float(r["p"] or 1.0) for r in rows]
    last_date = rows[-1]["d"]

    out = []
    cur_date = last_date
    for _ in range(days):
        cur_date = cur_date + timedelta(days=1)
        window = []
        for k in range(meta["lookback"], 0, -1):
            idx = len(vols) - k
            d = rows[idx]["d"] if idx < len(rows) else cur_date
            lag1 = vols[idx - 1] if idx >= 1 else vols[0]
            ma7 = float(np.mean(vols[max(0, idx - 7):idx] or [vols[0]]))
            window.append(_feat(prices[idx], d.weekday(), d.month, lag1, ma7))
        x = np.array([window], dtype=np.float32)
        x = meta["scaler_X"].transform(x.reshape(-1, len(meta["features"]))).reshape(
            1, meta["lookback"], len(meta["features"]))
        with torch.no_grad():
            y = model(torch.tensor(x, dtype=torch.float32), torch.tensor([vid], dtype=torch.long))
        ton = float(np.expm1(meta["scaler_y"].inverse_transform(y.numpy().reshape(-1, 1)).ravel())[0])
        ton = max(0.0, round(ton, 1))
        out.append({"date": cur_date.strftime("%Y-%m-%d"), "volume_ton": ton})
        vols.append(ton)
        prices.append(prices[-1])
        rows.append({"d": cur_date, "v": ton, "p": prices[-1]})
    return out


if __name__ == "__main__":
    print("模型品种数:", len(products()))
    for p in ("土豆", "青椒", "番茄"):
        if p in products():
            print(p, predict_next(p, 5))
