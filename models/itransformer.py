# -*- coding: utf-8 -*-
import os

import numpy as np
import pandas as pd
import torch
from torch import nn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_CSV = os.path.join(ROOT, "localData", "vegetable_monthly.csv")
MODEL_DIR = os.path.join(ROOT, "models")
MODEL_PT = os.path.join(MODEL_DIR, "itransformer.pt")
TRAIN_FIG = os.path.join(MODEL_DIR, "training_report.png")  # 训练/验证曲线输出

LOOKBACK = 24   # 输入窗口：过去 24 个月
HORIZON = 12    # 输出窗口：未来 12 个月
VARS = ["volume", "avgPrice", "orders", "popularity"]
LOG_VARS = {"volume", "avgPrice", "orders"}  # 右偏比较严重，先 log1p 压一下
TARGET_IDX = {"volume": 0, "avgPrice": 1}    # 真正要预测的两个变量
AUX_WEIGHT = 0.2                             # 订单量和热度只当辅助信号，权重给小一点
TRAIN_END = 59                               # 2025-12 在 72 个月里的下标（从 2021-01 数起）
QUANTILES = (0.1, 0.5, 0.9)


def load_data():
    """读月度数据，顺手把品种名和月份格式统一一下。"""
    df = pd.read_csv(DATA_CSV, encoding="utf-8-sig")
    df["name"] = df["name"].astype(str).str.strip()
    df["ym"] = pd.to_datetime(df["ym"] + "-01")
    return df.sort_values(["name", "ym"]).reset_index(drop=True)


class _Block(nn.Module):
    """普通的 Pre-Norm Transformer 块，只是这里的“序列长度”是变量数。"""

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
    """每个变量先压成一个 token，再让几个变量互相做注意力。"""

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
    """分位数损失，q=0.5 时退化成 MAE。"""
    diff = true - pred
    return torch.max(q * diff, (q - 1) * diff).mean()


def _loss(out, y):
    """out: (B,V,H,3)，y: (B,H,V)。销量和价格算全额，订单、热度只给 0.2。"""
    total = 0.0
    for v in range(len(VARS)):
        w = 1.0 if v in TARGET_IDX.values() else AUX_WEIGHT
        for qi, q in enumerate(QUANTILES):
            total = total + w * _pinball(out[:, v, :, qi], y[:, :, v], q)
    return total


def _series_arrays(df):
    """按品种整理成 (72, 4) 的标准化序列，并把反变换要用的均值和方差留下。"""
    pack = {}
    for name, g in df.groupby("name"):
        g = g.sort_values("ym").reset_index(drop=True)
        raw = g[VARS].astype(float).values
        lv = raw.copy()
        for j, v in enumerate(VARS):
            if v in LOG_VARS:
                lv[:, j] = np.log1p(np.clip(raw[:, j], 0, None))
        train_seg = lv[:TRAIN_END + 1]  # 只用训练段算统计量，别把 2026 年漏进来
        mu = train_seg.mean(axis=0)
        sd = train_seg.std(axis=0) + 1e-6
        pack[name] = {
            "g": g, "raw": raw, "mu": mu, "sd": sd,
            "z": ((lv - mu) / sd).astype(np.float32),
        }
    return pack


def _make_windows(pack, origins):
    """滑动窗口切样本，meta 里记录品种、起点以及 2026 年预测点从哪开始。"""
    X, Y, meta = [], [], []
    for name, p in pack.items():
        z = p["z"]
        for o in origins:
            X.append(z[o - LOOKBACK + 1:o + 1])
            Y.append(z[o + 1:o + 1 + HORIZON])
            meta.append((name, o, max(0, TRAIN_END + 1 - (o + 1))))
    return torch.tensor(np.array(X)), torch.tensor(np.array(Y)), meta


def _invert(arr, mu, sd, var_idx):
    """从标准化空间还原成原始量纲，log 过的记得 expm1 回来。"""
    v = arr * sd[var_idx] + mu[var_idx]
    if VARS[var_idx] in LOG_VARS:
        v = np.expm1(v)
    return np.clip(v, 0, None)


