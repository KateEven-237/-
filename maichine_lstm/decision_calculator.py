import csv
from collections import defaultdict
from typing import List, Dict


# =========================
# 1. 读取 CSV 数据
# =========================
def load_csv(csv_path: str) -> List[Dict]:
    rows = []
    with open(csv_path, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def to_float(v):
    try:
        return float(v) if v not in (None, '', ' ') else 0.0
    except Exception:
        return 0.0


# =========================
# 2. 最近三个月加权聚合
# =========================
def aggregate_by_vegetable(rows: List[Dict]):
    data = defaultdict(lambda: defaultdict(lambda: {
        'volumes': [],
        'prices': [],
        'volatility': [],
        'heats': []
    }))

    for r in rows:
        name = r.get('name', '').strip()
        if not name:
            continue

        year = int(float(r.get('year', 0) or 0))
        month = int(float(r.get('month', 0) or 0))
        if not (2023 <= year <= 2025 and 1 <= month <= 12):
            continue

        key = f'{year}-{month:02d}'

        volume = to_float(r.get('volume'))
        min_p = to_float(r.get('min_price'))
        max_p = to_float(r.get('max_price'))
        heat = to_float(r.get('popularity'))

        if volume > 0:
            data[name][key]['volumes'].append(volume)

        if min_p > 0 or max_p > 0:
            price = (min_p + max_p) / 2 if min_p and max_p else max(min_p, max_p)
            data[name][key]['prices'].append(price)

        if min_p > 0 and max_p > 0:
            data[name][key]['volatility'].append(max_p - min_p)

        if heat > 0:
            data[name][key]['heats'].append(heat)

    aggregated = []

    for name, months in data.items():
        keys = sorted(months.keys())
        if not keys:
            continue

        recent = keys[-3:]
        weights = [0.5, 0.3, 0.2][:len(recent)]

        def wavg(field):
            total, wsum = 0.0, 0.0
            for w, k in zip(weights, recent):
                vals = months[k][field]
                if not vals:
                    continue
                total += (sum(vals) / len(vals)) * w
                wsum += w
            return total / wsum if wsum else 0.0

        aggregated.append({
            'name': name,
            'avg_volume': wavg('volumes'),
            'avg_price': wavg('prices'),
            'price_volatility': wavg('volatility'),
            'avg_hot': wavg('heats')
        })

    return aggregated


# =========================
# 3. 分位数等级
# =========================
def build_thresholds(values: List[float]):
    values = sorted(values)
    n = len(values)
    return {
        'low': values[int(n * 0.3)] if n else 0,
        'high': values[int(n * 0.7)] if n else 0
    }


def level(value, th):
    if value >= th['high']:
        return '高'
    if value >= th['low']:
        return '中'
    return '低'


def volatility_level(value, th):
    # 波动越小越稳
    if value <= th['low']:
        return '低'
    if value <= th['high']:
        return '中'
    return '高'


# =========================
# 4. 计算决策类型
# =========================
def calculate_decisions(aggregated: List[Dict]):
    valid = [d for d in aggregated if d['avg_volume'] > 0 and d['avg_price'] > 0]
    if not valid:
        return []

    vol_th = build_thresholds([d['avg_volume'] for d in valid])
    price_th = build_thresholds([d['avg_price'] for d in valid])
    hot_th = build_thresholds([d['avg_hot'] for d in valid])
    volat_th = build_thresholds([d['price_volatility'] for d in valid])

    max_v = max(d['avg_volume'] for d in valid)
    min_v = min(d['avg_volume'] for d in valid)
    max_p = max(d['avg_price'] for d in valid)
    min_p = min(d['avg_price'] for d in valid)
    max_h = max(d['avg_hot'] for d in valid)
    min_h = min(d['avg_hot'] for d in valid)

    results = []

    for d in valid:
        v_lv = level(d['avg_volume'], vol_th)
        p_lv = level(d['avg_price'], price_th)
        h_lv = level(d['avg_hot'], hot_th)
        vol_lv = volatility_level(d['price_volatility'], volat_th)

        nv = (d['avg_volume'] - min_v) / (max_v - min_v) if max_v > min_v else 0
        np = (d['avg_price'] - min_p) / (max_p - min_p) if max_p > min_p else 0
        nh = (d['avg_hot'] - min_h) / (max_h - min_h) if max_h > min_h else 0

        score = nh * 0.6 + (nv * 0.5 + np * 0.5) * 0.4

        # 重点推荐
        if h_lv == '高' and score >= 0.5 and (v_lv == '高' or p_lv in ['高', '中']) and vol_lv != '高':
            decision = '重点推荐'

        # 稳产保底
        elif h_lv in ['高', '中'] and score >= 0.3 and (v_lv == '高' or p_lv in ['中', '低']):
            decision = '稳产保底'

        else:
            decision = '不建议'

        results.append({
            'name': d['name'],
            'decision': decision,
            'score': round(score, 3),
            'volume_level': v_lv,
            'price_level': p_lv,
            'hot_level': h_lv,
            'volatility_level': vol_lv
        })

    return results


# =========================
# 5. 入口函数
# =========================
def run(csv_path: str):
    rows = load_csv(csv_path)
    aggregated = aggregate_by_vegetable(rows)
    return calculate_decisions(aggregated)


if __name__ == '__main__':
    res = run('Chongqing Vegetable data2023-2025.csv')
    for r in res:
        print(r)
