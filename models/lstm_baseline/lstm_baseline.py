# -*- coding: utf-8 -*-
"""同口径 LSTM 基线：数据、切分、损失、评估和 iTransformer 完全一致，只换编码器。

LSTM 结构沿用旧版思路：LSTM 编码 + 注意力池化，输出 4 个变量 × 12 个月 × 3 个分位数。
这样和 iTransformer 的对比只差“时间序列编码方式”，结果更公平。
"""
import json
import os
import sys
import time

import numpy as np
import torch
from torch import nn

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from models.itransformer import (  # noqa: E402
    LOOKBACK, HORIZON, VARS, TARGET_IDX, QUANTILES, TRAIN_END,
    load_data, _series_arrays, _make_windows, _invert, _loss, _plot_training_report,
)

LSTM_PT = os.path.join(ROOT, "models", "lstm_baseline", "lstm_baseline.pt")
LSTM_FIG = os.path.join(ROOT, "models", "lstm_baseline", "training_report.png")
LSTM_METRICS = os.path.join(ROOT, "models", "lstm_baseline", "lstm_baseline_metrics.json")
COMPARE_FIG = os.path.join(ROOT, "models", "comparison", "model_comparison.png")
IT_METRICS = os.path.join(ROOT, "localData", "json", "forecasts.json")


class LSTMAttention(nn.Module):
    """LSTM 编码 + 注意力池化，输出形状与 iTransformer 对齐。"""

    def __init__(self, n_vars=len(VARS), hidden=64, layers=2, dropout=0.1):
        super().__init__()
        self.lstm = nn.LSTM(n_vars, hidden, num_layers=layers, batch_first=True,
                            dropout=dropout if layers > 1 else 0)
        self.attn = nn.Linear(hidden, 1)
        self.drop = nn.Dropout(dropout)
        self.head = nn.Linear(hidden, n_vars * HORIZON * len(QUANTILES))

    def forward(self, x):  # x: (B, 24, 4)
        h, _ = self.lstm(x)  # (B, 24, 64)
        w = torch.softmax(self.attn(h).squeeze(-1), dim=1)  # (B, 24)
        ctx = (h * w.unsqueeze(-1)).sum(dim=1)  # (B, 64)
        out = self.head(self.drop(ctx))
        return out.view(x.size(0), len(VARS), HORIZON, len(QUANTILES))


