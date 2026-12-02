# -*- coding: utf-8 -*-
"""iTransformer（ICLR 2024）全局多变量预测：销量与价格联合建模。

纯 PyTorch 实现，核心思想"变量即 token"：
  输入每品种过去 24 个月的 4 个变量（销量/价格/订单/热度），
  变量维自注意力显式建模变量间关系，时间维 FFN 学习季节与趋势；
  输出未来 12 个月销量与价格，分位数损失（0.1/0.5/0.9）直接给出 80% 区间。

数据策略：71 个品种全局训练（单品种仅 72 期，不足以独立训练），
品种内 log1p + z-score 标准化（统计量取自训练段，预测后反变换）。
训练目标月 ≤2025-12，验证评估全部落在 2026 年，与旧模型口径一致。
"""
import os

import numpy as np
import pandas as pd
import torch
from torch import nn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_CSV = os.path.join(ROOT, "localData", "vegetable_monthly.csv")
MODEL_PT = os.path.join(ROOT, "localData", "itransformer.pt")

LOOKBACK = 24
HORIZON = 12
VARS = ["volume", "avgPrice", "orders", "popularity"]
LOG_VARS = {"volume", "avgPrice", "orders"}  # 右偏变量先做 log1p
TARGET_IDX = {"volume": 0, "avgPrice": 1}  # 预测目标在 VARS 中的位置
AUX_WEIGHT = 0.2  # 非目标变量（订单/热度）的辅助损失权重
TRAIN_END = 59  # 2025-12 在 72 个月（2021-01 起）序列中的下标
QUANTILES = (0.1, 0.5, 0.9)


def load_data():
    df = pd.read_csv(DATA_CSV, encoding="utf-8-sig")
    df["name"] = df["name"].astype(str).str.strip()
    df["ym"] = pd.to_datetime(df["ym"] + "-01")
    return df.sort_values(["name", "ym"]).reset_index(drop=True)


class _Block(nn.Module):
    """Pre-Norm Transformer 块：注意力作用于变量维，FFN 作用于时间特征维。"""

    def __init__(self, d_model, n_heads, d_ff, dropout):
        super().__init__()
        self.norm1 = nn.LayerNorm(d_model)
        self.attn = nn.MultiheadAttention(d_model, n_heads, dropout=dropout, batch_first=True)
        self.norm2 = nn.LayerNorm(d_model)
        self.ff = nn.Sequential(
            nn.Linear(d_model, d_ff), nn.GELU(), nn.Dropout(dropout), nn.Linear(d_ff, d_model)
        )
        self.drop = nn.Dropout(dropout)

    def forward(self, x):
        h = self.norm1(x)
        a, _ = self.attn(h, h, h, need_weights=False)
        x = x + self.drop(a)
        return x + self.drop(self.ff(self.norm2(x)))


class ITransformer(nn.Module):
    def __init__(self, n_vars=len(VARS), lookback=LOOKBACK, horizon=HORIZON,
                 d_model=64, n_heads=4, e_layers=2, d_ff=128, dropout=0.1):
        super().__init__()
        self.horizon = horizon
        self.n_vars = n_vars
        self.embed = nn.Linear(lookback, d_model)  # 每个变量的整段序列 -> 1 个 token
        self.blocks = nn.ModuleList([_Block(d_model, n_heads, d_ff, dropout) for _ in range(e_layers)])
        self.head = nn.Linear(d_model, horizon * len(QUANTILES))

    def forward(self, x):  # x: (B, LOOKBACK, n_vars)
        z = self.embed(x.permute(0, 2, 1))  # (B, n_vars, d_model)
        for b in self.blocks:
            z = b(z)
        out = self.head(z)  # (B, n_vars, H*3)
        return out.view(x.size(0), self.n_vars, self.horizon, len(QUANTILES))


def _pinball(pred, true, q):
    diff = true - pred
    return torch.max(q * diff, (q - 1) * diff).mean()


def _loss(out, y):
    """out: (B,V,H,3)，y: (B,H,V)。目标变量权重 1，辅助变量 AUX_WEIGHT。"""
    total = 0.0
    for v in range(len(VARS)):
        w = 1.0 if v in TARGET_IDX.values() else AUX_WEIGHT
        for qi, q in enumerate(QUANTILES):
            total = total + w * _pinball(out[:, v, :, qi], y[:, :, v], q)
    return total


