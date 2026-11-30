# ============================================================
# 1. 依赖与配置
# ============================================================
import random
import time
import pickle
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from sklearn.preprocessing import StandardScaler, LabelEncoder
import matplotlib.pyplot as plt
import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['SimHei']  # 黑体，Windows 通用
matplotlib.rcParams['axes.unicode_minus'] = False    # 解决负号显示问题

SEED = 42
random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)
if torch.cuda.is_available():
    torch.cuda.manual_seed_all(SEED)

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
print("设备:", DEVICE)

DATA_FILE = "Chongqing Vegetable data2023-2025.csv"  # 改成你的数据路径

LOOKBACK = 18
EPOCHS = 120
BATCH_SIZE = 64
LR = 5e-4

# 为减少成交量过拟合，适当降低模型容量
HIDDEN = 64
EMBED_DIM = 8

# 成交量更强正则，价格较弱正则
DROPOUT_VOL = 0.6
DROPOUT_PRICE = 0.5

WEIGHT_DECAY = 1e-4
GRAD_CLIP = 1.0

# 早停耐心值：只看成交量验证集表现
EARLY_STOP_PATIENCE = 15


# ============================================================
# 2. 数据读取与字段校验
# ============================================================
df = pd.read_csv(DATA_FILE, encoding="utf-8")

if "volume" in df.columns:
    VOL_COL = "volume"
elif "purchase_volume" in df.columns:
    VOL_COL = "purchase_volume"
else:
    raise RuntimeError("未找到成交量字段：volume 或 purchase_volume")

df["name"] = df["name"].astype(str).str.strip()
df["year"] = pd.to_numeric(df["year"], errors="coerce")
df["month"] = pd.to_numeric(df["month"], errors="coerce")
df = df.dropna(subset=["year", "month"])

df["year"] = df["year"].astype(int)
df["month"] = df["month"].astype(int)


# ============================================================
# 3. 交易相关数值特征构造
# ============================================================
df["min_price"] = pd.to_numeric(df.get("min_price", 0), errors="coerce").fillna(0)
df["max_price"] = pd.to_numeric(df.get("max_price", 0), errors="coerce").fillna(0)
df["avg_price"] = (df["min_price"] + df["max_price"]) / 2

df["orders"] = pd.to_numeric(df.get("orders", 0), errors="coerce").fillna(0)

df["ym"] = pd.to_datetime(df["year"].astype(str) + "-" + df["month"].astype(str) + "-01")
df = df.sort_values(["name", "ym"]).reset_index(drop=True)


# ============================================================
# 4. 季节性与时间趋势特征
# ============================================================
df["month_sin"] = np.sin(2 * np.pi * df["month"] / 12)
df["month_cos"] = np.cos(2 * np.pi * df["month"] / 12)

year_min = df["year"].min()
df["year_norm"] = df["year"] - year_min


# ============================================================
# 5. 品类编码（Embedding 使用）
# ============================================================
le = LabelEncoder()
df["veg_id"] = le.fit_transform(df["name"])
NUM_VEGS = df["veg_id"].nunique()


# ============================================================
# 6. MA5目标值平滑
# ============================================================
def ma5(x):
    return x.rolling(window=5, min_periods=1).mean()

df["vol_target"] = pd.to_numeric(df[VOL_COL], errors="coerce").fillna(0)
df["vol_ma5"] = df.groupby("veg_id")["vol_target"].transform(ma5)
df["price_ma5"] = df.groupby("veg_id")["avg_price"].transform(ma5)

df["vol_ma5_lag1"] = df.groupby("veg_id")["vol_ma5"].shift(1).fillna(0)


# ============================================================
# 8. 特征集合
# ============================================================
FEATURES = [
    "avg_price",
    "min_price",
    "max_price",
    "orders",
    "vol_ma5_lag1",
    "month_sin",
    "month_cos",
    "year_norm",
]

df[FEATURES] = df[FEATURES].apply(pd.to_numeric, errors="coerce").fillna(0)


# ============================================================
# 9. 构建时间序列样本窗口
# ============================================================
def build_windows(df_in, lookback):
    X, veg, y_vol, y_price, meta_ym = [], [], [], [], []

    for vid, g in df_in.groupby("veg_id"):

        feat = g[FEATURES].values
        vol = g["vol_ma5"].values
        price = g["price_ma5"].values

        if len(g) <= lookback:
            continue

        for i in range(lookback, len(g)):
            #用过去LOOKBACK期的数据作为输入
            X.append(feat[i - lookback : i])
            veg.append(vid)                      #品类信息
            y_vol.append(vol[i])
            y_price.append(price[i])

            meta_ym.append(g.iloc[i]["ym"])      #时间戳

    return (
        np.array(X, dtype=np.float32),
        np.array(veg, dtype=np.int64),
        np.array(y_vol, dtype=np.float32),
        np.array(y_price, dtype=np.float32),
        np.array(meta_ym),
    )

