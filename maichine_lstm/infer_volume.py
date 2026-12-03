# -*- coding: utf-8 -*-
"""用日报锚点反解成交量（吨）。

思路
----
2017–2021 的日报同时给出「量前十的品种 + 各自吨位」和「监测品种数 / 算术均价 /
加权均价 / 价格分布 / ≥100 吨品种数」。2022 年以后只缺吨位，其余锚点都在。

于是：
  1. 用 2017–2021 的数据训练「锚点 + 名次 + 该名次价格 -> 吨位」的回归模型；
  2. 对 2022–2026 的日报套用同一模型，得到每天量前十品种的吨位**估算值**；
  3. 在留出的验证集上报告误差，并把「估算」与「真实」严格分开存表。

产出表 market_volume_est(product, quote_date, rank, ton_est, model, created_at)
"""
import json
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd
import pymysql
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

DB = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "217291",
      "database": "noveldata", "charset": "utf8mb4"}

DDL = """
CREATE TABLE IF NOT EXISTS market_volume_est (
  id BIGINT NOT NULL AUTO_INCREMENT,
  source VARCHAR(32) NOT NULL DEFAULT 'cqnync_infer',
  product VARCHAR(64) NOT NULL,
  quote_date DATE NOT NULL,
  rank_no INT DEFAULT NULL,
  ton_est DECIMAL(12,2) DEFAULT NULL,
  price DECIMAL(8,2) DEFAULT NULL,
  model VARCHAR(40) DEFAULT NULL,
  created_at DATETIME NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_est (source, product, quote_date),
  KEY idx_est_date (quote_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def load():
    conn = pymysql.connect(**DB)
    df = pd.read_sql("""
        SELECT d, n_varieties, avg_arith, avg_weighted, b_le2, b_2_4, b_4_6, b_gt6,
               n_ge100, top_price, top_ton
        FROM cqnync_daily ORDER BY d
    """, conn)
    conn.close()
    df["d"] = pd.to_datetime(df["d"])
    return df


def explode(df, col, field):
    """把 top_price / top_ton 的 JSON 列表展开成 (date, rank, name, value)。"""
    out = []
    for d, raw in zip(df["d"], df[col]):
        if not raw:
            continue
        try:
            items = json.loads(raw)
        except Exception:
            continue
        for i, it in enumerate(items, 1):
            v = it.get(field)
            if v is None or it.get("name") is None:
                continue
            out.append({"d": d, "rank": i, "name": it["name"], "value": float(v)})
    return pd.DataFrame(out)


def features(df):
    """每日锚点 -> 数值特征。"""
    f = df.copy()
    f["w_ratio"] = f["avg_weighted"] / f["avg_arith"].replace(0, np.nan)
    f["frac_le2"] = f["b_le2"] / f["n_varieties"]
    f["frac_2_4"] = f["b_2_4"] / f["n_varieties"]
    f["frac_4_6"] = f["b_4_6"] / f["n_varieties"]
    f["frac_gt6"] = f["b_gt6"] / f["n_varieties"]
    f["frac_ge100"] = f["n_ge100"] / f["n_varieties"]
    f["month"] = f["d"].dt.month
    f["dow"] = f["d"].dt.dayofweek
    f["mon_sin"] = np.sin(2 * np.pi * f["month"] / 12)
    f["mon_cos"] = np.cos(2 * np.pi * f["month"] / 12)
    f["dow_sin"] = np.sin(2 * np.pi * f["dow"] / 7)
    f["dow_cos"] = np.cos(2 * np.pi * f["dow"] / 7)
    return f


FEATS = ["n_varieties", "avg_arith", "avg_weighted", "w_ratio",
         "frac_le2", "frac_2_4", "frac_4_6", "frac_gt6", "frac_ge100",
         "mon_sin", "mon_cos", "dow_sin", "dow_cos",
         "rank", "price", "price_rel"]


def main():
    df = load()
    print("cqnync_daily 行数:", len(df),
          "| 有价格版:", df["top_price"].notna().sum(),
          "| 有吨位版:", df["top_ton"].notna().sum())

    price = explode(df, "top_price", "price").rename(columns={"value": "price"})
    ton = explode(df, "top_ton", "ton").rename(columns={"value": "ton"})
    print("价格版记录:", len(price), "| 吨位版记录:", len(ton))

    fe = features(df)
    # 训练集：同一天既有吨位又有价格锚点
    train = ton.merge(price, on=["d", "rank"], how="inner", suffixes=("", "_p"))
    print("可训练样本(按名次):", len(train), "| 覆盖天数:", train["d"].nunique())
    if train.empty:
        print("没有可训练样本，退出")
        return

    train = train.merge(fe, on="d", how="left")
    train["price_rel"] = train["price"] / train["avg_arith"].replace(0, np.nan)
    train = train[train["ton"] > 0].copy()
    for c in FEATS:
        train[c] = pd.to_numeric(train[c], errors="coerce")
    med = train[FEATS].median()
    train[FEATS] = train[FEATS].fillna(med)
    train["y"] = np.log1p(train["ton"])

    # 时间切分
    cut = train["d"].quantile(0.8)
    tr = train[train["d"] < cut]
    va = train[train["d"] >= cut]
    print("训练:", len(tr), "验证:", len(va), "| 切分点:", cut.date())

    model = HistGradientBoostingRegressor(max_depth=6, max_iter=400,
                                          learning_rate=0.06, random_state=42)
    model.fit(tr[FEATS], tr["y"])

    pred_va = np.expm1(model.predict(va[FEATS]))
    mae = mean_absolute_error(va["ton"], pred_va)
    mape = float(np.mean(np.abs(pred_va - va["ton"]) / np.clip(va["ton"], 1, None)) * 100)
    # 基线：用训练集中同品种的中位吨位
    med = tr.groupby("name")["ton"].median()
    base = va["name"].map(med).fillna(tr["ton"].median())
    mae_base = mean_absolute_error(va["ton"], base)
    print("验证集 MAE = %.1f 吨 | MAPE = %.1f%% | 品种中位数基线 MAE = %.1f 吨"
          % (mae, mape, mae_base))

    # 全量重训后预测 2022 之后
    model = HistGradientBoostingRegressor(max_depth=6, max_iter=400,
                                          learning_rate=0.06, random_state=42)
    model.fit(train[FEATS], train["y"])

    price_all = price.merge(fe, on="d", how="left")
    price_all["price_rel"] = price_all["price"] / price_all["avg_arith"].replace(0, np.nan)
    for c in FEATS:
        price_all[c] = pd.to_numeric(price_all[c], errors="coerce")
    price_all[FEATS] = price_all[FEATS].fillna(med)
    future = price_all[price_all["d"] > train["d"].max()].copy()
    print("待推算记录:", len(future), "| 天数:", future["d"].nunique())

    if len(future):
        future = future.copy()
        future["ton_est"] = np.expm1(model.predict(future[FEATS])).clip(min=0).round(1)
        now = datetime.now()
        conn = pymysql.connect(**DB, autocommit=False)
        with conn.cursor() as cur:
            cur.execute(DDL)
        conn.commit()
        rows = 0
        with conn.cursor() as cur:
            for r in future.itertuples(index=False):
                cur.execute("""
                    INSERT INTO market_volume_est(source,product,quote_date,rank_no,ton_est,price,model,created_at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE ton_est=VALUES(ton_est), price=VALUES(price),
                                            rank_no=VALUES(rank_no), model=VALUES(model),
                                            created_at=VALUES(created_at)
                """, ("cqnync_infer", r.name, r.d.date(), int(r.rank), float(r.ton_est),
                      float(r.price), "HistGBR(anchors->ton)", now))
                rows += cur.rowcount
        conn.commit()
        conn.close()
        print("已写入 market_volume_est:", rows, "行")

        # 月度汇总打印
        fut = future.copy()
        fut["ym"] = fut["d"].dt.strftime("%Y-%m")
        g = fut.groupby("ym")["ton_est"].agg(["count", "sum"]).tail(8)
        print("\n近 8 个月推算汇总（前十品种合计，吨）：")
        print(g.round(0).to_string())


if __name__ == "__main__":
    main()
