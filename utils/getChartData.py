from django.db.models import F
from myApp.models import *

from utils.getPublicData import *
from utils.query import *
import csv
import os
import json
from collections import defaultdict


def _build_overview_from_json_only(recommended_names, stable_names):
    """
    仅从 JSON 数据构建概览列表（当 CSV 加载失败时使用）
    """
    overview_list = []
    
    # 添加重点推荐
    for veg_name in recommended_names:
        overview_list.append({
            'vegetable_name': veg_name,
            'category': '其他',
            'decision_type': '重点推荐',
            'one_sentence': '基于随机森林模型推荐，热度高、销量与价格表现突出，价格风险可控',
            'decision': {
                'type': '重点推荐',
                'one_sentence': '基于随机森林模型推荐，热度高、销量与价格表现突出，价格风险可控',
                'reasons': [
                    '模型综合评估热度、销量、价格、订单数、价格波动等多个维度',
                    '在随机森林分类器中表现优秀，综合评分较高',
                    '价格波动控制良好，风险可控'
                ],
                'advice_items': [
                    '作为核心主栽品种，建议占当前种植面积的 40–60%',
                    '优先锁定稳定采购渠道，采用分批种植、分批上市的节奏',
                    '定期关注市场变化，如热度或价格明显转弱，及时调整种植计划'
                ]
            },
            'metrics': {
                'volume_level': '高',
                'order_level': '中',
                'price_level': '中',
                'volatility_level': '低',
                'hot_level': '高',
                'composite_score': 0.8,
                'avg_volume': 0,
                'avg_orders': 0,
                'avg_price': 0,
                'price_volatility': 0,
                'avg_hot_score': 0
            },
            'img': ''
        })
    
    # 添加稳产保底
    for veg_name in stable_names:
        overview_list.append({
            'vegetable_name': veg_name,
            'category': '其他',
            'decision_type': '稳产保底',
            'one_sentence': '基于随机森林模型推荐，热度中等以上、销量稳定、价格适中',
            'decision': {
                'type': '稳产保底',
                'one_sentence': '基于随机森林模型推荐，热度中等以上、销量稳定、价格适中',
                'reasons': [
                    '模型综合评估热度、销量、价格、订单数、价格波动等多个维度',
                    '在随机森林分类器中表现良好，综合评分中等',
                    '销量稳定，价格适中，适合作为稳产保障品种'
                ],
                'advice_items': [
                    '作为稳产保底品种，建议占当前种植面积的 20–40%',
                    '保持分批上市节奏，降低回调风险',
                    '持续跟踪市场变化，如发现热度明显提升，可适度上调种植占比'
                ]
            },
            'metrics': {
                'volume_level': '高',
                'order_level': '中',
                'price_level': '中',
                'volatility_level': '中',
                'hot_level': '中',
                'composite_score': 0.6,
                'avg_volume': 0,
                'avg_orders': 0,
                'avg_price': 0,
                'price_volatility': 0,
                'avg_hot_score': 0
            },
            'img': ''
        })
    
    return {
        'overview_list': overview_list,
        'total_count': len(overview_list),
        'recommended_count': len(recommended_names),
        'stable_count': len(stable_names)
    }


def getHomeFoundData():
    vegetabletableList = list(getvegetabletable())
    vegetableDealTopList = list(getvegetableDealTop())

    maxSth = vegetableDealTopList[0][2][:6]
    maxPrice = max([x[13] for x in vegetabletableList if x[13] is not None])
    maxCom = max([x[11] for x in vegetabletableList if x[11] is not None])
    maxDeal = max([x[10] for x in vegetabletableList if x[10] is not None])
    print(maxSth,maxPrice,maxCom,maxDeal)
    return maxSth,maxPrice,maxCom,maxDeal


def getHomeChartData():
    vegetableDealTopList = list(getvegetableDealTop())
    vegetableAddressTopList = list(getvegetableAddressTop())
    vegetableCAskList = list(getvegetableCAsk())
    x1Data = [x[2] for x in vegetableDealTopList]
    y1Data = [x[10] for x in vegetableDealTopList]
    y2Data = [x[11] for x in vegetableDealTopList]
    print(vegetableCAskList[0])
    x1Data2 = [x[0] for x in vegetableCAskList][:15]
    y1Data2 = [x[1] for x in vegetableCAskList][:15]

    funnelData = []
    for i in vegetableAddressTopList:

        funnelData.append({
            'name':i[0],
            'value':i[1]
        })

    print(x1Data,y1Data,y2Data)
    print(x1Data2,y1Data2)
    print(funnelData)
    return x1Data,y1Data,y2Data,x1Data2,y1Data2,funnelData


def changePwd(userInfo,passwordInfo):
    oldPwd = passwordInfo['oldPwd']
    newPwd = passwordInfo['ckdPwd']
    ckdPwd = passwordInfo['ckdPwd']

    user = User.objects.get(username=userInfo.username)

    if oldPwd != user.password : return '请输入正确原密码'
    if newPwd != ckdPwd : return '请确认两次密码输入一致'

    user.password = newPwd
    user.save()


def getChartOneData():
    """作物产品分析：数据来自 Spark 输出的 market_category / market_band / market_top。"""
    # 1) 品类分布（各品类的品种数）
    pieData = []
    try:
        rows = querys("SELECT category, products FROM market_category ORDER BY cnt DESC",
                      [], 'select') or []
        pieData = [{'name': r[0], 'value': int(r[1] or 0)} for r in rows if r[0]]
    except Exception:
        pieData = []

    # 2) 价格区间分布
    bands = ["0-5 元", "5-10 元", "10-20 元", "20-50 元", "50 元以上"]
    m = {}
    try:
        rows = querys("SELECT band, cnt FROM market_band", [], 'select') or []
        m = {r[0]: int(r[1] or 0) for r in rows}
    except Exception:
        m = {}
    x1Data1 = bands
    y1Data2 = [m.get(b, 0) for b in bands]

    # 3) 覆盖天数最多的品种 + 其均价
    x2Data1, y2Data1, y2Data2 = [], [], []
    try:
        rows = querys("SELECT product, days, avg_price FROM market_top "
                      "ORDER BY days DESC LIMIT 10", [], 'select') or []
        for name, days, price in rows:
            x2Data1.append(name)
            y2Data1.append(int(days or 0))
            y2Data2.append(float(price or 0))
    except Exception:
        pass

    return pieData, x1Data1, y1Data2, x2Data1, y2Data1, y2Data2


def getChartTwoData():
    vegetableCCountList = list(getvegetableCCount())
    buyPeopleCPeopleList = list(getbuyPeopleCPeople())

    x1Data1 = [x[0] for x in vegetableCCountList][:15]
    y1Data2 = [x[1] for x in vegetableCCountList][:15]

    x2Data1 = [x[0] for x in buyPeopleCPeopleList][:15]
    y2Data2 = [x[1] for x in buyPeopleCPeopleList][:15]

    return x1Data1,y1Data2,x2Data1,y2Data2

def getChartForData():
    vegetableRatioList = list(getvegetableRatio())
    vegetablerepurchNumList = list(getvegetableRepurchNum())

    x1Data1 = [x[0] for x in vegetableRatioList if x[0] is not None and x[3] is not None]
    y1Data2 = [x[3] for x in vegetableRatioList if x[0] is not None and x[3] is not None]


    x2Data1 = [x[2] for x in vegetablerepurchNumList if x[0] is not None]
    y2Data2 = [x[10] for x in vegetablerepurchNumList if x[0] is not None]

    print(x1Data1,y1Data2)
    print(x2Data1,y2Data2)
    return x1Data1,y1Data2,x2Data1,y2Data2