X, veg_ids, y_vol, y_price, meta_ym = build_windows(df, LOOKBACK)   #LOOKBACK滑动窗口


# ============================================================
# 10. 按时间切分训练 / 验证集
#     仍沿用“最早年份 + 2 年”为分割点（按你的原逻辑）
# ============================================================
cutoff = pd.to_datetime(f"{year_min + 2}-01-01")
train_idx = meta_ym < cutoff
val_idx = meta_ym >= cutoff

if train_idx.sum() == 0 or val_idx.sum() == 0:
    raise RuntimeError("训练/验证切分后样本为空，请检查数据年份范围或调整 cutoff 规则")


# ============================================================
# 11. 标准化处理（只在训练集上 fit）
# ============================================================
scaler_X = StandardScaler()
scaler_X.fit(X[train_idx].reshape(-1, len(FEATURES)))

X_train = scaler_X.transform(X[train_idx].reshape(-1, len(FEATURES))).reshape(-1, LOOKBACK, len(FEATURES))
X_val = scaler_X.transform(X[val_idx].reshape(-1, len(FEATURES))).reshape(-1, LOOKBACK, len(FEATURES))

# 销量做 log1p + 标准化（更稳定）
y_vol_log = np.log1p(y_vol)
scaler_y_vol = StandardScaler()
scaler_y_vol.fit(y_vol_log[train_idx].reshape(-1, 1))
y_vol_train = scaler_y_vol.transform(y_vol_log[train_idx].reshape(-1, 1)).astype(np.float32)
y_vol_val = scaler_y_vol.transform(y_vol_log[val_idx].reshape(-1, 1)).astype(np.float32)

# 价格标准化
scaler_y_price = StandardScaler()
scaler_y_price.fit(y_price[train_idx].reshape(-1, 1))
y_price_train = scaler_y_price.transform(y_price[train_idx].reshape(-1, 1)).astype(np.float32)
y_price_val = scaler_y_price.transform(y_price[val_idx].reshape(-1, 1)).astype(np.float32)


# ============================================================
# 12. Dataset / DataLoader
# ============================================================
class VegDataset(Dataset):
    def __init__(self, X, veg, yv, yp):
        self.X = torch.tensor(X, dtype=torch.float32)
        self.veg = torch.tensor(veg, dtype=torch.long)
        self.yv = torch.tensor(yv, dtype=torch.float32)
        self.yp = torch.tensor(yp, dtype=torch.float32)

    def __len__(self):
        return len(self.X)

    def __getitem__(self, idx):
        return self.X[idx], self.veg[idx], self.yv[idx], self.yp[idx]

train_loader = DataLoader(
    VegDataset(X_train, veg_ids[train_idx], y_vol_train, y_price_train),
    batch_size=BATCH_SIZE,
    shuffle=True
)

val_loader = DataLoader(
    VegDataset(X_val, veg_ids[val_idx], y_vol_val, y_price_val),
    batch_size=BATCH_SIZE,
    shuffle=False
)


# ============================================================
# 13. 模型：LSTM + Attention（仅价格用 Attention），成交量用均值池化
#     目的：降低 Attention 对成交量噪声的放大效应，从而减少过拟合
# ============================================================
class Attention(nn.Module):
    def __init__(self, hidden):
        super().__init__()                  #销量与价格联合预测模型
        self.fc = nn.Linear(hidden, 1)

    def forward(self, x):
        w = torch.softmax(self.fc(x).squeeze(-1), dim=1)  # (B, T)
        return torch.sum(x * w.unsqueeze(-1), dim=1)      # (B, H)

class VegLSTM(nn.Module):
    def __init__(self):
        super().__init__()
        self.embed = nn.Embedding(NUM_VEGS, EMBED_DIM)
        self.lstm = nn.LSTM(len(FEATURES) + EMBED_DIM, HIDDEN, batch_first=True)     #映射低维向量

        self.attn = Attention(HIDDEN)

        self.drop_vol = nn.Dropout(DROPOUT_VOL)
        self.drop_price = nn.Dropout(DROPOUT_PRICE)

        self.out_vol = nn.Linear(HIDDEN, 1)
        self.out_price = nn.Linear(HIDDEN, 1)

    def forward(self, x, veg):
        emb = self.embed(veg).unsqueeze(1).repeat(1, x.size(1), 1)
        x = torch.cat([x, emb], dim=-1)
        out, _ = self.lstm(x)             #拼接送入模型

        ctx_price=self.attn(out)
        ctx_vol=out.mean(dim=1)
                                        #价格：Attention
                                          #销量均值聚合

        pv = self.out_vol(self.drop_vol(ctx_vol))           #获得销量预测结果/
        pp = self.out_price(self.drop_price(ctx_price))     #获得价格预测结果
        return pv, pp

