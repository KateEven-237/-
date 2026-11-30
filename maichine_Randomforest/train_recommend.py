# =========================
# 依赖与配置
# =========================
import pandas as pd
import numpy as np
import json
import os
from collections import defaultdict
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import LabelEncoder

# 原始数据路径（历史蔬菜市场数据）
CSV_PATH = "Chongqing Vegetable data2023-2025.csv"

# 模型输出结果路径（供后端 / 前端使用）
JSON_OUTPUT_PATH = "recommend_result.json"


# =========================
# 数据加载与特征聚合
# =========================
def load_and_aggregate(csv_path):
    # 读取原始 CSV 数据
    df = pd.read_csv(csv_path)

    # 仅保留指定年份范围的数据
    df = df[
        (df["year"] >= 2023) &
        (df["year"] <= 2025)
    ]

    # 计算平均价格（用于价格水平与波动分析）
    df["avg_price"] = (df["min_price"].fillna(0) + df["max_price"].fillna(0)) / 2

    # 按蔬菜名称聚合原始指标
    grouped = defaultdict(lambda: {
        "volume": [],
        "orders": [],
        "price": [],
        "volatility": [],
        "hot": []
    })

    # 遍历原始数据，收集各项指标
    for _, row in df.iterrows():
        name = row["name"]
        if pd.isna(name):
            continue

        if row["volume"] > 0:
            grouped[name]["volume"].append(row["volume"])

        if row["orders"] > 0:
            grouped[name]["orders"].append(row["orders"])

        if row["avg_price"] > 0:
            grouped[name]["price"].append(row["avg_price"])

        if row["max_price"] > 0 and row["min_price"] > 0:
            grouped[name]["volatility"].append(row["max_price"] - row["min_price"])

        if row["popularity"] > 0:
            grouped[name]["hot"].append(row["popularity"])

    # 计算每个蔬菜的聚合特征
    rows = []
    for name, v in grouped.items():
        if not v["volume"] or not v["price"]:
            continue

        rows.append({
            "name": name,
            "avg_volume": np.mean(v["volume"]),
            "avg_orders": np.mean(v["orders"]) if v["orders"] else 0,
            "avg_price": np.mean(v["price"]),
            "price_volatility": np.mean(v["volatility"]) if v["volatility"] else 0,
            "avg_hot": np.mean(v["hot"]) if v["hot"] else 0
        })

    # 返回模型可用的特征表
    return pd.DataFrame(rows)


# =========================
# 规则生成训练标签
# =========================
def rule_label(df):
    v_q70 = df["avg_volume"].quantile(0.7)
    h_q70 = df["avg_hot"].quantile(0.7)
    vol_q70 = df["price_volatility"].quantile(0.7)

    labels = []
    for _, r in df.iterrows():
        if (
            r["avg_hot"] >= h_q70 and
            r["avg_volume"] >= v_q70 and
            r["price_volatility"] <= vol_q70
        ):
            labels.append("重点推荐")
        elif r["avg_volume"] >= v_q70:
            labels.append("稳产保底")
        else:
            labels.append("其他")

    return labels


# =========================
# 训练与预测
# =========================
def train_and_predict():
    # 构建特征数据
    df = load_and_aggregate(CSV_PATH)

    # 学习规则标签
    df["label"] = rule_label(df)

    # 输入特征
    feature_cols = [
        "avg_volume",
        "avg_orders",
        "avg_price",
        "price_volatility",
        "avg_hot"
    ]

    X = df[feature_cols]
    y = df["label"]

    # 标签编码
    le = LabelEncoder()
    y_enc = le.fit_transform(y)

    # 随机森林分类模型
    model = RandomForestClassifier(
        n_estimators=200,
        max_depth=6,
        random_state=42
    )

    # 模型训练
    model.fit(X, y_enc)

    # 模型预测与置信度计算
    df["pred"] = le.inverse_transform(model.predict(X))
    df["score"] = model.predict_proba(X).max(axis=1)

    # 重点推荐和稳产保底
    rec = (
        df[df["pred"] == "重点推荐"]
        .sort_values("score", ascending=False)
        .head(10)
    )

    stable = (
        df[df["pred"] == "稳产保底"]
        .sort_values("score", ascending=False)
        .head(10)
    )

    return rec[["name"]], stable[["name"]]


# =========================
# 入口与输出
# =========================
if __name__ == "__main__":
    # 执行训练与预测
    rec, stable = train_and_predict()

    # 控制台输出（便于调试与展示）
    print("\n🟢 重点推荐（Top 10）")
    recommended_list = []
    for i, n in enumerate(rec["name"], 1):
        print(f"{i}. {n}")
        recommended_list.append(str(n))

    print("\n🟡 稳产保底（Top 10）")
    stable_list = []
    for i, n in enumerate(stable["name"], 1):
        print(f"{i}. {n}")
        stable_list.append(str(n))

    # 结果封装为 JSON，供后端 / 前端调用
    result = {
        "重点推荐": recommended_list,
        "稳产保底": stable_list
    }

    # 确保输出路径正确
    script_dir = os.path.dirname(os.path.abspath(__file__))
    json_path = os.path.join(script_dir, JSON_OUTPUT_PATH)

    try:
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"\n✓ 结果已保存到: {json_path}")
    except Exception as e:
        print(f"\n✗ 保存 JSON 文件失败: {e}")