def _plot_compare(it_metrics, lstm_metrics):
    """画 iTransformer 与 LSTM 的 WAPE / R² 对比柱状图。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun"]
    plt.rcParams["axes.unicode_minus"] = False

    it_vol, it_price = it_metrics["volume"], it_metrics["price"]
    ls_vol, ls_price = lstm_metrics["volume"], lstm_metrics["avgPrice"]
    x = np.arange(2)
    w = 0.36
    it_vals = [it_vol["wape"], it_price["wape"]]
    ls_vals = [ls_vol["wape"], ls_price["wape"]]
    it_r2 = [it_vol["r2"], it_price["r2"]]
    ls_r2 = [ls_vol["r2"], ls_price["r2"]]

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4), dpi=150)

    ax = axes[0]
    ax.bar(x - w / 2, it_vals, w, label="iTransformer", color="#2e7d32")
    ax.bar(x + w / 2, ls_vals, w, label="LSTM 基线", color="#e08a3c")
    for i, v in enumerate(it_vals):
        ax.text(i - w / 2, v, "%.3f" % v, ha="center", va="bottom", fontsize=9)
    for i, v in enumerate(ls_vals):
        ax.text(i + w / 2, v, "%.3f" % v, ha="center", va="bottom", fontsize=9)
    ax.set_xticks(x)
    ax.set_xticklabels(["销量", "价格"])
    ax.set_title("WAPE（越低越好）")
    ax.grid(axis="y", alpha=.25)
    ax.legend(fontsize=9)

    ax = axes[1]
    ax.bar(x - w / 2, it_r2, w, label="iTransformer", color="#2e7d32")
    ax.bar(x + w / 2, ls_r2, w, label="LSTM 基线", color="#e08a3c")
    for i, v in enumerate(it_r2):
        ax.text(i - w / 2, v, "%.3f" % v, ha="center", va="bottom", fontsize=9)
    for i, v in enumerate(ls_r2):
        ax.text(i + w / 2, v, "%.3f" % v, ha="center", va="bottom", fontsize=9)
    ax.set_xticks(x)
    ax.set_xticklabels(["销量", "价格"])
    ax.set_ylim(0, 1.05)
    ax.set_title("R²（越高越好）")
    ax.grid(axis="y", alpha=.25)
    ax.legend(fontsize=9)

    fig.suptitle("iTransformer 与 LSTM 基线对比", fontsize=13)
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    os.makedirs(os.path.dirname(COMPARE_FIG), exist_ok=True)
    fig.savefig(COMPARE_FIG, bbox_inches="tight")
    plt.close(fig)


def build_lstm(df=None, seed=42, max_epochs=500, patience=60, lr=1e-3,
               n_seeds=3, verbose=True):
    if df is None:
        df = load_data()
    torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))

    pack = _series_arrays(df)
    train_origins = range(LOOKBACK - 1, TRAIN_END - HORIZON + 1)  # 23..47
    val_origins = range(TRAIN_END - HORIZON + 1, TRAIN_END + 1)   # 48..59
    Xtr, Ytr, _ = _make_windows(pack, train_origins)
    Xva, Yva, va_meta = _make_windows(pack, val_origins)
    if verbose:
        print("LSTM 基线 | 训练窗口: %d | 验证窗口: %d | 品种: %d"
              % (len(Xtr), len(Xva), len(pack)))

    def wape_of(out):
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
        model = LSTMAttention()
        opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-4)
        best_score, best_state, bad = float("inf"), None, 0
        bs = 64
        hist = {"loss": [], "wape_volume": [], "wape_price": []}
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
            score = (w["volume"] + w["avgPrice"]) / 2
            hist["loss"].append(running / max(len(Xtr), 1))
            hist["wape_volume"].append(w["volume"])
            hist["wape_price"].append(w["avgPrice"])
            if score < best_score - 1e-5:
                best_score, bad = score, 0
                best_state = {k: v.clone() for k, v in model.state_dict().items()}
            else:
                bad += 1
            if verbose and epoch % 20 == 0:
                print("种子 %d epoch %d | val WAPE 销量 %.4f 价格 %.4f"
                      % (s, epoch, w["volume"], w["avgPrice"]))
            if bad >= patience:
                break
        if verbose:
            print("种子 %d 最优平均 WAPE %.4f" % (s, best_score))
        return best_state, hist

    trained = [train_one(seed + i) for i in range(n_seeds)]
    states = [x[0] for x in trained]
    histories = [x[1] for x in trained]
    model = LSTMAttention()

    def ensemble_out(X):
        outs = []
        for st in states:
            model.load_state_dict(st)
            model.eval()
            with torch.no_grad():
                outs.append(model(X).numpy())
        return np.mean(outs, axis=0)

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
        val_curves[t] = (pred, true)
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
        print("LSTM 集体验证指标:", metrics)

    os.makedirs(os.path.dirname(LSTM_PT), exist_ok=True)
    torch.save({"state_dicts": states,
                "config": {"lookback": LOOKBACK, "horizon": HORIZON, "vars": VARS,
                           "hidden": 64, "layers": 2},
                "metrics": metrics}, LSTM_PT)
    with open(LSTM_METRICS, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=1)

    _plot_training_report(histories, metrics, val_curves,
                          out_path=LSTM_FIG, title="LSTM 基线 训练与验证评估")

    with open(IT_METRICS, encoding="utf-8") as f:
        it_metrics = json.load(f)["metrics"]
    _plot_compare(it_metrics, metrics)
    if verbose:
        print("LSTM 曲线:", LSTM_FIG)
        print("对比图:", COMPARE_FIG)
        print("iTransformer 指标:", it_metrics)
        print("LSTM 指标:", metrics)
    return metrics


if __name__ == "__main__":
    t0 = time.time()
    build_lstm(verbose=True)
    print("完成，用时 %.1f 秒" % (time.time() - t0))