def getChartTirData():
    vegetableProvinceCList = list(getvegetableProvinceC())
    vegetablePAvgSumList = list(getvegetablePAvgSum())
    vegetablePAvgPeoleList = list(getvegetablePAvgPeole())

    x1Data1 = [x[0] for x in vegetablePAvgSumList if x[0] is not None]
    y1Data1 = [x[1] for x in vegetablePAvgSumList if x[0] is not None]
    y1Data2 = [x[2] for x in vegetablePAvgSumList if x[0] is not None]

    x2Data1 = [x[0] for x in vegetablePAvgPeoleList if x[0] is not None and x[1] is not None]
    y2Data1 = [x[1] for x in vegetablePAvgPeoleList if x[0] is not None and x[1] is not None]
    y2Data2 = [x[2] for x in vegetablePAvgPeoleList if x[0] is not None and x[1] is not None]

    print(x2Data1)
    print(y2Data1)

    mapData = []
    for i in vegetableProvinceCList:
        if i[0] != None:
            mapData.append({
                'name': i[0],
                'value': i[1]
            })

    def extract_province_name(full_name):
        # 先按顺序去掉后缀
        if full_name != None:
            if '自治区' in full_name:
                return full_name[:-3]  # 去掉"自治区"
            elif '回族自治区' in full_name:
                return full_name[:-5]  # 去掉"省"
            elif '新疆维吾尔自治区' in full_name:
                return full_name[:-8]  # 去掉"省"
            elif '省' in full_name:
                return full_name[:-1]  # 去掉"省"
            elif '市' in full_name:
                return full_name[:-1]  # 去掉"市"
            return full_name  # 返回原名


    mapRData = [{'name':extract_province_name(data['name']),'value':data['value']} for data in mapData]
    print(mapRData)
    return mapRData,x1Data1,y1Data2,y1Data1,x2Data1,y2Data1,y2Data2


# 品种名清洗：CSV 里有些名字是「品种+别名」拼接出来的，展示时统一到规范名
_NAME_CLEAN = {
    "黄瓜水果黄瓜": "水果黄瓜",
    "鲜百合甜百合": "甜百合",
    "辣椒薄皮椒": "薄皮椒",
    "萝卜白萝卜": "白萝卜",
}

# 品种 -> 本地商品图（自托管，避免外链破图）
_LOCAL_IMG = {}
try:
    import json as _json
    _img_path = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                             "utils", "product_images_local.json")
    with open(_img_path, encoding="utf-8") as _f:
        _LOCAL_IMG = _json.load(_f)
except Exception:
    _LOCAL_IMG = {}


def clean_name(name):
    name = (name or "").strip()
    return _NAME_CLEAN.get(name, name)


def load_chongqing_csv():
    """读取 2021-2026 月度蔬菜数据集，字段名映射为图表沿用的旧结构。"""
    root = os.path.dirname(os.path.dirname(__file__))
    csv_file_path = os.path.join(root, 'localData', 'csv', 'VegetableDate（2021-2026）.csv')
    encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb2312', 'gb18030']
    rows = []
    for encoding in encodings:
        try:
            with open(csv_file_path, 'r', encoding=encoding) as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if not any((row.get(k) or '').strip() for k in row.keys()):
                        continue
                    raw_name = row.get('name', '')
                    rows.append({
                        'img': row.get('img', ''),
                        'category': row.get('category', ''),
                        'name': clean_name(raw_name),
                        '_raw_name': raw_name,
                        'year': row.get('year', ''),
                        'month': row.get('month', ''),
                        'min_price': row.get('minPrice', ''),
                        'max_price': row.get('maxPrice', ''),
                        'avg_price': row.get('avgPrice', ''),
                        'volume': row.get('volume', ''),
                        'orders': row.get('orders', ''),
                        'popularity': row.get('popularity', ''),
                    })
            if rows:
                break
        except (UnicodeDecodeError, FileNotFoundError):
            continue
    return rows


