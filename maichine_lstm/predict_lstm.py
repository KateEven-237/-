# ============================================================
# 1. 依赖库与路径配置
# ============================================================
import os
import pickle
import warnings
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Literal

import numpy as np
import pandas as pd
import torch
import torch.nn as nn

warnings.filterwarnings("ignore")

# 基础目录：默认取本文件所在目录
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 你也可以改成绝对路径；或保持相对路径（与训练脚本同目录）
_CSV_FILE = os.path.join(_BASE_DIR, "Chongqing Vegetable data2023-2025.csv")
_MODEL_PATH = os.path.join(_BASE_DIR, "model_lstm.pth")
_META_PATH = os.path.join(_BASE_DIR, "meta_lstm.pkl")

# 推理设备
_DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

# 全局缓存（避免重复加载，适合脚本与服务）
_MODEL: Optional[nn.Module] = None
_META: Optional[dict] = None
_DF_ALL: Optional[pd.DataFrame] = None


# ============================================================
# 2. 与训练保持一致的模型结构（严格对齐 train_lstm.py）
#    关键点：参数名必须一致，才能 strict=True 加载 state_dict
# ============================================================
class Attention(nn.Module):
    """训练中使用的注意力模块：self.fc"""
    def __init__(self, hidden: int):
        super().__init__()
        self.fc = nn.Linear(hidden, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (B, T, H)
        w = torch.softmax(self.fc(x).squeeze(-1), dim=1)  # (B, T)
        return torch.sum(x * w.unsqueeze(-1), dim=1)      # (B, H)


class VegLSTM(nn.Module):
    """
    训练中使用的多任务模型：
    - 输入：序列特征 + veg_id embedding
    - 输出：成交量（pv）与价格（pp）
    """
    def __init__(
        self,
        n_features: int,
        n_vegs: int,
        hidden: int,
        embed_dim: int,
        dropout_vol: float = 0.0,
        dropout_price: float = 0.0,
    ):
        super().__init__()
        self.embed = nn.Embedding(n_vegs, embed_dim)
        self.lstm = nn.LSTM(n_features + embed_dim, hidden, batch_first=True)

        self.attn = Attention(hidden)
        self.drop_vol = nn.Dropout(dropout_vol)
        self.drop_price = nn.Dropout(dropout_price)

        self.out_vol = nn.Linear(hidden, 1)
        self.out_price = nn.Linear(hidden, 1)

    def forward(self, x: torch.Tensor, veg: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        # x: (B, T, n_features), veg: (B,)
        emb = self.embed(veg).unsqueeze(1).repeat(1, x.size(1), 1)  # (B, T, embed_dim)
        x = torch.cat([x, emb], dim=-1)                             # (B, T, n_features+embed_dim)

        out, _ = self.lstm(x)                                       # (B, T, H)

        # 与训练保持一致：价格用 attention；成交量用 mean pooling
        ctx_price = self.attn(out)                                  # (B, H)
        ctx_vol = out.mean(dim=1)                                   # (B, H)

        pv = self.out_vol(self.drop_vol(ctx_vol))                   # (B, 1)
        pp = self.out_price(self.drop_price(ctx_price))             # (B, 1)
        return pv, pp


# ============================================================
# 3. 统一的预测输出结构（方便你打印、保存、画图）
# ============================================================
TargetType = Literal["volume", "price", "both"]
ModeType = Literal["single", "trend"]

@dataclass
class PredictResult:
    veg_name: str
    category: Optional[str]
    mode: ModeType
    target: TargetType
    months: int
    # 对应年月标签（例如 "2025-07"），长度为 months（trend）或 1（single）
    labels: List[str]
    # 预测值（真实量纲）
    volume: Optional[np.ndarray] = None
    price: Optional[np.ndarray] = None


# ============================================================
# 4. 数据准备：复刻训练特征工程（FEATURES）
#    注意：预测必须与训练使用相同的 features 顺序与计算方式
# ============================================================
def _detect_volume_col(df: pd.DataFrame) -> str:
    """兼容 volume / purchase_volume 两种列名"""
    if "volume" in df.columns:
        return "volume"
    if "purchase_volume" in df.columns:
        return "purchase_volume"
    raise ValueError("CSV 中未找到成交量字段：volume 或 purchase_volume")


def _ma5(s: pd.Series) -> pd.Series:
    """与训练一致的 5 期滑动均值"""
    return s.rolling(window=5, min_periods=1).mean()


def _load_and_prepare_df(csv_path: str) -> pd.DataFrame:
    """
    加载并构造训练同款特征列：
    FEATURES = ["avg_price","min_price","max_price","orders","vol_ma5_lag1","month_sin","month_cos","year_norm"]
    """
    df = pd.read_csv(csv_path, encoding="utf-8").copy()

    # 基础字段
    if "name" not in df.columns or "year" not in df.columns or "month" not in df.columns:
        raise ValueError("CSV 缺少必要列：name/year/month")

    df["name"] = df["name"].astype(str).str.strip()
    df["year"] = pd.to_numeric(df["year"], errors="coerce")
    df["month"] = pd.to_numeric(df["month"], errors="coerce")
    df = df.dropna(subset=["year", "month"])
    df["year"] = df["year"].astype(int)
    df["month"] = df["month"].astype(int)

    # 时间戳排序（与训练一致）
    df["ym"] = pd.to_datetime(df["year"].astype(str) + "-" + df["month"].astype(str) + "-01")
    df = df.sort_values(["name", "ym"]).reset_index(drop=True)

    # 价格相关（与训练一致）
    if "min_price" not in df.columns:
        df["min_price"] = 0.0
    if "max_price" not in df.columns:
        df["max_price"] = 0.0
    df["min_price"] = pd.to_numeric(df["min_price"], errors="coerce").fillna(0.0)
    df["max_price"] = pd.to_numeric(df["max_price"], errors="coerce").fillna(0.0)
    df["avg_price"] = (df["min_price"] + df["max_price"]) / 2.0

    # 订单量（与训练一致）
    if "orders" not in df.columns:
        df["orders"] = 0.0
    df["orders"] = pd.to_numeric(df["orders"], errors="coerce").fillna(0.0)

    # 季节性与时间趋势（与训练一致）
    df["month_sin"] = np.sin(2 * np.pi * df["month"] / 12)
    df["month_cos"] = np.cos(2 * np.pi * df["month"] / 12)
    year_min = df["year"].min()
    df["year_norm"] = df["year"] - year_min

    # 成交量目标平滑（与训练一致）
    vol_col = _detect_volume_col(df)
    df["vol_target"] = pd.to_numeric(df[vol_col], errors="coerce").fillna(0.0)

    # 训练时是按 veg_id 分组；推理阶段我们用 name 分组等价（同一蔬菜名一组）
    df["vol_ma5"] = df.groupby("name")["vol_target"].transform(_ma5)

    # 关键特征：历史成交量滞后项（与训练一致：shift(1) of vol_ma5）
    df["vol_ma5_lag1"] = df.groupby("name")["vol_ma5"].shift(1).fillna(0.0)

    return df


def _make_feature_frame(df_veg: pd.DataFrame, features: List[str]) -> np.ndarray:
    """抽取特征矩阵（未标准化）"""
    for col in features:
        if col not in df_veg.columns:
            # 兜底：缺失特征补 0（一般不会发生，因为我们在 _load_and_prepare_df 已构造）
            df_veg[col] = 0.0
    feat = df_veg[features].apply(pd.to_numeric, errors="coerce").fillna(0.0).values.astype(float)
    return feat


# ============================================================
# 5. 加载 meta + 模型（延迟加载，适合脚本与 Django）
# ============================================================
def _load_meta(meta_path: str) -> dict:
    with open(meta_path, "rb") as f:
        meta = pickle.load(f)

    # 训练产物中应当包含这些字段
    required_keys = ["scaler_X", "scaler_y_vol", "scaler_y_price", "label_encoder", "features", "lookback"]
    missing = [k for k in required_keys if k not in meta]
    if missing:
        raise ValueError(f"meta_lstm.pkl 缺少字段：{missing}；请确保训练脚本按约定保存。")

    return meta


def _infer_model_hyperparams_from_state_dict(state: Dict[str, torch.Tensor]) -> Tuple[int, int, int]:
    """
    从 state_dict 推断：hidden、embed_dim、n_vegs
    - hidden：由 lstm.weight_ih_l0 的 shape 推断：4*hidden
    - embed_dim & n_vegs：由 embed.weight 的 shape 推断
    """
    if "lstm.weight_ih_l0" not in state:
        raise ValueError("模型权重中缺少 lstm.weight_ih_l0，无法推断 hidden_size")
    if "embed.weight" not in state:
        raise ValueError("模型权重中缺少 embed.weight，无法推断 embedding 维度/类别数")

    hidden = state["lstm.weight_ih_l0"].shape[0] // 4
    n_vegs, embed_dim = state["embed.weight"].shape
    return hidden, embed_dim, n_vegs


def _load_model_and_data():
    """只在第一次调用时加载（全局缓存）"""
    global _MODEL, _META, _DF_ALL

    if _MODEL is not None and _META is not None and _DF_ALL is not None:
        return

    # 1) 加载 meta
    meta = _load_meta(_META_PATH)

    # 2) 加载并准备全量数据（用于：品类/蔬菜选择 + 构造最后 LOOKBACK 窗口）
    df_all = _load_and_prepare_df(_CSV_FILE)

    # 3) 加载模型权重并推断模型超参
    state = torch.load(_MODEL_PATH, map_location=_DEVICE)
    hidden, embed_dim, n_vegs_from_state = _infer_model_hyperparams_from_state_dict(state)

    # 4) 以 meta 为准构造模型输入维度
    features = meta["features"]
    n_features = len(features)

    # 5) 从 label_encoder 得到 n_vegs（应当与 state_dict 一致）
    le = meta["label_encoder"]
    n_vegs = len(le.classes_)
    if n_vegs != n_vegs_from_state:
        raise ValueError(
            f"类别数不一致：meta(label_encoder)={n_vegs}，state_dict(embed.weight)={n_vegs_from_state}。"
            "请确认 model_lstm.pth 与 meta_lstm.pkl 是否来自同一次训练。"
        )

    # 6) 构造模型并严格加载
    model = VegLSTM(
        n_features=n_features,
        n_vegs=n_vegs,
        hidden=hidden,
        embed_dim=embed_dim,
        # dropout 对推理无影响（eval 模式关闭），这里仅为结构一致
        dropout_vol=0.0,
        dropout_price=0.0,
    ).to(_DEVICE)

    model.load_state_dict(state, strict=True)
    model.eval()

    _MODEL = model
    _META = meta
    _DF_ALL = df_all


# ============================================================
# 6. 品类与蔬菜选择（你提出的交互顺序）
# ============================================================
def get_available_categories() -> List[str]:
    """返回所有品类 category（排序后），如果缺失则返回 ['全部']"""
    _load_model_and_data()
    if _DF_ALL is None:
        return ["全部"]

    if "category" not in _DF_ALL.columns:
        return ["全部"]

    cats = _DF_ALL["category"].dropna().astype(str).str.strip().unique().tolist()
    cats = sorted([c for c in cats if c != ""])
    return ["全部"] + cats if "全部" not in cats else cats


def get_available_vegetables(category: str = "全部") -> List[str]:
    """先选品类，再返回该品类下的蔬菜列表（按 name 排序）"""
    _load_model_and_data()
    if _DF_ALL is None:
        return []

    df = _DF_ALL
    if category != "全部" and "category" in df.columns:
        df = df[df["category"].astype(str) == str(category)]

    vegs = sorted(df["name"].dropna().astype(str).str.strip().unique().tolist())
    return vegs


# ============================================================
# 7. 预测核心：构造窗口、单月预测、趋势预测（3/6/9/12）
# ============================================================
def _build_last_window(veg_name: str) -> Tuple[np.ndarray, int, pd.Timestamp, Optional[str]]:
    """
    构造某蔬菜的最近 LOOKBACK 个时间步特征窗口（未标准化 -> 标准化由外部做）
    返回：
      - last_window_feats: (LOOKBACK, n_features)  未标准化
      - veg_id: int
      - last_ym: 最后一条历史记录的年月（用于生成未来标签）
      - category: 品类（若存在）
    """
    _load_model_and_data()
    assert _META is not None and _DF_ALL is not None

    features: List[str] = _META["features"]
    lookback: int = int(_META["lookback"])
    le = _META["label_encoder"]

    if veg_name not in le.classes_:
        raise ValueError(f"未找到蔬菜：{veg_name}")

    veg_id = int(le.transform([veg_name])[0])

    df_veg = _DF_ALL[_DF_ALL["name"] == veg_name].copy()
    if df_veg.empty:
        raise ValueError(f"未找到蔬菜历史数据：{veg_name}")
    if len(df_veg) < lookback:
        raise ValueError(f"历史数据不足（需要至少 {lookback} 条）：{veg_name}")

    df_veg = df_veg.sort_values("ym")
    last_rows = df_veg.iloc[-lookback:].copy()

    last_window_feats = _make_feature_frame(last_rows, features)  # (L, n_features)

    last_ym = pd.Timestamp(last_rows.iloc[-1]["ym"])
    category = None
    if "category" in df_veg.columns:
        category = str(df_veg.iloc[-1]["category"])
    return last_window_feats, veg_id, last_ym, category


def _future_labels(last_ym: pd.Timestamp, months: int) -> List[str]:
    """根据历史最后月份生成未来月份标签"""
    labels = []
    for i in range(1, months + 1):
        dt = last_ym + pd.DateOffset(months=i)
        labels.append(f"{dt.year}-{dt.month:02d}")
    return labels


def _predict_recursive(
    veg_name: str,
    months: int,
    target: TargetType,
) -> PredictResult:
    """
    统一递推预测：
    - months=1：就是“单步”预测下个月
    - months>1：递推生成趋势序列

    关键：为了更贴近训练时的特征含义，我们会在递推中更新：
    1) 时间特征 month_sin / month_cos / year_norm（必做）
    2) vol_ma5_lag1：用“最近 5 期成交量（含预测）”计算 MA5，再作为下一期 lag1（推荐）
    3) 价格特征 avg/min/max：如果在预测 price 或 both，则用预测价格回填（让后续预测可变化）
    """
    _load_model_and_data()
    assert _MODEL is not None and _META is not None

    features: List[str] = _META["features"]
    lookback: int = int(_META["lookback"])
    scaler_X = _META["scaler_X"]
    scaler_y_vol = _META["scaler_y_vol"]
    scaler_y_price = _META["scaler_y_price"]

    # 取最后 LOOKBACK 窗口（未标准化）
    window_unscaled, veg_id, last_ym, category = _build_last_window(veg_name)

    # 用于更新时间特征的 year_min：与 _load_and_prepare_df 一致（对同一 CSV 会一致）
    year_min_all = int(_DF_ALL["year"].min()) if _DF_ALL is not None else last_ym.year

    # 初始化成交量 MA5 的“滚动队列”（用历史 vol_target 最后 5 条）
    df_veg = _DF_ALL[_DF_ALL["name"] == veg_name].sort_values("ym")  # type: ignore
    vol_hist = df_veg["vol_target"].values.astype(float).tolist()
    vol_q = vol_hist[-5:] if len(vol_hist) >= 5 else vol_hist[:]  # 最近 5 期真实成交量

    # 初始化当前窗口（标准化后进模型）
    window_scaled = scaler_X.transform(window_unscaled).astype(np.float32)  # (L, n_features)
    x_window = torch.tensor(window_scaled, dtype=torch.float32).unsqueeze(0).to(_DEVICE)  # (1, L, n_features)
    veg_tensor = torch.tensor([veg_id], dtype=torch.long).to(_DEVICE)

    preds_vol_std: List[float] = []
    preds_price_std: List[float] = []

    # 为递推准备：记录“上一期的未标准化新行”，避免每次都回到原始 df 取最后一行
    last_row_unscaled = window_unscaled[-1].copy()

    for step in range(months):
        with torch.no_grad():
            pv, pp = _MODEL(x_window, veg_tensor)  # (1,1),(1,1)

        # 保存“标准化空间”的输出（与训练 y 一致）
        if target in ("volume", "both"):
            preds_vol_std.append(float(pv.cpu().item()))
        if target in ("price", "both"):
            preds_price_std.append(float(pp.cpu().item()))

        # 不是最后一步才需要更新窗口
        if step == months - 1:
            break

        # 计算下一期时间（用于更新 month_sin/cos/year_norm）
        next_dt = last_ym + pd.DateOffset(months=step + 1)
        next_month = int(next_dt.month)
        next_year = int(next_dt.year)

        month_sin_new = float(np.sin(2 * np.pi * next_month / 12))
        month_cos_new = float(np.cos(2 * np.pi * next_month / 12))
        year_norm_new = float(next_year - year_min_all)

        # 基于上一期最后一行特征，生成“下一期新行特征”（未标准化）
        new_row_unscaled = last_row_unscaled.copy()

        # 更新时间特征（必做）
        def _set_if_exist(col: str, val: float):
            if col in features:
                idx = features.index(col)
                new_row_unscaled[idx] = val

        _set_if_exist("month_sin", month_sin_new)
        _set_if_exist("month_cos", month_cos_new)
        _set_if_exist("year_norm", year_norm_new)

        # 如果预测 price 或 both，则用预测价格（先反标准化）回填价格特征
        if target in ("price", "both"):
            # pp 是标准化值 -> 反标准化得到真实价格
            p_std = np.array([[preds_price_std[-1]]], dtype=float)
            p_real = float(scaler_y_price.inverse_transform(p_std)[0, 0])

            # 训练时 avg/min/max 都来自同一行，推理时用预测价回填更合理
            _set_if_exist("avg_price", p_real)
            _set_if_exist("min_price", p_real)
            _set_if_exist("max_price", p_real)

        # 更新 vol_ma5_lag1（如果 feature 里有）
        if "vol_ma5_lag1" in features and target in ("volume", "both"):
            # pv 是标准化(log1p)后的值：先反标准化再 expm1 得到真实成交量
            v_std = np.array([[preds_vol_std[-1]]], dtype=float)
            v_log = scaler_y_vol.inverse_transform(v_std)       # log1p(volume)
            v_real = float(np.expm1(v_log)[0, 0])               # volume

            # 将预测成交量加入队列，计算新的 MA5
            vol_q.append(v_real)
            if len(vol_q) > 5:
                vol_q.pop(0)
            ma5_now = float(np.mean(vol_q))

            _set_if_exist("vol_ma5_lag1", ma5_now)

        # 将新行标准化、推进窗口：移除最早一行，追加新行
        new_row_scaled = scaler_X.transform(new_row_unscaled.reshape(1, -1)).astype(np.float32)[0]
        new_row_tensor = torch.tensor(new_row_scaled, dtype=torch.float32).view(1, 1, -1).to(_DEVICE)

        x_window = torch.cat([x_window[:, 1:, :], new_row_tensor], dim=1)

        # 迭代用：下一轮的 last_row 变为这次构造的新行
        last_row_unscaled = new_row_unscaled

    # 反标准化输出到真实量纲
    labels = _future_labels(last_ym, months)
    res = PredictResult(
        veg_name=veg_name,
        category=category,
        mode="trend" if months > 1 else "single",
        target=target,
        months=months,
        labels=labels if months > 1 else [labels[0]],
    )

    if target in ("volume", "both"):
        v_std_arr = np.array(preds_vol_std, dtype=float).reshape(-1, 1)
        v_log = scaler_y_vol.inverse_transform(v_std_arr)
        v_real = np.expm1(v_log).flatten()
        res.volume = v_real[: (months if months > 1 else 1)]

    if target in ("price", "both"):
        p_std_arr = np.array(preds_price_std, dtype=float).reshape(-1, 1)
        p_real = scaler_y_price.inverse_transform(p_std_arr).flatten()
        res.price = p_real[: (months if months > 1 else 1)]

    return res


def predict(
    category: str,
    veg_name: str,
    mode: ModeType,
    target: TargetType,
    months: int,
) -> Tuple[Optional[PredictResult], Optional[str]]:
    """
    统一对外接口（推荐你只调用这个）：
    - 先选 category 再选 veg_name（这里会做一致性校验）
    - mode:
        - "single": months 表示“预测未来第 months 个月”的单点（months 建议 1..12）
        - "trend":  months 表示“连续预测 months 个月”（只允许 3/6/9/12）
    - target: "volume" | "price" | "both"
    """
    try:
        _load_model_and_data()

        # 校验：蔬菜是否属于该品类（若 category=全部 则跳过）
        if category != "全部" and _DF_ALL is not None and "category" in _DF_ALL.columns:
            dfv = _DF_ALL[_DF_ALL["name"] == veg_name]
            if dfv.empty:
                return None, f"未找到蔬菜：{veg_name}"
            cat_real = str(dfv.iloc[-1]["category"])
            if str(category) != cat_real:
                return None, f"蔬菜 '{veg_name}' 不属于品类 '{category}'（它属于 '{cat_real}'）"

        # 参数约束
        if mode == "single":
            if not (1 <= months <= 12):
                return None, "单月预测 months 建议取 1~12（表示预测未来第 N 个月）"
            # 单月预测：递推 months 次，只取最后一个月
            tmp = _predict_recursive(veg_name=veg_name, months=months, target=target)
            # 只取最后一点
            last_label = tmp.labels[-1]
            out = PredictResult(
                veg_name=veg_name,
                category=tmp.category,
                mode="single",
                target=target,
                months=1,
                labels=[last_label],
                volume=(None if tmp.volume is None else np.array([tmp.volume[-1]])),
                price=(None if tmp.price is None else np.array([tmp.price[-1]])),
            )
            return out, None

        # trend
        if months not in (3, 6, 9, 12):
            return None, "趋势预测 months 只支持 3/6/9/12"
        out = _predict_recursive(veg_name=veg_name, months=months, target=target)
        out.mode = "trend"
        return out, None

    except Exception as e:
        return None, str(e)


# ============================================================
# 8. 命令行交互（可选）：按你设想的顺序选择
#    你不做 CLI 也没关系；Django/脚本都可以直接调用上面的函数
# ============================================================
def _cli():
    print("========== LSTM 预测（品类 -> 蔬菜 -> 模式）==========")

    # 1) 选择品类
    cats = get_available_categories()
    for i, c in enumerate(cats, start=1):
        print(f"{i:02d}. {c}")
    idx = int(input("请选择品类编号：").strip())
    category = cats[idx - 1]

    # 2) 选择蔬菜
    vegs = get_available_vegetables(category)
    if not vegs:
        print("该品类下没有蔬菜可选。")
        return
    for i, v in enumerate(vegs, start=1):
        print(f"{i:03d}. {v}")
    idx = int(input("请选择蔬菜编号：").strip())
    veg_name = vegs[idx - 1]

    # 3) 选择预测目标
    print("预测目标：1=成交量  2=价格  3=两者")
    t = input("请选择：").strip()
    target = "volume" if t == "1" else ("price" if t == "2" else "both")

    # 4) 选择预测模式
    print("预测模式：1=单月预测  2=趋势预测(3/6/9/12)")
    m = input("请选择：").strip()

    if m == "1":
        months = int(input("请输入要预测未来第几个月（1-12）：").strip())
        res, err = predict(category, veg_name, mode="single", target=target, months=months)
    else:
        months = int(input("请输入趋势预测月数（3/6/9/12）：").strip())
        res, err = predict(category, veg_name, mode="trend", target=target, months=months)

    if err:
        print("❌ 预测失败：", err)
        return

    assert res is not None
    print("\n========== 预测结果 ==========")
    print("品类：", res.category)
    print("蔬菜：", res.veg_name)
    print("模式：", res.mode)
    print("标签：", res.labels)

    if res.volume is not None:
        print("成交量预测：", np.round(res.volume, 4).tolist())
    if res.price is not None:
        print("价格预测：", np.round(res.price, 4).tolist())


if __name__ == "__main__":
    _cli()
