# -*- coding: utf-8 -*-
"""基于真实月度数据生成扩充数据集（真实行保留原值，新增行标记 synthetic）。"""
import os
import json
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_CSV = os.path.join(ROOT, "localData", "real_2023_2025.csv")
OUT_CSV = os.path.join(ROOT, "localData", "vegetable_monthly.csv")
META = os.path.join(ROOT, "localData", "dataset_meta.json")
RNG_SEED = 20261130


def load_real():
    df = pd.read_csv(REAL_CSV, encoding="utf-8")
    df = df.rename(columns={
        "min_price": "minPrice", "max_price": "maxPrice", "avg_price": "avgPrice",
    })
    df["name"] = df["name"].astype(str).str.strip()
    df["avgPrice"] = (df["minPrice"] + df["maxPrice"]) / 2.0
    df["ym"] = pd.to_datetime(df["year"].astype(str) + "-" + df["month"].astype(str) + "-01")
    return df


def seasonal_index(series_by_month):
    """series_by_month: DataFrame 含 month,value -> 归一化季节因子"""
    m = series_by_month.groupby("month")["value"].mean()
    if len(m) < 12:
        return {i: 1.0 for i in range(1, 13)}
    overall = m.mean()
    return {int(k): float(v / overall) if overall else 1.0 for k, v in m.items()}


def linear_slope(y):
    x = np.arange(len(y), dtype=float)
    if len(y) < 3:
        return 0.0
    return float(np.polyfit(x, np.log(np.maximum(y, 1e-3)), 1)[0])


def main():
    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    real = load_real()
    rng = np.random.RandomState(RNG_SEED)
    months = pd.date_range("2021-01-01", "2026-12-01", freq="MS")
    real_keys = set(zip(real["name"], real["ym"]))
    rows = []
    img_map = real.groupby("name")["img"].first().to_dict()

    for name, g in real.groupby("name"):
        g = g.sort_values("ym")
        price = g["avgPrice"].values.astype(float)
        vol = g["volume"].values.astype(float)
        orders = g["orders"].values.astype(float)
        pop = g["popularity"].values.astype(float)
        cat = g["category"].iloc[0]

        p_season = seasonal_index(pd.DataFrame({"month": g["ym"].dt.month, "value": price}))
        v_season = seasonal_index(pd.DataFrame({"month": g["ym"].dt.month, "value": vol}))
        p_slope = np.clip(linear_slope(price), -0.012, 0.012)
        v_slope = np.clip(linear_slope(vol), -0.012, 0.012)
        p_resid = np.log(np.maximum(price, 1e-3)) - np.log(max(price.mean(), 1e-3))
        p_sigma = float(np.clip(p_resid.std(), 0.03, 0.12))
        v_sigma = float(np.clip((np.log(np.maximum(vol, 1)) - np.log(max(vol.mean(), 1))).std(), 0.05, 0.22))
        order_ratio = float(np.median(orders / np.maximum(vol, 1)))
        pop_mean = float(np.clip(pop.mean(), 5, 99))
        spread_low = float(np.median(g["minPrice"] / np.maximum(g["avgPrice"], 1e-6)))
        spread_high = float(np.median(g["maxPrice"] / np.maximum(g["avgPrice"], 1e-6)))
        center = g["ym"].mean()
        base_p = float(price.mean())
        base_v = float(vol.mean())

        for ym in months:
            key = (name, ym)
            real_row = g[g["ym"] == ym]
            if len(real_row) and key in real_keys:
                r = real_row.iloc[0]
                rows.append({
                    "name": name, "category": cat, "year": int(ym.year), "month": int(ym.month),
                    "ym": ym.strftime("%Y-%m"), "minPrice": round(float(r["minPrice"]), 2),
                    "maxPrice": round(float(r["maxPrice"]), 2), "avgPrice": round(float(r["avgPrice"]), 2),
                    "volume": int(round(float(r["volume"]))), "orders": int(round(float(r["orders"]))),
                    "popularity": int(round(float(r["popularity"]))), "img": img_map.get(name, ""),
                    "dataSource": "real",
                })
                continue

            dt = (ym - center).days / 30.44
            p_factor = np.clip(np.exp(p_slope * dt), 0.55, 1.9) * p_season.get(int(ym.month), 1.0)
            v_factor = np.clip(np.exp(v_slope * dt), 0.55, 2.1) * v_season.get(int(ym.month), 1.0)
            p = base_p * p_factor * float(np.exp(rng.normal(0, p_sigma * 0.75)))
            v = base_v * v_factor * float(np.exp(rng.normal(0, v_sigma * 0.6)))
            p = float(np.clip(p, base_p * 0.35, base_p * 3.2))
            v = float(np.clip(v, base_v * 0.25, base_v * 3.5))
            o = v * order_ratio * float(rng.uniform(0.88, 1.12))
            popv = int(np.clip(round(pop_mean * float(rng.uniform(0.88, 1.12))), 1, 99))
            lo = max(0.01, p * spread_low * float(rng.uniform(0.96, 1.02)))
            hi = max(lo + 0.01, p * spread_high * float(rng.uniform(0.98, 1.04)))
            rows.append({
                "name": name, "category": cat, "year": int(ym.year), "month": int(ym.month),
                "ym": ym.strftime("%Y-%m"), "minPrice": round(min(lo, p), 2),
                "maxPrice": round(max(hi, p), 2), "avgPrice": round(p, 2), "volume": int(round(v)),
                "orders": int(round(o)), "popularity": popv, "img": img_map.get(name, ""),
                "dataSource": "synthetic",
            })

    out = pd.DataFrame(rows).sort_values(["name", "year", "month"]).reset_index(drop=True)
    out.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    meta = {
        "generatedAt": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "realSource": "maichine_lstm/Chongqing Vegetable data2023-2025.csv",
        "range": [out["ym"].min(), out["ym"].max()],
        "vegetables": int(out["name"].nunique()),
        "rows": int(len(out)),
        "realRows": int((out["dataSource"] == "real").sum()),
        "syntheticRows": int((out["dataSource"] == "synthetic").sum()),
        "method": "保留2023-2025真实值；按品种月度季节因子+线性趋势+对数正态噪声外推2021-2022与2026",
        "seed": RNG_SEED,
    }
    with open(META, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