def getHomeChartDataNew():
    """生成首页四个新图表的数据"""
    rows = load_chongqing_csv()
    
    # 可视化1：热度 TOP 榜（横向条形图）
    popularity_by_name = defaultdict(list)
    category_by_name = {}
    popularity_45_vegetables_full = []  # 存储热度为4和5的蔬菜信息（2025年）
    
    for row in rows:
        name = row.get('name', '').strip()
        category = row.get('category', '').strip()
        img_url = _LOCAL_IMG.get(name) or row.get('img', '').strip()
        try:
            # 只处理2025年的数据
            year = int(float(row.get('year', 0) or 0))
            if year != 2025:
                continue
            popularity = float(row.get('popularity', 0) or 0)
            if name:
                popularity_by_name[name].append(popularity)
                if name not in category_by_name:
                    category_by_name[name] = category
                # 存储热度为4或5的蔬菜信息（2025年）
                if popularity == 4 or popularity == 5:
                    # 检查是否已存在该蔬菜
                    existing = next((v for v in popularity_45_vegetables_full if v['name'] == name), None)
                    if existing:
                        # 如果新热度更高，更新热度值（保留最高热度）
                        if popularity > existing['popularity']:
                            existing['popularity'] = popularity
                        # 更新图片（使用最新的图片）
                        existing['img'] = img_url
                    else:
                        popularity_45_vegetables_full.append({
                            'name': name,
                            'category': category,
                            'popularity': popularity,
                            'img': img_url
                        })
        except (ValueError, TypeError):
            continue
    
    avg_popularity_list = []
    for name, popularity_list in popularity_by_name.items():
        if popularity_list:
            avg_popularity = sum(popularity_list) / len(popularity_list)
            avg_popularity_list.append((name, avg_popularity))
    
    top_popularity_list = sorted(avg_popularity_list, key=lambda x: x[1], reverse=True)[:20]
    # 确保热度为4和5的蔬菜列表按名称排序，与热度趋势保持一致
    popularity_45_vegetables_full_sorted = sorted(popularity_45_vegetables_full, key=lambda x: (x['popularity'], x['name']), reverse=True)
    chart1_data = {
        'names': [item[0] for item in top_popularity_list],
        'popularities': [item[1] for item in top_popularity_list],
        'categories': [category_by_name.get(item[0], '其他') for item in top_popularity_list],
        'top3_indices': [0, 1, 2] if len(top_popularity_list) >= 3 else list(range(len(top_popularity_list))),
        'popularity_5_list': popularity_45_vegetables_full_sorted  # 保持字段名不变以兼容前端
    }
    
    # 可视化2：销量 × 价格 决策矩阵（气泡散点图）- 优化版
    volume_by_name = defaultdict(list)
    price_by_name = defaultdict(list)
    orders_by_name = defaultdict(list)
    
    for row in rows:
        name = row.get('name', '').strip()
        if not name:
            continue
        try:
            volume = float(row.get('volume', 0) or 0)
            min_price = float(row.get('min_price', 0) or 0)
            max_price = float(row.get('max_price', 0) or 0)
            orders = float(row.get('orders', 0) or 0)
            
            if volume > 0:
                volume_by_name[name].append(volume)
            if min_price > 0 or max_price > 0:
                avg_price = (min_price + max_price) / 2 if (min_price > 0 and max_price > 0) else (min_price if min_price > 0 else max_price)
                price_by_name[name].append(avg_price)
            if orders > 0:
                orders_by_name[name].append(orders)
        except (ValueError, TypeError):
            continue
    
    # 收集所有蔬菜数据
    all_vegetables = []
    for name in set(list(volume_by_name.keys()) + list(price_by_name.keys())):
        if name in volume_by_name and name in price_by_name:
            avg_volume = sum(volume_by_name[name]) / len(volume_by_name[name])
            avg_price = sum(price_by_name[name]) / len(price_by_name[name])
            total_orders = sum(orders_by_name.get(name, [0]))
            
            all_vegetables.append({
                'name': name,
                'avg_volume': avg_volume,
                'avg_price': avg_price,
                'total_orders': total_orders,
                'category': category_by_name.get(name, '其他')
            })
    
    # 数据减法：计算推荐指数并筛选Top数据
    if len(all_vegetables) > 0:
        # 计算推荐指数（销量和价格的综合评分，归一化后加权）
        volumes = [v['avg_volume'] for v in all_vegetables]
        prices = [v['avg_price'] for v in all_vegetables]
        max_volume = max(volumes) if volumes else 1
        max_price = max(prices) if prices else 1
        min_volume = min(volumes) if volumes else 0
        min_price = min(prices) if prices else 0
        
        # 归一化并计算推荐指数（销量权重0.6，价格权重0.4）
        for v in all_vegetables:
            normalized_volume = (v['avg_volume'] - min_volume) / (max_volume - min_volume) if (max_volume - min_volume) > 0 else 0
            normalized_price = (v['avg_price'] - min_price) / (max_price - min_price) if (max_price - min_price) > 0 else 0
            v['recommend_score'] = normalized_volume * 0.6 + normalized_price * 0.4
        
        # 按推荐指数排序，取Top 20
        all_vegetables.sort(key=lambda x: x['recommend_score'], reverse=True)
        top_20_by_score = all_vegetables[:20]
        
        # 按销量排序，取Top 30%
        all_vegetables.sort(key=lambda x: x['avg_volume'], reverse=True)
        top_30_percent_count = max(1, int(len(all_vegetables) * 0.3))
        top_30_percent_by_volume = all_vegetables[:top_30_percent_count]
        
        # 合并两个集合（去重）
        selected_vegetables_dict = {}
        for v in top_20_by_score + top_30_percent_by_volume:
            if v['name'] not in selected_vegetables_dict:
                selected_vegetables_dict[v['name']] = v
        
        selected_vegetables = list(selected_vegetables_dict.values())
    else:
        selected_vegetables = []
    
    # 计算中位数作为分界线
    if len(selected_vegetables) > 0:
        volumes = [v['avg_volume'] for v in selected_vegetables]
        prices = [v['avg_price'] for v in selected_vegetables]
        volumes_sorted = sorted(volumes)
        prices_sorted = sorted(prices)
        volume_median = volumes_sorted[len(volumes_sorted) // 2] if volumes_sorted else 0
        price_median = prices_sorted[len(prices_sorted) // 2] if prices_sorted else 0
        
        # 计算决策类型
        for v in selected_vegetables:
            if v['avg_volume'] >= volume_median and v['avg_price'] >= price_median:
                v['decision_type'] = '重点推荐'  # 绿色
            elif v['avg_volume'] >= volume_median and v['avg_price'] < price_median:
                v['decision_type'] = '稳产保底'  # 黄色
            elif v['avg_volume'] < volume_median and v['avg_price'] >= price_median:
                v['decision_type'] = '特色溢价'  # 橙色
            else:
                v['decision_type'] = '不建议'  # 红色
        
        # 选择3-5个显示标签的蔬菜（优先选择重点推荐和稳产保底）
        label_candidates = [v for v in selected_vegetables if v['decision_type'] in ['重点推荐', '稳产保底']]
        if len(label_candidates) < 3:
            # 如果重点推荐和稳产保底不足3个，补充其他类型
            label_candidates = selected_vegetables[:5]
        else:
            label_candidates = label_candidates[:5]
        
        label_names = set([v['name'] for v in label_candidates])
        for v in selected_vegetables:
            v['show_label'] = v['name'] in label_names
    else:
        volume_median = 0
        price_median = 0
    
    # 构建返回数据
    chart2_names = [v['name'] for v in selected_vegetables]
    chart2_avg_volumes = [v['avg_volume'] for v in selected_vegetables]
    chart2_avg_prices = [v['avg_price'] for v in selected_vegetables]
    chart2_total_orders = [v['total_orders'] for v in selected_vegetables]
    chart2_categories = [v['category'] for v in selected_vegetables]
    chart2_decision_types = [v.get('decision_type', '不建议') for v in selected_vegetables]
    chart2_show_labels = [v.get('show_label', False) for v in selected_vegetables]
    
    chart2_data = {
        'names': chart2_names,
        'avg_volumes': chart2_avg_volumes,
        'avg_prices': chart2_avg_prices,
        'total_orders': chart2_total_orders,
        'categories': chart2_categories,
        'decision_types': chart2_decision_types,
        'show_labels': chart2_show_labels,
        'volume_median': volume_median,
        'price_median': price_median
    }
    
    # 可视化3：热度趋势折线图（显示热度为4和5的蔬菜，2025年1-12月数据）
    # 获取热度为4和5的蔬菜名称列表（按名称排序，与热度榜保持一致）
    popularity_45_names = [item['name'] for item in popularity_45_vegetables_full_sorted]
    popularity_45_names = list(set(popularity_45_names))  # 去重
    popularity_45_names = sorted(popularity_45_names)  # 按名称排序，确保顺序一致
    
    # 按月份统计热度（2025年1-12月）
    heat_by_month_name = defaultdict(lambda: defaultdict(list))
    months_set = set()
    
    for row in rows:
        name = row.get('name', '').strip()
        if name not in popularity_45_names:  # 只处理热度为4或5的蔬菜
            continue
        try:
            year = int(float(row.get('year', 0) or 0))
            month = int(float(row.get('month', 0) or 0))
            # 只处理2025年的数据
            if year != 2025:
                continue
            # 统一使用 popularity 作为热度来源
            popularity = float(row.get('popularity', 0) or 0)
            
            if 1 <= month <= 12 and popularity > 0:
                months_set.add(month)
                heat_by_month_name[month][name].append(popularity)
        except (ValueError, TypeError):
            continue
    
    months = sorted(months_set) if months_set else list(range(1, 13))
    
    # 计算每个蔬菜每月的平均热度
    name_heat_by_month = defaultdict(lambda: defaultdict(float))
    for month in months:
        for name, heat_list in heat_by_month_name[month].items():
            if heat_list:
                name_heat_by_month[name][month] = sum(heat_list) / len(heat_list)
    
    # 为每个蔬菜生成趋势数据（2025年1-12月）
    chart3_series_list = []
    month_labels = [f"{m}月" for m in range(1, 13)]  # 生成1-12月的标签
    for name in popularity_45_names:
        data = []
        for month in range(1, 13):  # 1-12月
            data.append(name_heat_by_month[name].get(month, 0))
        chart3_series_list.append({
            'name': name,
            'data': data
        })
    
    chart3_data = {
        'years': month_labels,  # 使用月份标签
        'series_list': chart3_series_list  # 包含所有热度为4和5的蔬菜数据
    }
    
    # 可视化4：月份 × 蔬菜 热力图
    # 使用热度TOP20的蔬菜
    top20_names = [name for name, _ in sorted(avg_popularity_list, key=lambda x: x[1], reverse=True)[:20]]
    
    volume_by_month_name = defaultdict(lambda: defaultdict(list))
    
    for row in rows:
        name = row.get('name', '').strip()
        if name not in top20_names:
            continue
        try:
            month = int(float(row.get('month', 0) or 0))
            volume = float(row.get('volume', 0) or 0)
            
            if 1 <= month <= 12 and volume > 0:
                volume_by_month_name[month][name].append(volume)
        except (ValueError, TypeError):
            continue
    
    months = list(range(1, 13))
    chart4_data_matrix = []
    
    for name in top20_names:
        row_data = []
        for month in months:
            if name in volume_by_month_name[month]:
                avg_volume = sum(volume_by_month_name[month][name]) / len(volume_by_month_name[month][name])
                row_data.append(avg_volume)
            else:
                row_data.append(0)
        chart4_data_matrix.append(row_data)
    
    chart4_data = {
        'names': top20_names,
        'months': months,
        'data': chart4_data_matrix
    }
    
    return chart1_data, chart2_data, chart3_data, chart4_data


def get_decision_advice_data(vegetable_name=None):
    """
    生成决策建议数据（基于新方案：销量 + 稳定性 + 收益风险）
    
    核心规则：
    🟢 重点推荐：销量等级=高 AND 订单等级=高或中 AND 价格波动≠高
    🟡 稳产保底：销量等级=高 AND 价格水平=中或低
    
    如果提供 vegetable_name，返回该蔬菜的详细决策建议
    如果不提供，返回多个蔬菜的概览列表（重点推荐和稳产保底，各Top 5-8）
    
    优先从 recommend_result.json 读取训练结果，如果文件不存在则回退到原有逻辑
    """
    # =============== 优先从 JSON 文件读取训练结果 ===============
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    json_path = os.path.join(BASE_DIR, 'maichine_Randomforest', 'recommend_result.json')
    
    # 如果指定了蔬菜名称，需要返回详细信息，跳过 JSON 读取
    if not vegetable_name and os.path.exists(json_path):
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                json_data = json.load(f)
            
            recommended_names = [clean_name(n) for n in json_data.get('重点推荐', [])]
            stable_names = [clean_name(n) for n in json_data.get('稳产保底', [])]
            # 清洗后可能出现重名，去重保序
            recommended_names = list(dict.fromkeys(recommended_names))
            stable_names = list(dict.fromkeys(stable_names))
            
            if recommended_names or stable_names:
                print(f"✓ 从 JSON 文件读取推荐结果: 重点推荐 {len(recommended_names)} 个, 稳产保底 {len(stable_names)} 个")
                
                # 从 CSV 加载数据以获取蔬菜的其他信息（category, img等）
                try:
                    rows = load_chongqing_csv()
                    if not rows:
                        print("Warning: No CSV data loaded for metadata")
                        # 如果 CSV 加载失败，仍然返回基本结构
                        return _build_overview_from_json_only(recommended_names, stable_names)
                except Exception as e:
                    print(f"Warning: Error loading CSV for metadata: {e}")
                    return _build_overview_from_json_only(recommended_names, stable_names)
                
                # 从 CSV 中提取蔬菜的元数据（category, img）
                category_by_name = {}
                img_by_name = {}
                for row in rows:
                    name = row.get('name', '').strip()
                    if not name:
                        continue
                    category = row.get('category', '').strip()
                    if name not in category_by_name and category:
                        category_by_name[name] = category
                    img = _LOCAL_IMG.get(clean_name(row.get('name', ''))) or row.get('img', '').strip()
                    if name not in img_by_name and img:
                        img_by_name[name] = img
                
                # 组装 overview_list
                overview_list = []
                
                # 添加重点推荐
                for veg_name in recommended_names:
                    overview_list.append({
                        'vegetable_name': veg_name,
                        'category': category_by_name.get(veg_name, '其他'),
                        'decision_type': '重点推荐',
                        'one_sentence': '基于随机森林模型推荐，热度高、销量与价格表现突出，价格风险可控',
                        'decision': {
                            'type': '重点推荐',
                            'one_sentence': '基于随机森林模型推荐，热度高、销量与价格表现突出，价格风险可控',
                            'reasons': [
                                '模型综合评估热度、销量、价格、订单数、价格波动等多个维度',
                                '在随机森林分类器中表现优秀，综合评分较高',
                                '价格波动控制良好，风险可控'
                            ],
                            'advice_items': [
                                '作为核心主栽品种，建议占当前种植面积的 40–60%',
                                '优先锁定稳定采购渠道，采用分批种植、分批上市的节奏',
                                '定期关注市场变化，如热度或价格明显转弱，及时调整种植计划'
                            ]
                        },
                        'metrics': {
                            'volume_level': '高',
                            'order_level': '中',
                            'price_level': '中',
                            'volatility_level': '低',
                            'hot_level': '高',
                            'composite_score': 0.8,
                            'avg_volume': 0,
                            'avg_orders': 0,
                            'avg_price': 0,
                            'price_volatility': 0,
                            'avg_hot_score': 0
                        },
                        'img': img_by_name.get(veg_name, '')
                    })
                
                # 添加稳产保底
                for veg_name in stable_names:
                    overview_list.append({
                        'vegetable_name': veg_name,
                        'category': category_by_name.get(veg_name, '其他'),
                        'decision_type': '稳产保底',
                        'one_sentence': '基于随机森林模型推荐，热度中等以上、销量稳定、价格适中',
                        'decision': {
                            'type': '稳产保底',
                            'one_sentence': '基于随机森林模型推荐，热度中等以上、销量稳定、价格适中',
                            'reasons': [
                                '模型综合评估热度、销量、价格、订单数、价格波动等多个维度',
                                '在随机森林分类器中表现良好，综合评分中等',
                                '销量稳定，价格适中，适合作为稳产保障品种'
                            ],
                            'advice_items': [
                                '作为稳产保底品种，建议占当前种植面积的 20–40%',
                                '保持分批上市节奏，降低回调风险',
                                '持续跟踪市场变化，如发现热度明显提升，可适度上调种植占比'
                            ]
                        },
                        'metrics': {
                            'volume_level': '高',
                            'order_level': '中',
                            'price_level': '中',
                            'volatility_level': '中',
                            'hot_level': '中',
                            'composite_score': 0.6,
                            'avg_volume': 0,
                            'avg_orders': 0,
                            'avg_price': 0,
                            'price_volatility': 0,
                            'avg_hot_score': 0
                        },
                        'img': img_by_name.get(veg_name, '')
                    })
                
                return {
                    'overview_list': overview_list,
                    'total_count': len(overview_list),
                    'recommended_count': len(recommended_names),
                    'stable_count': len(stable_names)
                }
        except Exception as e:
            print(f"Warning: 读取 JSON 文件失败: {e}，回退到原有逻辑")
            import traceback
            traceback.print_exc()
    
    # =============== 原有逻辑（回退方案） ===============
    try:
        rows = load_chongqing_csv()
        if not rows:
            print("Warning: No CSV data loaded")
            return None
        print(f"Loaded {len(rows)} rows from CSV")
    except Exception as e:
        print(f"Error loading CSV: {e}")
        import traceback
        traceback.print_exc()
        return None
    
    def to_float(value):
        try:
            return float(value) if value else 0.0
        except (TypeError, ValueError):
            return 0.0
    
    # =============== 第1步：按蔬菜聚合（多期聚合，建议≥2年） ===============
    # 2025-12 调整：
    #  - CSV 中已不再提供 hot_score，仅保留 popularity 作为热度来源
    #  - 聚合时按「月份」归组，后续对最近三个月做加权，类似市场环境摘要
    vegetable_data = defaultdict(lambda: defaultdict(lambda: {
        'volumes': [],
        'orders': [],
        'min_prices': [],
        'max_prices': [],
        'heats': []  # 使用 popularity 作为热度
    }))
    category_by_name = {}  # 存储每个蔬菜的品类
    img_by_name = {}  # 存储每个蔬菜的图片
    
    for row in rows:
        name = row.get('name', '').strip()
        if not name:
            continue
        
        # 记录品类信息
        category = row.get('category', '').strip()
        if name not in category_by_name and category:
            category_by_name[name] = category
        
        # 记录图片信息
        img = _LOCAL_IMG.get(clean_name(row.get('name', ''))) or row.get('img', '').strip()
        if name not in img_by_name and img:
            img_by_name[name] = img
        
        year = row.get('year', '').strip()
        month = row.get('month', '').strip()
        try:
            year_int = int(float(year)) if year else None
            month_int = int(float(month)) if month else None
            # 只处理2023-2025年的数据，且月份合法
            if year_int and month_int and 2023 <= year_int <= 2025 and 1 <= month_int <= 12:
                volume = to_float(row.get('volume'))
                orders = to_float(row.get('orders'))
                min_price = to_float(row.get('min_price'))
                max_price = to_float(row.get('max_price'))
                # 热度：统一使用 popularity
                popularity = to_float(row.get('popularity'))
                heat_value = popularity if popularity > 0 else 0

                key = f"{year_int}-{month_int:02d}"
                month_bucket = vegetable_data[name][key]
                
                if volume > 0:
                    month_bucket['volumes'].append(volume)
                if orders > 0:
                    month_bucket['orders'].append(orders)
                if min_price > 0 or max_price > 0:
                    month_bucket['min_prices'].append(min_price)
                    month_bucket['max_prices'].append(max_price)
                if heat_value > 0:
                    month_bucket['heats'].append(heat_value)
        except (ValueError, TypeError):
            continue
    
    # 计算聚合指标（更看重最近三个月）
    aggregated_data = []
    for name, month_map in vegetable_data.items():
        # 将月份按时间排序
        month_keys = sorted(month_map.keys())
        if not month_keys:
            continue

        # 必须整体上有销量数据（任意月份有销量即可）
        has_volume = any(len(month_map[m]['volumes']) > 0 for m in month_keys)
        if not has_volume:
            continue

        # 最近三个月（类似市场环境摘要 current_keys 的逻辑）
        recent_keys = month_keys[-3:]
        # 对应的权重（0.5, 0.3, 0.2），根据实际月份数截断
        base_weights = [0.5, 0.3, 0.2]
        weights = base_weights[:len(recent_keys)]

        def weighted_avg(field_name):
            total = 0.0
            w_sum = 0.0
            for w, mk in zip(weights, recent_keys):
                bucket = month_map[mk]
                values = bucket[field_name]
                if not values:
                    continue
                # 月内先取均值
                month_mean = sum(values) / len(values)
                total += month_mean * w
                w_sum += w
            # 如果最近三个月都没有这个字段，则退化为所有月份的简单均值
            if w_sum == 0.0:
                all_values = []
                for mk in month_keys:
                    all_values.extend(month_map[mk][field_name])
                if not all_values:
                    return 0.0
                return sum(all_values) / len(all_values)
            return total / w_sum

        # 销量（按月加权）
        avg_volume = weighted_avg('volumes')
        # 订单数
        avg_orders = weighted_avg('orders')

        # 价格：先在月内合成均价，再跨月加权
        def weighted_price():
            total = 0.0
            w_sum = 0.0
            for w, mk in zip(weights, recent_keys):
                bucket = month_map[mk]
                min_prices = bucket['min_prices']
                max_prices = bucket['max_prices']
                month_prices = []
                for min_p, max_p in zip(min_prices, max_prices):
                    if min_p > 0 and max_p > 0:
                        month_prices.append((min_p + max_p) / 2)
                    elif min_p > 0:
                        month_prices.append(min_p)
                    elif max_p > 0:
                        month_prices.append(max_p)
                if not month_prices:
                    continue
                month_mean = sum(month_prices) / len(month_prices)
                total += month_mean * w
                w_sum += w
            if w_sum == 0.0:
                # 退化为全部月份
                all_prices = []
                for mk in month_keys:
                    min_prices = month_map[mk]['min_prices']
                    max_prices = month_map[mk]['max_prices']
                    for min_p, max_p in zip(min_prices, max_prices):
                        if min_p > 0 and max_p > 0:
                            all_prices.append((min_p + max_p) / 2)
                        elif min_p > 0:
                            all_prices.append(min_p)
                        elif max_p > 0:
                            all_prices.append(max_p)
                if not all_prices:
                    return 0.0
                return sum(all_prices) / len(all_prices)
            return total / w_sum

        avg_price = weighted_price()

        # 价格波动：同样按月先算 (max-min) 再跨月加权
        def weighted_volatility():
            total = 0.0
            w_sum = 0.0
            for w, mk in zip(weights, recent_keys):
                bucket = month_map[mk]
                min_prices = bucket['min_prices']
                max_prices = bucket['max_prices']
                month_vols = []
                min_len = min(len(min_prices), len(max_prices))
                for i in range(min_len):
                    min_p = min_prices[i]
                    max_p = max_prices[i]
                    if min_p > 0 and max_p > 0:
                        month_vols.append(max_p - min_p)
                if not month_vols:
                    continue
                month_mean = sum(month_vols) / len(month_vols)
                total += month_mean * w
                w_sum += w
            if w_sum == 0.0:
                all_vols = []
                for mk in month_keys:
                    bucket = month_map[mk]
                    min_prices = bucket['min_prices']
                    max_prices = bucket['max_prices']
                    min_len = min(len(min_prices), len(max_prices))
                    for i in range(min_len):
                        min_p = min_prices[i]
                        max_p = max_prices[i]
                        if min_p > 0 and max_p > 0:
                            all_vols.append(max_p - min_p)
                if not all_vols:
                    return 0.0
                return sum(all_vols) / len(all_vols)
            return total / w_sum

        price_volatility = weighted_volatility()

        # 热度：使用 popularity，按最近三个月加权
        avg_hot_score = weighted_avg('heats')
        
        aggregated_data.append({
            'name': name,
            'avg_volume': avg_volume,
            'avg_orders': avg_orders,
            'avg_price': avg_price,
            'price_volatility': price_volatility,
            'avg_hot_score': avg_hot_score
        })
    
    if not aggregated_data:
        print("Warning: No aggregated data after processing")
        if vegetable_name:
            return None
        return {
            'overview_list': [],
            'total_count': 0,
            'recommended_count': 0,
            'stable_count': 0
        }
    
    # =============== 第2步：分位数分级（相对等级） ===============
    # 过滤掉异常数据（销量为0或价格异常的数据）
    # 注意：热度可以为0，不进行过滤
    valid_data = [d for d in aggregated_data if d['avg_volume'] > 0 and d['avg_price'] > 0]
    
    # 为没有热度数据的记录设置默认值0
    for d in valid_data:
        if 'avg_hot_score' not in d:
            d['avg_hot_score'] = 0
    
    if not valid_data:
        print("Warning: No valid data after filtering")
        return {
            'overview_list': [],
            'total_count': 0,
            'recommended_count': 0,
            'stable_count': 0
        }
    
    volumes = [d['avg_volume'] for d in valid_data]
    orders = [d['avg_orders'] for d in valid_data]
    prices = [d['avg_price'] for d in valid_data]
    volatilities = [d['price_volatility'] for d in valid_data]
    hot_scores = [d['avg_hot_score'] for d in valid_data]
    
    volumes_sorted = sorted(volumes)
    orders_sorted = sorted(orders)
    prices_sorted = sorted(prices)
    volatilities_sorted = sorted(volatilities)  # 波动性：值越小越稳定
    hot_scores_sorted = sorted(hot_scores)
    
    n = len(valid_data)
    
    # ① 销量等级：前30%=高，中间40%=中，后30%=低
    # 使用更安全的分位数计算
    volume_high_idx = min(int(n * 0.7), n - 1) if n > 0 else 0
    volume_low_idx = max(int(n * 0.3), 0) if n > 0 else 0
    volume_high_threshold = volumes_sorted[volume_high_idx] if n > 0 else 0
    volume_low_threshold = volumes_sorted[volume_low_idx] if n > 0 else 0
    
    # ② 订单等级：前40%=高，中间40%=中，后20%=低
    order_high_idx = min(int(n * 0.6), n - 1) if n > 0 else 0
    order_low_idx = max(int(n * 0.2), 0) if n > 0 else 0
    order_high_threshold = orders_sorted[order_high_idx] if n > 0 else 0
    order_low_threshold = orders_sorted[order_low_idx] if n > 0 else 0
    
    # ③ 价格波动等级：后30%（最稳）=低，中间=中，前30%（最不稳）=高
    # 注意：波动性值越小越稳定，所以分位数要反过来
    volatility_low_idx = max(int(n * 0.3), 0) if n > 0 else 0
    volatility_high_idx = min(int(n * 0.7), n - 1) if n > 0 else 0
    volatility_low_threshold = volatilities_sorted[volatility_low_idx] if n > 0 else 0
    volatility_high_threshold = volatilities_sorted[volatility_high_idx] if n > 0 else 0
    
    # ④ 价格水平：前30%=高，中间=中，后30%=低
    price_high_idx = min(int(n * 0.7), n - 1) if n > 0 else 0
    price_low_idx = max(int(n * 0.3), 0) if n > 0 else 0
    price_high_threshold = prices_sorted[price_high_idx] if n > 0 else 0
    price_low_threshold = prices_sorted[price_low_idx] if n > 0 else 0
    
    # ⑤ 热度等级：前30%=高，中间40%=中，后30%=低
    hot_high_idx = min(int(n * 0.7), n - 1) if n > 0 else 0
    hot_low_idx = max(int(n * 0.3), 0) if n > 0 else 0
    hot_high_threshold = hot_scores_sorted[hot_high_idx] if n > 0 else 0
    hot_low_threshold = hot_scores_sorted[hot_low_idx] if n > 0 else 0
    
    print(f"分级阈值 - 销量: 低<{volume_low_threshold:.2f}<=中<{volume_high_threshold:.2f}<=高")
    print(f"分级阈值 - 订单: 低<{order_low_threshold:.2f}<=中<{order_high_threshold:.2f}<=高")
    print(f"分级阈值 - 价格: 低<{price_low_threshold:.2f}<=中<{price_high_threshold:.2f}<=高")
    print(f"分级阈值 - 热度: 低<{hot_low_threshold:.2f}<=中<{hot_high_threshold:.2f}<=高")
    
    # 分级函数
    def get_volume_level(value):
        if value >= volume_high_threshold:
            return '高'
        elif value >= volume_low_threshold:
            return '中'
        else:
            return '低'
    
    def get_order_level(value):
        if value >= order_high_threshold:
            return '高'
        elif value >= order_low_threshold:
            return '中'
        else:
            return '低'
    
    def get_volatility_level(value):
        # 波动性：值越小越稳定
        if value <= volatility_low_threshold:
            return '低'  # 最稳定
        elif value <= volatility_high_threshold:
            return '中'
        else:
            return '高'  # 最不稳定
    
    def get_price_level(value):
        if value >= price_high_threshold:
            return '高'
        elif value >= price_low_threshold:
            return '中'
        else:
            return '低'
    
    def get_hot_level(value):
        if value >= hot_high_threshold:
            return '高'
        elif value >= hot_low_threshold:
            return '中'
        else:
            return '低'
    
    # =============== 第3步：计算综合评分（热度60% + 销量/价格40%） ===============
    # 归一化数据并计算综合评分
    if len(valid_data) > 0:
        # 获取最大值和最小值用于归一化
        max_volume = max(volumes) if volumes else 1
        min_volume = min(volumes) if volumes else 0
        max_price = max(prices) if prices else 1
        min_price = min(prices) if prices else 0
        max_hot = max(hot_scores) if hot_scores else 1
        min_hot = min(hot_scores) if hot_scores else 0
        
        # 计算每个蔬菜的综合评分
        for veg_data in valid_data:
            # 归一化销量（0-1）
            normalized_volume = (veg_data['avg_volume'] - min_volume) / (max_volume - min_volume) if (max_volume - min_volume) > 0 else 0
            # 归一化价格（0-1）
            normalized_price = (veg_data['avg_price'] - min_price) / (max_price - min_price) if (max_price - min_price) > 0 else 0
            # 归一化热度（0-1）
            normalized_hot = (veg_data['avg_hot_score'] - min_hot) / (max_hot - min_hot) if (max_hot - min_hot) > 0 else 0
            
            # 综合评分：热度60% + (销量+价格)/2 * 40%
            # 销量和价格各占20%
            volume_price_score = (normalized_volume * 0.5 + normalized_price * 0.5) * 0.4
            hot_score_weighted = normalized_hot * 0.6
            veg_data['composite_score'] = hot_score_weighted + volume_price_score
    
    # =============== 第4步：核心决策规则（基于热度60%的综合评分） ===============
    def calculate_decision(veg_data):
        volume_level = get_volume_level(veg_data['avg_volume'])
        order_level = get_order_level(veg_data['avg_orders'])
        price_level = get_price_level(veg_data['avg_price'])
        volatility_level = get_volatility_level(veg_data['price_volatility'])
        hot_level = get_hot_level(veg_data['avg_hot_score'])
        composite_score = veg_data.get('composite_score', 0)
        
        category = category_by_name.get(veg_data['name'], '其他')
        
        decision_type = None
        one_sentence = ""
        reasons = []
        advice_items = []
        
        # 🟢 重点推荐：热度等级=高 AND 综合评分高 AND (销量等级=高 OR 价格等级=高或中)
        # 热度占比60%，所以热度高是必要条件
        is_recommended = (
            hot_level == '高' and
            composite_score >= 0.5 and  # 综合评分阈值
            (volume_level == '高' or price_level in ['高', '中']) and
            volatility_level != '高'
        )
        
        # 🟡 稳产保底：热度等级=中或高 AND 综合评分中等 AND (销量等级=高 OR 价格水平=中或低)
        is_stable = (
            hot_level in ['高', '中'] and
            composite_score >= 0.3 and  # 综合评分阈值（较低）
            (volume_level == '高' or price_level in ['中', '低'])
        )
        
        # 优先级规则：同时满足🟢和🟡的，优先归为🟢重点推荐
        if is_recommended:
            decision_type = '重点推荐'
            one_sentence = '最近三个月热度高、销量与价格表现突出，价格风险可控，适合作为主栽品种'
            # 强调：热度占比60%，并说明“最近三个月”加权口径
            reasons = [
                f'最近三个月热度等级为高（热度权重60%），关注度显著高于大部分同类品种',
                '在“热度60% + 销量/价格40%”综合评分下整体表现优秀，且价格波动不高',
                '近三个月销量或价格表现持续位于较高水平，体现出稳定且可靠的市场需求'
            ]
            advice_items = [
                '作为核心主栽品种，建议占当前种植面积的 40–60%，可在有销路保障的前提下适度扩种',
                '优先锁定稳定采购渠道，并采用分批种植、分批上市的节奏，降低集中上市的价格风险',
                '定期复盘最近三个月的热度和成交情况，如热度或价格明显转弱，及时收缩扩种计划'
            ]
        elif is_stable:
            decision_type = '稳产保底'
            one_sentence = '最近三个月热度中等以上、销量稳定、价格适中，适合作为稳产保障品种'
            # 强调“中高热度 + 稳定销量/价格”的稳健角色
            reasons = [
                f'最近三个月热度等级为{hot_level}（热度权重60%），关注度保持在中等及以上水平',
                '在“热度60% + 销量/价格40%”综合评分下表现良好，销量或价格近三个月较为平稳',
                '价格水平处于中等或略偏低区间，有利于出货，适合作为稳定现金流基础品种'
            ]
            advice_items = [
                '建议作为稳产保底品种，当前种植面积可控制在总面积的 20–40%，以稳定出货、平滑收益为主',
                '避免在短期价格上行时盲目大幅扩种，保持分批上市节奏，降低回调风险',
                '持续跟踪最近三个月的销量与价格，如发现热度和综合评分明显提升，可适度上调种植占比'
            ]
        else:
            # 其他情况不归入重点推荐或稳产保底
            decision_type = '需关注'
            one_sentence = '数据需进一步分析'
            reasons = ['数据需进一步分析']
            advice_items = ['谨慎评估', '关注市场变化']
        
        return {
            'vegetable_name': veg_data['name'],
            'category': category,
            'decision': {
                'type': decision_type,
                'one_sentence': one_sentence,
                'reasons': reasons[:3],
                'advice_items': advice_items
            },
            'metrics': {
                'volume_level': volume_level,
                'order_level': order_level,
                'price_level': price_level,
                'volatility_level': volatility_level,
                'hot_level': hot_level,
                'composite_score': round(composite_score, 3),
                'avg_volume': round(veg_data['avg_volume'], 2),
                'avg_orders': round(veg_data['avg_orders'], 2),
                'avg_price': round(veg_data['avg_price'], 2),
                'price_volatility': round(veg_data['price_volatility'], 2),
                'avg_hot_score': round(veg_data['avg_hot_score'], 2)
            }
        }
    
    # 如果指定了蔬菜名称，返回该蔬菜的详细信息
    if vegetable_name:
        for veg_data in valid_data:
            if veg_data['name'] == vegetable_name:
                return calculate_decision(veg_data)
        # 如果没找到，尝试从全部数据中查找
        for veg_data in aggregated_data:
            if veg_data['name'] == vegetable_name:
                return calculate_decision(veg_data)
        return None
    
    # =============== 第4步：数量控制（各Top 5-8） ===============
    # 分别收集重点推荐和稳产保底
    recommended_list = []  # 🟢 重点推荐
    stable_list = []  # 🟡 稳产保底
    
    # 先收集所有满足条件的蔬菜（不立即分类）
    candidate_recommended = []  # 满足重点推荐条件的候选
    candidate_stable = []  # 满足稳产保底条件的候选
    
    # 使用过滤后的有效数据
    for veg_data in valid_data:
        # 使用与calculate_decision相同的判断逻辑
        volume_level = get_volume_level(veg_data['avg_volume'])
        price_level = get_price_level(veg_data['avg_price'])
        volatility_level = get_volatility_level(veg_data['price_volatility'])
        hot_level = get_hot_level(veg_data['avg_hot_score'])
        composite_score = veg_data.get('composite_score', 0)
        
        # 🟢 重点推荐：热度等级=高 AND 综合评分高 AND (销量等级=高 OR 价格等级=高或中)
        is_recommended = (
            hot_level == '高' and
            composite_score >= 0.5 and
            (volume_level == '高' or price_level in ['高', '中']) and
            volatility_level != '高'
        )
        
        # 🟡 稳产保底：热度等级=中或高 AND 综合评分中等 AND (销量等级=高 OR 价格水平=中或低)
        is_stable = (
            hot_level in ['高', '中'] and
            composite_score >= 0.3 and
            (volume_level == '高' or price_level in ['中', '低'])
        )
        
        decision_info = calculate_decision(veg_data)
        
        # 获取图片信息
        img_url = img_by_name.get(veg_data['name'], '')
        
        if is_recommended:
            candidate_recommended.append({
                'vegetable_name': decision_info['vegetable_name'],
                'category': decision_info['category'],
                'decision_type': '重点推荐',
                'one_sentence': decision_info['decision']['one_sentence'],
                'decision': decision_info['decision'],
                'metrics': decision_info['metrics'],
                'img': img_url,
                'sort_key': veg_data.get('composite_score', 0),  # 使用综合评分排序
                'price_level': price_level,
                'is_stable': is_stable  # 标记是否也满足稳产保底条件
            })
        
        if is_stable:
            candidate_stable.append({
                'vegetable_name': decision_info['vegetable_name'],
                'category': decision_info['category'],
                'decision_type': '稳产保底',
                'one_sentence': decision_info['decision']['one_sentence'],
                'decision': decision_info['decision'],
                'metrics': decision_info['metrics'],
                'img': img_url,
                'sort_key': veg_data.get('composite_score', 0),  # 使用综合评分排序
                'is_recommended': is_recommended  # 标记是否也满足重点推荐条件
            })
    
    # 按综合评分降序排序（热度60%权重）
    candidate_recommended.sort(key=lambda x: -x['sort_key'])
    candidate_stable.sort(key=lambda x: -x['sort_key'])
    
    # 智能分配策略：确保两个类别都有结果
    # 1. 优先分配重点推荐（最多10个，支持轮换）
    recommended_count = 0
    max_recommended = 10
    
    for candidate in candidate_recommended:
        if recommended_count < max_recommended:
            # 直接添加到重点推荐列表，不跳过
            recommended_list.append({
                'vegetable_name': candidate['vegetable_name'],
                'category': candidate['category'],
                'decision_type': candidate['decision_type'],
                'one_sentence': candidate['one_sentence'],
                'decision': candidate['decision'],
                'metrics': candidate['metrics'],
                'img': candidate.get('img', '')
            })
            recommended_count += 1
    
    # 2. 分配稳产保底（最多10个，排除已分配给重点推荐的）
    stable_count = 0
    max_stable = 10
    recommended_names = {item['vegetable_name'] for item in recommended_list}
    
    for candidate in candidate_stable:
        if stable_count < max_stable:
            # 如果已经在重点推荐列表中，跳过（避免重复）
            if candidate['vegetable_name'] in recommended_names:
                continue
            stable_list.append({
                'vegetable_name': candidate['vegetable_name'],
                'category': candidate['category'],
                'decision_type': candidate['decision_type'],
                'one_sentence': candidate['one_sentence'],
                'decision': candidate['decision'],
                'metrics': candidate['metrics'],
                'img': candidate.get('img', '')
            })
            stable_count += 1
    
    # 合并列表：重点推荐在前，稳产保底在后
    overview_list = recommended_list + stable_list
    
    print(f"✓ Decision overview: 重点推荐 {len(recommended_list)} 个, 稳产保底 {len(stable_list)} 个")
    print(f"  - 候选重点推荐: {len(candidate_recommended)} 个")
    print(f"  - 候选稳产保底: {len(candidate_stable)} 个")
    
    # 如果稳产保底列表为空，尝试放宽条件（按销量排序）
    if len(stable_list) == 0:
        print(f"⚠️  警告: 稳产保底列表为空，候选数={len(candidate_stable)}，尝试放宽条件添加")
        # 放宽条件：热度等级=中或高 AND 综合评分≥0.2 AND (销量等级=中或高 OR 价格水平=中或低)
        recommended_names_set = {item['vegetable_name'] for item in recommended_list}
        # 收集满足放宽条件的候选（按综合评分排序）
        fallback_candidates = []
        for veg_data in valid_data:
            volume_level = get_volume_level(veg_data['avg_volume'])
            price_level = get_price_level(veg_data['avg_price'])
            hot_level = get_hot_level(veg_data['avg_hot_score'])
            composite_score = veg_data.get('composite_score', 0)
            # 检查是否已经在重点推荐列表中
            if (veg_data['name'] not in recommended_names_set and 
                hot_level in ['高', '中'] and 
                composite_score >= 0.2 and
                (volume_level in ['高', '中'] or price_level in ['中', '低'])):
                decision_info = calculate_decision(veg_data)
                img_url = img_by_name.get(veg_data['name'], '')
                fallback_candidates.append({
                    'vegetable_name': decision_info['vegetable_name'],
                    'category': decision_info['category'],
                    'decision_type': '稳产保底',
                    'one_sentence': '最近三个月热度中等以上、销量稳定、价格适中，适合作为稳产保障品种',
                    'decision': {
                        'type': '稳产保底',
                        'one_sentence': '最近三个月热度中等以上、销量稳定、价格适中，适合作为稳产保障品种',
                        'reasons': [
                            f'最近三个月热度等级为{hot_level}（热度权重60%），关注度处于中等及以上水平',
                            '在“热度60% + 销量/价格40%”综合评分下表现良好，成交情况整体偏稳',
                            '价格不算激进但更易成交，适合用来兜底、平滑整体收益'
                        ],
                        'advice_items': [
                            '作为稳产保障品种，建议占当前种植面积 20–40%，先以稳定出货为主再视行情微调',
                            '避免在短期热度或价格波动时一次性大幅扩种，优先采用滚动补种策略',
                            '结合最近三个月的热度和销量走势，定期评估是否需要下调或上调种植比例'
                        ]
                    },
                    'metrics': decision_info['metrics'],
                    'img': img_url,
                    'sort_key': veg_data.get('composite_score', 0)  # 使用综合评分排序
                })
        
        # 按综合评分降序排序，取前5个（热度60%权重）
        fallback_candidates.sort(key=lambda x: -x['sort_key'])
        stable_list = [c for c in fallback_candidates[:5]]
        
        # 重新合并列表
        overview_list = recommended_list + stable_list
        print(f"✓ 放宽条件后: 稳产保底 {len(stable_list)} 个")
    
    return {
        'overview_list': overview_list,
        'total_count': len(overview_list),
        'recommended_count': len(recommended_list),
        'stable_count': len(stable_list)
    }


def get_market_environment_summary():
    """
    计算市场环境摘要（4个环境指标）
    基于整体市场数据，不是单个蔬菜
    """
    import numpy as np
    from collections import defaultdict

    try:
        rows = load_chongqing_csv()
        if not rows:
            return None
    except Exception as e:
        print(f"Error loading CSV for market environment: {e}")
        return None

    def to_float(value):
        try:
            if value is None or value == "":
                return 0.0
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    # 月度数据聚合（保持原有 2023–2025 年过滤逻辑）
    month_data = defaultdict(lambda: {
        "volumes": [],
        "price_vols": [],
        "heat_values": []
    })

    for row in rows:
        try:
            year = int(float(row.get("year", 0) or 0))
            month = int(float(row.get("month", 0) or 0))
            if not (2023 <= year <= 2025 and 1 <= month <= 12):
                continue

            # 成交量：优先使用 volume，其次 purchase_volume
            volume = to_float(row.get("volume"))
            if volume <= 0 and "purchase_volume" in row:
                alt_volume = to_float(row.get("purchase_volume"))
                if alt_volume > 0:
                    volume = alt_volume

            # 价格波动：max_price - min_price（或只有 max_price 时退化）
            min_price = to_float(row.get("min_price"))
            max_price = to_float(row.get("max_price"))
            price_vol = 0.0
            if max_price > 0:
                price_vol = max_price - min_price if min_price > 0 else max_price

            # 热度：只使用 popularity，可自动降级
            popularity_raw = row.get("popularity", None)
            popularity = to_float(popularity_raw) if popularity_raw is not None else 0.0

            key = f"{year}-{month:02d}"
            if volume > 0:
                month_data[key]["volumes"].append(volume)
            if price_vol > 0:
                month_data[key]["price_vols"].append(price_vol)
            if popularity > 0:
                month_data[key]["heat_values"].append(popularity)
        except (ValueError, TypeError):
            continue

    # 如果没有任何有效月份，返回一个中性结果，避免前端报错
    sorted_keys = sorted(month_data.keys(), reverse=True)
    if not sorted_keys:
        neutral_score = 60.0
        neutral_env = {
            'overall_demand': {
                'metric': '整体需求',
                'level': '中',
                'bar': 6,
                'score': neutral_score
            },
            'price_stability': {
                'metric': '价格稳定性',
                'level': '较稳',
                'bar': 6,
                'score': neutral_score
            },
            'market_volatility': {
                'metric': '市场波动',
                'level': '中',
                'bar': 5,
                'score': neutral_score
            },
            'heat_change': {
                'metric': '热度变化',
                'level': '数据不足',
                'bar': 5,
                'score': neutral_score
            },
            'market_index': {
                'score': round(neutral_score, 1),
                'level': '平稳'
            }
        }
        return neutral_env

    # 当前周期（最近 3 个月）与历史周期
    current_keys = sorted_keys[:3]
    history_keys = sorted_keys[3:]

    # 近因加权函数
    def weighted_recent_average(values_by_month, weights):
        total, weight_sum = 0.0, 0.0
        for w, vals in zip(weights, values_by_month):
            if vals:
                total += float(np.mean(vals)) * w
                weight_sum += w
        return total / weight_sum if weight_sum > 0 else 0.0

    weights = [0.5, 0.3, 0.2]

    # =============== ① 整体需求（成交量） ===============
    current_vols_lists = [month_data[k]["volumes"] for k in current_keys]
    hist_vols = []
    for k in history_keys:
        hist_vols.extend(month_data[k]["volumes"])

    if hist_vols and any(len(v) > 0 for v in current_vols_lists):
        current_avg_volume = weighted_recent_average(current_vols_lists, weights)
        hist_vols_sorted = sorted(hist_vols)
        if len(hist_vols_sorted) > 0:
            percentile = sum(v <= current_avg_volume for v in hist_vols_sorted) / len(hist_vols_sorted)
        else:
            percentile = 0.5

        if percentile >= 0.7:
            demand_level, demand_score, demand_bar = "高", 80, 8
        elif percentile >= 0.4:
            demand_level, demand_score, demand_bar = "中", 60, 6
        else:
            demand_level, demand_score, demand_bar = "低", 40, 4
    else:
        demand_level, demand_score, demand_bar = "中", 60, 6

    # =============== ② 价格稳定性（价格波动，反向指标） ===============
    current_price_lists = [month_data[k]["price_vols"] for k in current_keys]
    hist_price_vols = []
    for k in history_keys:
        hist_price_vols.extend(month_data[k]["price_vols"])

    if hist_price_vols and any(len(v) > 0 for v in current_price_lists):
        current_price_vol = weighted_recent_average(current_price_lists, weights)
        hist_price_sorted = sorted(hist_price_vols)
        if len(hist_price_sorted) > 0:
            percentile = sum(v <= current_price_vol for v in hist_price_sorted) / len(hist_price_sorted)
        else:
            percentile = 0.5

        # 反向映射：波动越低（percentile 越小），稳定性越高
        if percentile <= 0.3:
            price_level, price_score, price_bar = "稳定", 80, 8
        elif percentile <= 0.7:
            price_level, price_score, price_bar = "较稳", 60, 6
        else:
            price_level, price_score, price_bar = "不稳", 40, 3
    else:
        price_level, price_score, price_bar = "较稳", 60, 6

    # =============== ③ 市场波动（销量 CV） ===============
    def calc_cv(values):
        vals = [v for v in values if v > 0]
        if len(vals) < 2:
            return 0.0
        mean = float(np.mean(vals))
        if mean == 0:
            return 0.0
        return float(np.std(vals) / mean * 100.0)

    current_cvs = [calc_cv(month_data[k]["volumes"]) for k in current_keys if month_data[k]["volumes"]]
    hist_cvs = [calc_cv(month_data[k]["volumes"]) for k in history_keys if month_data[k]["volumes"]]

    if hist_cvs and current_cvs:
        current_cv = float(np.mean(current_cvs))
        percentile = sum(v <= current_cv for v in hist_cvs) / len(hist_cvs)

        if percentile <= 0.3:
            vol_level, vol_score, vol_bar = "低", 80, 3
        elif percentile <= 0.7:
            vol_level, vol_score, vol_bar = "中", 60, 5
        else:
            vol_level, vol_score, vol_bar = "高", 40, 7
    else:
        vol_level, vol_score, vol_bar = "中", 60, 5

    # =============== ④ 热度变化（popularity，可降级） ===============
    current_heats = []
    for k in current_keys:
        current_heats.extend(month_data[k]["heat_values"])

    prev_heats = []
    # 这里与描述保持一致：取后续最多 3 个月作为“前一周期”
    for k in sorted_keys[3:6]:
        prev_heats.extend(month_data[k]["heat_values"])

    if current_heats and prev_heats:
        cur_avg = float(np.mean(current_heats))
        prev_avg = float(np.mean(prev_heats)) if np.mean(prev_heats) is not None else 0.0
        if prev_avg != 0:
            change_rate = (cur_avg - prev_avg) / prev_avg * 100.0
        else:
            change_rate = 0.0

        if change_rate > 10:
            heat_level, heat_score, heat_bar = "升温", 80, 7
        elif change_rate > -5:
            heat_level, heat_score, heat_bar = "正常", 60, 5
        else:
            heat_level, heat_score, heat_bar = "降温", 40, 3
        heat_available = True
    else:
        # popularity 数据不足时自动降级，不报错
        heat_level, heat_score, heat_bar = "数据不足", 60, 5
        heat_available = False

    # =============== ⑤ 综合市场景气指数（0–100） ===============
    if heat_available:
        market_index = (
            0.35 * demand_score +
            0.25 * price_score +
            0.20 * (100.0 - vol_score) +
            0.20 * heat_score
        )
    else:
        market_index = (
            0.45 * demand_score +
            0.30 * price_score +
            0.25 * (100.0 - vol_score)
        )

    if market_index >= 75:
        market_level = "景气"
    elif market_index >= 50:
        market_level = "平稳"
    else:
        market_level = "偏弱"

    return {
        'overall_demand': {
            'metric': '整体需求',
            'level': demand_level,
            'bar': demand_bar,
            'score': demand_score
        },
        'price_stability': {
            'metric': '价格稳定性',
            'level': price_level,
            'bar': price_bar,
            'score': price_score
        },
        'market_volatility': {
            'metric': '市场波动',
            'level': vol_level,
            'bar': vol_bar,
            'score': vol_score
        },
        'heat_change': {
            'metric': '热度变化',
            'level': heat_level,
            'bar': heat_bar,
            'score': heat_score
        },
        'market_index': {
            'score': round(float(market_index), 1),
            'level': market_level
        }
    }