def _plot_training_report(histories, metrics, val_curves):
    """把训练过程画出来：损失、验证 WAPE、验证集预测散点。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(11, 7.6), dpi=150)

    ax = axes[0][0]
    for i, h in enumerate(histories):
        ax.plot(range(1, len(h["loss"]) + 1), h["loss"], lw=1.5, label="种子 %d" % (i + 1))
    ax.set_title("训练损失（每轮平均）")
    ax.set_xlabel("epoch")
    ax.set_ylabel("pinball loss")
    ax.grid(alpha=.25)
    ax.legend(fontsize=8)

    ax = axes[0][1]
    for i, h in enumerate(histories):
        w = [(a + b) / 2 for a, b in zip(h["wape_volume"], h["wape_price"])]
        ax.plot(range(1, len(w) + 1), w, lw=1.5, label="种子 %d" % (i + 1))
    ax.set_title("验证集 WAPE（销量/价格平均）")
    ax.set_xlabel("epoch")
    ax.set_ylabel("WAPE")
    ax.grid(alpha=.25)
    ax.legend(fontsize=8)

    panels = (("volume", "验证集：销量预测 vs 真实", "万公斤"),
              ("avgPrice", "验证集：价格预测 vs 真实", "元/公斤"))
    for k, (key, title, unit) in enumerate(panels):
        ax = axes[1][k]
        pred, true = val_curves[key]
        m = metrics[key]
        if key == "volume":  # 销量数值太大，换算成万公斤好看一些
            pred, true = pred / 1e4, true / 1e4
            mae = m["mae"] / 1e4
        else:
            mae = m["mae"]
        ax.scatter(true, pred, s=9, alpha=.35, color="#2e7d32", edgecolors="none")
        hi = float(max(np.max(true), np.max(pred)))
        ax.plot([0, hi], [0, hi], color="#e08a3c", lw=1, ls="--", label="y = x")
        ax.set_title("%s\nMAE %.2f %s · R² %.3f" % (title, mae, unit, m["r2"]), fontsize=10)
        ax.set_xlabel("真实值（%s）" % unit)
        ax.set_ylabel("预测值（%s）" % unit)
        ax.grid(alpha=.25)
        ax.legend(fontsize=8, loc="upper left")

    fig.suptitle("iTransformer 训练与验证评估", fontsize=13)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    os.makedirs(MODEL_DIR, exist_ok=True)
    fig.savefig(TRAIN_FIG, bbox_inches="tight")
    plt.close(fig)


def build_forecasts(df=None, seed=42, max_epochs=500, patience=60, lr=1e-3,
                    n_seeds=3, verbose=True):
    """训练多种子集成模型，返回可以直接写进 forecasts.json 的结果，同时输出训练曲线图。"""
    if df is None:
        df = load_data()
    torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))

    pack = _series_arrays(df)
    n = len(next(iter(pack.values()))["z"])  # 每个品种的月份数，目前是 72
    # 按时间切训练/验证窗口，验证集的预测点全部落在 2026 年
    train_origins = range(LOOKBACK - 1, TRAIN_END - HORIZON + 1)  # 23..47
    val_origins = range(TRAIN_END - HORIZON + 1, TRAIN_END + 1)   # 48..59

    Xtr, Ytr, _ = _make_windows(pack, train_origins)
    Xva, Yva, va_meta = _make_windows(pack, val_origins)
    if verbose:
        print("训练窗口: %d | 验证窗口: %d | 品种: %d" % (len(Xtr), len(Xva), len(pack)))

    def wape_of(out, target_filter=None):
        """反变换回原量纲后算 WAPE，只统计 2026 年那一段。"""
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
        hist = {"loss": [], "wape_volume": [], "wape_price": []}
        # 每轮跑完看一次验证集，连续 patience 轮没进步就提前停
        for epoch in range(max_epochs):
            model.train()
            perm = torch.randperm(len(Xtr))
            running = 0.0
            for i in range(0, len(Xtr), bs):
                idx = perm[i:i + bs]
                opt.zero_grad()
                loss = _loss(model(Xtr[idx]), Ytr[idx])
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                running += float(loss.item()) * len(idx)
            model.eval()
            with torch.no_grad():
                w = wape_of(model(Xva).numpy())
            score = (w["volume"] + w["avgPrice"]) / 2  # 两个目标取平均，当早停依据
            hist["loss"].append(running / max(len(Xtr), 1))
            hist["wape_volume"].append(w["volume"])
            hist["wape_price"].append(w["avgPrice"])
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
        return best_state, hist

    trained = [train_one(seed + i) for i in range(n_seeds)]
    states = [x[0] for x in trained]
    histories = [x[1] for x in trained]
    model = ITransformer()  # 复用同一套结构，后面轮着加载各种子的权重

    def ensemble_out(X):
        """多个种子的预测先在标准化空间取平均，最后只反变换一次。"""
        outs = []
        for st in states:
            model.load_state_dict(st)
            model.eval()
            with torch.no_grad():
                outs.append(model(X).numpy())
        return np.mean(outs, axis=0)

    # ---- 验证集评估：只统计落在 2026 年的预测点 ----
    va_out = ensemble_out(Xva)
    w = wape_of(va_out)
    metrics = {}
    val_curves = {}
    for t in TARGET_IDX:
        vidx = TARGET_IDX[t]
        ps, ts = [], []
        for i, (name, o, cut) in enumerate(va_meta):
            p = pack[name]
            ps.append(_invert(va_out[i, vidx, cut:, 1], p["mu"], p["sd"], vidx))
            ts.append(p["raw"][o + 1 + cut:o + 1 + HORIZON, vidx])
        pred = np.concatenate(ps)
        true = np.concatenate(ts)
        val_curves[t] = (pred, true)  # 留给训练曲线图用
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

    # ---- 最终预测：每个品种取最后 24 个月，一次输出未来 12 个月 ----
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
                lo, mid, hi = sorted(float(x) for x in q)  # 防止分位数交叉，排一下兜底
                if t == "avgPrice":
                    fc[t].append({"ym": tm.strftime("%Y-%m"), "value": round(mid, 2),
                                  "low": round(lo, 2), "high": round(hi, 2)})
                else:
                    fc[t].append({"ym": tm.strftime("%Y-%m"), "value": int(round(mid)),
                                  "low": int(round(lo)), "high": int(round(hi))})
        # 前端画图要用的近 24 个月历史，原样带回去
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

    # 权重和评估指标一起存下来，方便以后复现
    os.makedirs(MODEL_DIR, exist_ok=True)
    torch.save({"state_dicts": states,
                "config": {"lookback": LOOKBACK, "horizon": HORIZON, "vars": VARS,
                           "d_model": 64, "n_heads": 4, "e_layers": 2, "d_ff": 128},
                "metrics": metrics}, MODEL_PT)

    _plot_training_report(histories, metrics, val_curves)
    if verbose:
        print("训练曲线:", TRAIN_FIG)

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
