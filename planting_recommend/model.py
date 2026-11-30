# -*- coding: utf-8 -*-
"""种植推荐：基于近 12 个月走势与未来 6 个月预测的综合打分。"""
import pandas as pd


def build(df, forecasts):
    latest = df.sort_values("ym").groupby("name").tail(12)
    rows = []
    for name, g in latest.groupby("name"):
        g = g.sort_values("ym")
        if len(g) < 12:
            continue
        price = g["avgPrice"].astype(float).values
        vol = g["volume"].astype(float).values
        p_recent, p_prev = price[-6:].mean(), price[:6].mean()
        v_recent, v_prev = vol[-6:].mean(), vol[:6].mean()
        price_mom = (p_recent - p_prev) / max(p_prev, 1e-6)
        vol_mom = (v_recent - v_prev) / max(v_prev, 1e-6)
        volatility = float(price.std() / max(price.mean(), 1e-6))
        fc = forecasts["series"].get(name, {}).get("priceForecast", [])[:6]
        fc_price = sum(x["value"] for x in fc) / len(fc) if fc else p_recent
        price_change = (fc_price - p_recent) / max(p_recent, 1e-6)
        rows.append({
            "name": name,
            "category": g["category"].iloc[0],
            "latestPrice": round(float(price[-1]), 2),
            "latestVolume": int(round(float(vol[-1]))),
            "priceMom": float(price_mom),
            "volumeMom": float(vol_mom),
            "forecastPriceChange": float(price_change),
            "volatility": volatility,
            "popularity": int(g["popularity"].iloc[-1]),
        })

    rec = pd.DataFrame(rows)
    rec["r_price"] = rec["forecastPriceChange"].rank(pct=True)
    rec["r_vol"] = rec["volumeMom"].rank(pct=True)
    rec["r_stable"] = 1 - rec["volatility"].rank(pct=True)
    rec["r_pop"] = rec["popularity"].rank(pct=True)
    rec["score"] = (0.35 * rec["r_price"] + 0.30 * rec["r_vol"]
                    + 0.20 * rec["r_stable"] + 0.15 * rec["r_pop"]).round(4)
    rec = rec.sort_values("score", ascending=False).reset_index(drop=True)

    q_high = float(rec["score"].quantile(0.80))
    q_mid = float(rec["score"].quantile(0.45))
    items = []
    for _, r in rec.iterrows():
        if r["score"] >= q_high:
            level, advice = "重点推荐", "价格与需求预期双强，可适度扩大种植"
        elif r["score"] >= q_mid:
            level, advice = "稳产保供", "走势平稳，建议维持现有规模"
        else:
            level, advice = "谨慎观望", "价格或需求偏弱，建议控制规模、分批上市"
        items.append({
            "name": r["name"], "category": r["category"], "score": float(r["score"]),
            "level": level, "advice": advice,
            "latestPrice": r["latestPrice"], "latestVolume": r["latestVolume"],
            "priceMom": round(float(r["priceMom"]), 4),
            "volumeMom": round(float(r["volumeMom"]), 4),
            "forecastPriceChange": round(float(r["forecastPriceChange"]), 4),
            "volatility": round(float(r["volatility"]), 4),
            "popularity": int(r["popularity"]),
            "reason": "近6月价格%s%.1f%%，销量%s%.1f%%，未来6月预测价格%s%.1f%%" % (
                "上升" if r["priceMom"] >= 0 else "下降", abs(r["priceMom"]) * 100,
                "上升" if r["volumeMom"] >= 0 else "下降", abs(r["volumeMom"]) * 100,
                "上升" if r["forecastPriceChange"] >= 0 else "下降", abs(r["forecastPriceChange"]) * 100),
        })
    return {"generatedAt": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"), "items": items}