def _series_arrays(df):
    """每品种 -> 标准化后的 (72,4) 序列及反变换参数。"""
    pack = {}
    for name, g in df.groupby("name"):
        g = g.sort_values("ym").reset_index(drop=True)
        raw = g[VARS].astype(float).values
        lv = raw.copy()
        for j, v in enumerate(VARS):
            if v in LOG_VARS:
                lv[:, j] = np.log1p(np.clip(raw[:, j], 0, None))
        train_seg = lv[:TRAIN_END + 1]
        mu = train_seg.mean(axis=0)
        sd = train_seg.std(axis=0) + 1e-6
        pack[name] = {
            "g": g, "raw": raw, "mu": mu, "sd": sd,
            "z": ((lv - mu) / sd).astype(np.float32),
        }
    return pack


def _make_windows(pack, origins):
    """返回输入/目标张量及每个窗口的 (品种, origin, 2026 年起点) 元信息。"""
    X, Y, meta = [], [], []
    for name, p in pack.items():
        z = p["z"]
        for o in origins:
            X.append(z[o - LOOKBACK + 1:o + 1])
            Y.append(z[o + 1:o + 1 + HORIZON])
            meta.append((name, o, max(0, TRAIN_END + 1 - (o + 1))))
    return torch.tensor(np.array(X)), torch.tensor(np.array(Y)), meta


def _invert(arr, mu, sd, var_idx):
    """标准化空间 -> 原始量纲。"""
    v = arr * sd[var_idx] + mu[var_idx]
    if VARS[var_idx] in LOG_VARS:
        v = np.expm1(v)
    return np.clip(v, 0, None)


