import pandas as pd

# === 1. 读取原始文件 ===
file_path = "Chongqing Vegetable data2023-2025.csv"
df = pd.read_csv(file_path)

# === 2. 定义季节性系数（重庆本地）===
def seasonal_factor(month):
    if month in [3, 4, 5]:        # 春季
        return 1.00
    elif month in [6, 7, 8]:     # 夏季
        return 1.08
    elif month in [9, 10, 11]:   # 秋季
        return 0.97
    else:                        # 冬季（12,1,2）
        return 1.05

# === 3. 计算季节系数（不写入文件，仅用于计算）===
season_factor = df["month"].apply(seasonal_factor)

# === 4. 直接替换原最低价、最高价 ===
df["min_price"] = (df["min_price"] * season_factor * 1.03).round(2)
df["max_price"] = (df["max_price"] * season_factor * 0.97).round(2)

# === 5. 基于修改后的价格计算平均价 ===
df["avg_price"] = ((df["min_price"] + df["max_price"]) / 2).round(2)

# === 6. 覆盖保存，直接替换原文档 ===
df.to_csv(file_path, index=False, encoding="utf-8-sig")

print("价格优化完成，原文件已被直接替换保存。")