model = VegLSTM().to(DEVICE)


# ============================================================
# 14. 训练配置
# ============================================================
optimizer = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=WEIGHT_DECAY)      #Adam
loss_fn = nn.HuberLoss()       # Huber Loss

scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
    optimizer, mode="min", factor=0.3, patience=5
)

# ============================================================
# 15. 模型训练（早停只看成交量验证损失）
# ============================================================
train_vol_curve, val_vol_curve = [], []
train_price_curve, val_price_curve = [], []

best_val_vol = float("inf")
patience = 0

for epoch in range(1, EPOCHS + 1):
    model.train()
    v_losses, p_losses = [], []             #多任务联合训练策略

    for xb, vegb, yv, yp in train_loader:
        xb, vegb, yv, yp = xb.to(DEVICE), vegb.to(DEVICE), yv.to(DEVICE), yp.to(DEVICE)

        optimizer.zero_grad()
        pv, pp = model(xb, vegb)

        loss_v = loss_fn(pv, yv)    #销量预测pv
        loss_p = loss_fn(pp, yp)    #价格预测pp

        #loss = loss_v+1.0*loss_p      #损失优化
        loss=loss_v+1.0*loss_p


        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), GRAD_CLIP)
        optimizer.step()        #梯度裁剪

        v_losses.append(loss_v.item())
        p_losses.append(loss_p.item())

    train_vol_curve.append(float(np.mean(v_losses)))
    train_price_curve.append(float(np.mean(p_losses)))

    model.eval()
    v_losses, p_losses = [], []
    with torch.no_grad():
        for xb, vegb, yv, yp in val_loader:
            xb, vegb, yv, yp = xb.to(DEVICE), vegb.to(DEVICE), yv.to(DEVICE), yp.to(DEVICE)
            pv, pp = model(xb, vegb)
            v_losses.append(loss_fn(pv, yv).item())
            p_losses.append(loss_fn(pp, yp).item())

    val_vol = float(np.mean(v_losses))
    val_price = float(np.mean(p_losses))
    val_vol_curve.append(val_vol)
    val_price_curve.append(val_price)

    scheduler.step(val_vol)

    print(f"Epoch {epoch:03d} | "
          f"Vol {train_vol_curve[-1]:.4f}/{val_vol_curve[-1]:.4f} | "
          f"Price {train_price_curve[-1]:.4f}/{val_price_curve[-1]:.4f}")

    # 只用销量验证集损失来保存与早停
    if val_vol < best_val_vol:
        best_val_vol = val_vol
        torch.save(model.state_dict(), "model_lstm.pth")
        patience = 0
    else:
        patience += 1
        if patience >= EARLY_STOP_PATIENCE:
            print("触发早停：成交量验证集损失长期未改善")
            break       #早停机制
    time.sleep(2)


# ============================================================
# 16. 保存预处理器与元信息（pkl）
# ============================================================
with open("meta_lstm.pkl", "wb") as f:
    pickle.dump(
        {
            "scaler_X": scaler_X,
            "scaler_y_vol": scaler_y_vol,
            "scaler_y_price": scaler_y_price,
            "label_encoder": le,
            "features": FEATURES,
            "lookback": LOOKBACK,
        },
        f
    )

# ============================================================
# 17. 平滑工具函数（仅用于可视化）
# ============================================================
def smooth(y, k=5):
    y = np.array(y, dtype=float)
    if len(y) < k:
        return y

    pad = k // 2
    y_pad = np.pad(y, (pad, pad), mode="edge")
    kernel = np.ones(k) / k
    return np.convolve(y_pad, kernel, mode="valid")


# ============================================================
# 18. 训练曲线绘制
# ============================================================
epochs = range(1, len(train_vol_curve) + 1)

plt.figure(figsize=(8, 5))
plt.plot(epochs, smooth(train_vol_curve, k=5), label="Train Volume")
plt.plot(epochs, smooth(val_vol_curve, k=5), label="Validation Volume")
plt.title("Volume Prediction Training Curve")
plt.xlabel("Epoch")
plt.ylabel("Loss")
plt.grid(True)
plt.legend()
plt.tight_layout()
plt.show()

plt.figure(figsize=(8, 5))
plt.plot(epochs, smooth(train_price_curve, k=5), label="Train Price")
plt.plot(epochs, smooth(val_price_curve, k=5), label="Validation Price")
plt.title("Price Prediction Training Curve")
plt.xlabel("Epoch")
plt.ylabel("Loss")
plt.grid(True)
plt.legend()
plt.tight_layout()
plt.show()

num=50
user_num=int(input("请输入您的数字"))
if user_num<num:
    print(user_num<num)
if user_num>num:
    print(user_num>num)
    ctx_price=self.attn(out)
    ctx_vol=out.mean(dim=1)