def build_forecasts(df=None, seed=42, max_epochs=500, patience=60, lr=1e-3,
                    n_seeds=3, verbose=True):
    """训练 iTransformer（多种子集成）并返回 forecasts.json 完整 payload。"""
    if df is None:
        df = load_data()
    torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))

    pack = _series_arrays(df)
    n = len(next(iter(pack.values()))["z"])
    train_origins = range(LOOKBACK - 1, TRAIN_END - HORIZON + 1)  # 23..47
    val_origins = range(TRAIN_END - HORIZON + 1, TRAIN_END + 1)   # 48..59

    Xtr, Ytr, _ = _make_windows(pack, train_origins)
    Xva, Yva, va_meta = _make_windows(pack, val_origins)
    if verbose:
        print("训练窗口: %d | 验证窗口: %d | 品种: %d" % (len(Xtr), len(Xva), len(pack)))

    def wape_of(out, target_filter=None):
        """反变换 WAPE（仅 2026 年预测点）。out: (N,V,H,3)。"""
        wapes = {}
        for t, vidx in TARGET_IDX.items():
            ps, ts = [], []
            for i, (name, o, cut) in enumerate(va_meta):
                p = pack[name]
                ps.append(_invert(out[i, vidx, cut:, 1], p["mu"], p["sd"], vidx))
                ts.append(p["raw"][o + 1 + cut:o + 1 + HORIZON, vidx])
            pred = np.concatenate(ps)
            true = np.concatenate(ts)
            wapes[t] = float(np.sum(np.abs(pred - true)) / max(np.sum(np.abs(true)), 1e-9))
        return wapes

    def train_one(s):
        torch.manual_seed(s)
        np.random.seed(s)
        model = ITransformer()
        opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-4)
        best_score, best_state, bad = float("inf"), None, 0
        bs = 64
        for epoch in range(max_epochs):
            model.train()
            perm = torch.randperm(len(Xtr))
            for i in range(0, len(Xtr), bs):
                idx = perm[i:i + bs]
                opt.zero_grad()
                loss = _loss(model(Xtr[idx]), Ytr[idx])
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
            model.eval()
            with torch.no_grad():
                w = wape_of(model(Xva).numpy())
            score = (w["volume"] + w["avgPrice"]) / 2
            if score < best_score - 1e-5:
                best_score, bad = score, 0
                best_state = {k: v.clone() for k, v in model.state_dict().items()}
            else:
                bad += 1
            if verbose and epoch % 40 == 0:
                print("种子 %d epoch %d | val WAPE 销量 %.4f 价格 %.4f" % (s, epoch, w["volume"], w["avgPrice"]))
            if bad >= patience:
                break
        if verbose:
            print("种子 %d 最优平均 WAPE %.4f" % (s, best_score))
        return best_state

    states = [train_one(seed + i) for i in range(n_seeds)]
    model = ITransformer()

    def ensemble_out(X):
        outs = []
        for st in states:
            model.load_state_dict(st)
            model.eval()
            with torch.no_grad():
                outs.append(model(X).numpy())
        return np.mean(outs, axis=0)  # 标准化空间取均值，再统一反变换

    # ---- 验证集集成评估（仅统计落在 2026 年的预测点）----
    va_out = ensemble_out(Xva)
    w = wape_of(va_out)
    metrics = {}
    for t in TARGET_IDX:
        vidx = TARGET_IDX[t]
        ps, ts = [], []
        for i, (name, o, cut) in enumerate(va_meta):
            p = pack[name]
            ps.append(_invert(va_out[i, vidx, cut:, 1], p["mu"], p["sd"], vidx))
            ts.append(p["raw"][o + 1 + cut:o + 1 + HORIZON, vidx])
        pred = np.concatenate(ps)
        true = np.concatenate(ts)
        mape = float(np.mean(np.abs(pred - true) / np.maximum(np.abs(true), 1e-9)))
        ss_res = float(np.sum((pred - true) ** 2))
        ss_tot = float(np.sum((true - true.mean()) ** 2))
        metrics[t] = {
            "wape": round(w[t], 4),
            "mae": round(float(np.mean(np.abs(pred - true))), 2),
            "rmse": round(float(np.sqrt(np.mean((pred - true) ** 2))), 2),
            "mape": round(mape, 4),
            "r2": round(1 - ss_res / max(ss_tot, 1e-9), 4),
            "trainRows": int(len(Xtr)), "testRows": int(len(pred)),
        }
    if verbose:
        print("集体验证指标:", metrics)

    # ---- 最终预测：用每品种最后 24 个月，输出未来 12 个月 ----
    Xall, names = [], []
    for name, p in pack.items():
        Xall.append(p["z"][n - LOOKBACK:n])
        names.append(name)
    with torch.no_grad():
        out = ensemble_out(torch.tensor(np.array(Xall)))  # (N,V,12,3)

    series = {}
    for i, name in enumerate(names):
        p = pack[name]
        g = p["g"]
        origin = g["ym"].iloc[-1]
        fc = {t: [] for t in TARGET_IDX}
        for h in range(HORIZON):
            tm = origin + pd.DateOffset(months=h + 1)
            for t, vidx in TARGET_IDX.items():
                q = _invert(out[i, vidx, h, :], p["mu"], p["sd"], vidx)
                lo, mid, hi = sorted(float(x) for x in q)
                if t == "avgPrice":
                    fc[t].append({"ym": tm.strftime("%Y-%m"), "value": round(mid, 2),
                                  "low": round(lo, 2), "high": round(hi, 2)})
                else:
                    fc[t].append({"ym": tm.strftime("%Y-%m"), "value": int(round(mid)),
                                  "low": int(round(lo)), "high": int(round(hi))})
        history = [
            {"ym": g["ym"].iloc[k].strftime("%Y-%m"),
             "price": round(float(g["avgPrice"].iloc[k]), 2),
             "volume": int(round(float(g["volume"].iloc[k])))}
            for k in range(max(0, len(g) - 24), len(g))
        ]
        series[name] = {
            "category": g["category"].iloc[0],
            "history": history,
            "volumeForecast": fc["volume"],
            "priceForecast": fc["avgPrice"],
        }

    torch.save({"state_dicts": states,
                "config": {"lookback": LOOKBACK, "horizon": HORIZON, "vars": VARS,
                           "d_model": 64, "n_heads": 4, "e_layers": 2, "d_ff": 128},
                "metrics": metrics}, MODEL_PT)

    return {
        "generatedAt": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "horizon": HORIZON,
        "model": "iTransformer (ICLR 2024)",
        "metrics": {"volume": metrics["volume"], "price": metrics["avgPrice"]},
        "series": series,
    }


if __name__ == "__main__":
    import json
    payload = build_forecasts()
    out = os.path.join(ROOT, "localData", "forecasts.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print("输出:", out)
