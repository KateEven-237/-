from datetime import datetime

from django.shortcuts import render,redirect
from django.core import signing
from myApp.models import *
from django.http import HttpResponseRedirect, JsonResponse
from django.urls import reverse
from django.contrib import messages
from utils.query import *
from utils.getChartData import *
try:
    from ai.deepApi import *
except ImportError:
    pass
from collections import defaultdict
import json
import os as _os
import re as _re
import socket as _socket

from django.conf import settings

# 品种 -> 商品图片（本地自托管，static/product_img；缺失时回退外链）
_IMG_MAP = {}
try:
    with open(_os.path.join(_os.path.dirname(_os.path.dirname(__file__)),
                            "utils", "product_images_local.json"), encoding="utf-8") as _f:
        _IMG_MAP = json.load(_f)
except Exception:
    _IMG_MAP = {}
try:
    with open(_os.path.join(_os.path.dirname(_os.path.dirname(__file__)),
                            "utils", "product_images.json"), encoding="utf-8") as _f:
        for _k, _v in json.load(_f).items():
            _IMG_MAP.setdefault(_k, _v)
except Exception:
    pass


def _qs_prefix(request):
    """当前查询串（去掉 page），用于分页链接。"""
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


# 旧版 LSTM / 随机森林已移除，保留占位以兼容未迁移的旧视图
import os
import time
LSTM_AVAILABLE = False


def predict_future(veg_name, months):
    return None, "旧预测模块已移除，请使用销量预测页面"


def predict_price_future(veg_name, months):
    return None, "旧预测模块已移除，请使用行情分析页面"


def get_available_categories():
    return ["全部"]


def get_available_vegetables(category="全部"):
    return []


def get_all_vegetables():
    return []


def get_historical_data(veg_name, target_year=None, target_month=None):
    return None, "历史数据功能暂未实现"

import json
import csv
import pandas as pd
from wordcloud import WordCloud
from PIL import Image
import numpy as np

# ===== 数据可视化大屏：通用数据加载与容错 =====
# load_chongqing_csv 由 utils.getChartData 提供（已统一读取 2021-2026 数据集）


def _to_int(val):
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return None


def _to_float(val):
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ===== 词云相关：基于 2025 年 popularity 生成 12 个月树形词云图 =====

def _load_2025_month_data(target_month: int):
    """
    从 localData/csv/VegetableDate（2021-2026）.csv 中读取 2025 年某个月的数据。
    只返回包含 name 与 popularity 的记录。
    """
    csv_path = os.path.join(BASE_DIR, 'localData', 'csv', 'VegetableDate（2021-2026）.csv')
    if not os.path.exists(csv_path):
        return []

    encodings = ['utf-8', 'utf-8-sig', 'gbk', 'gb2312', 'gb18030']
    df = None
    for enc in encodings:
        try:
            df = pd.read_csv(csv_path, encoding=enc)
            break
        except UnicodeDecodeError:
            continue
        except Exception as e:
            print(f"读取 CSV 失败({enc}): {e}")
            continue

    if df is None:
        return []

    # 必要字段检查
    required_cols = {'year', 'month', 'name', 'popularity'}
    if not required_cols.issubset(df.columns):
        return []

    try:
        df_2025 = df[(df['year'] == 2025) & (df['month'] == target_month)]
    except Exception:
        # year / month 可能是字符串，做一次安全转换
        try:
            df['year'] = pd.to_numeric(df['year'], errors='coerce')
            df['month'] = pd.to_numeric(df['month'], errors='coerce')
            df_2025 = df[(df['year'] == 2025) & (df['month'] == target_month)]
        except Exception:
            return []

    records = []
    for _, row in df_2025.iterrows():
        name = str(row.get('name', '')).strip()
        if not name:
            continue
        try:
            pop = int(float(row.get('popularity')))
        except (TypeError, ValueError):
            continue
        records.append({'name': name, 'popularity': pop})
    return records


def _generate_month_wordcloud(target_year: int, target_month: int) -> str:
    """
    直接调用本地已生成的词云图片文件。
    图片已保存在 static/cloudImg2025/cloudWord_2025_{month}.png
    返回可直接用于 <img src> 的静态路径，如 /static/cloudImg2025/cloudWord_2025_3.png
    """
    # 只处理 2025 年 1~12 月
    if target_year != 2025:
        return "/static/assets/images/tree.jpg"
    
    try:
        month_int = int(target_month)
        if not (1 <= month_int <= 12):
            return "/static/assets/images/tree.jpg"
    except (TypeError, ValueError):
        return "/static/assets/images/tree.jpg"

    # 直接检查本地文件是否存在
    cloud_dir = os.path.join(BASE_DIR, "static", "cloudImg2025")
    filename = f"cloudWord_{target_year}_{month_int}.png"
    out_path = os.path.join(cloud_dir, filename)
    static_path = f"/static/cloudImg2025/{filename}"

    # 如果文件存在，直接返回路径
    if os.path.exists(out_path):
        return static_path
    
    # 如果文件不存在，返回占位图
    print(f"警告: 词云图文件不存在: {out_path}")
    return "/static/assets/images/tree.jpg"


def _get_precomputed_cloud_image(target_year, target_month):
    """
    对外统一入口：
    - 2025 年 1~12 月：按需生成 / 读取 static/cloudImg2025/cloudWord_2025_{month}.png
    - 其他情况：回退到树形示意图
    """
    try:
        month_int = int(target_month)
    except Exception:
        month_int = 1
    return _generate_month_wordcloud(int(target_year), month_int)


def _get_user(request):
    username = request.session.get('username')
    if not username:
        return None
    try:
        return User.objects.get(username=username)
    except User.DoesNotExist:
        return None


def home(request):
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    
    try:
        chart1_data, chart2_data, chart3_data, chart4_data = getHomeChartDataNew()
        
        if chart1_data is None:
            chart1_data = {'names': [], 'popularities': [], 'categories': [], 'top3_indices': [], 'popularity_5_list': []}
        if chart2_data is None:
            chart2_data = {'names': [], 'avg_volumes': [], 'avg_prices': [], 'total_orders': [], 'categories': [], 'decision_types': [], 'show_labels': [], 'volume_median': 0, 'price_median': 0}
        if chart3_data is None:
            chart3_data = {'years': [], 'series_list': []}
        
        decision_overview = get_decision_advice_data()
        market_environment = get_market_environment_summary()
        
        chart1_data_json = json.dumps(chart1_data, ensure_ascii=False)
        chart2_data_json = json.dumps(chart2_data, ensure_ascii=False)
        chart3_data_json = json.dumps(chart3_data, ensure_ascii=False)
        
        return render(request,'index.html',{
            'userInfo':userInfo,
            'chart1_data': chart1_data_json,
            'chart2_data': chart2_data_json,
            'chart3_data': chart3_data_json,
            'decision_overview': decision_overview,
            'market_environment': market_environment,
            'decision_advice': None
        })
    except Exception as e:
        import traceback
        traceback.print_exc()  # 首页异常不再静默，便于排查（数据仍降级为空）
        empty_data = json.dumps({}, ensure_ascii=False)
        return render(request,'index.html',{
            'userInfo':userInfo,
            'chart1_data': empty_data,
            'chart2_data': empty_data,
            'chart3_data': empty_data,
            'decision_overview': None,
            'market_environment': None,
            'decision_advice': None,
            'error_message': str(e)
        })


def table(request):
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')

    # ===== 优先使用实时采集数据 =====
    scope = request.GET.get('scope', 'cq')
    selected_date = request.GET.get('date', '')
    selected_category = request.GET.get('category', '')
    selected_price = request.GET.get('price', '')
    selected_q = (request.GET.get('q') or '').strip()
    try:
        from utils import liveData
        # 指定日期时按日期查（历史数据也能翻到），否则取最近 3000 条（可翻页浏览全部）
        live_rows = liveData.load_quotes(3000, scope, selected_date or None)
    except Exception:
        live_rows = []

    if len(live_rows) >= (5 if scope == 'cq' else 20):

        def price_match(price):
            if price is None:
                return False
            if selected_price == '0-5':
                return price < 5
            if selected_price == '5-10':
                return 5 <= price < 10
            if selected_price == '10-20':
                return 10 <= price < 20
            if selected_price == '20-50':
                return 20 <= price < 50
            if selected_price == '50+':
                return price >= 50
            return True

        rows = [
            r for r in live_rows
            if (not selected_date or r['date'] == selected_date)
            and price_match(r['price'])
        ]
        dates = liveData.dates(scope, 2000) or sorted({r['date'] for r in live_rows}, reverse=True)
        categories = sorted({r['category'] for r in live_rows})

        # 服务端筛选：品类 / 品种（避免只过滤当前页）
        selected_category = request.GET.get('category', '') or ''
        selected_product = request.GET.get('product', '') or ''
        if selected_category:
            rows = [r for r in rows if r['category'] == selected_category]
        if selected_product:
            rows = [r for r in rows if r['name'] == selected_product]
        if selected_q:
            ql = selected_q.lower()
            rows = [r for r in rows
                    if ql in (r.get('name') or '').lower()
                    or ql in (r.get('shop') or '').lower()
                    or ql in (r.get('region') or '').lower()
                    or ql in (r.get('category') or '').lower()]
        products = sorted({r['name'] for r in rows}) if rows else sorted(
            {r['name'] for r in live_rows})

        # 服务端分页（避免一次渲染几千行导致页面过大）
        page_size = 50
        try:
            page = max(1, int(request.GET.get('page') or 1))
        except (TypeError, ValueError):
            page = 1
        total = len(rows)
        pages = max(1, (total + page_size - 1) // page_size)
        page = min(page, pages)
        rows_page = rows[(page - 1) * page_size: page * page_size]

        summary = liveData.summary(scope)

        # 给每行补上商品图片（展示用）
        for r in rows_page:
            r['img'] = (_IMG_MAP.get(r.get('title') or '')
                        or _IMG_MAP.get(r.get('name') or '') or '')

        return render(request, 'table_round.html', {
            'userInfo': userInfo.username,
            'rows': rows_page,
            'scope': scope,
            'dates': dates,
            'dates_json': json.dumps(dates, ensure_ascii=False),
            'latest_date': (dates[0] if dates else ''),
            'categories': categories,
            'products': products,
            'selected_date': selected_date,
            'selected_category': selected_category,
            'selected_product': selected_product,
            'selected_price': selected_price,
            'selected_q': selected_q,
            'page': page,
            'pages': pages,
            'total': total,
            'page_size': page_size,
            'qs_prefix': _qs_prefix(request),
            'last_collected': summary.get('last_collected') or '-',
            'total_count': summary.get('total') or 0,
            'avg_price': ('%.2f' % summary['avg_price_jin']) if summary.get('avg_price_jin') else '-',
            'cycles': summary.get('cycles') or 0,
        })

    csv_file_path = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                                 'localData/csv/VegetableDate（2021-2026）.csv')
    tableData = []
    available_years = []
    available_categories = []
    selected_year = request.GET.get('year', '2025')
    selected_month = request.GET.get('month', '1')
    selected_category = request.GET.get('category', '')

    try:
        encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb2312', 'gb18030']
        csv_data = None

        for encoding in encodings:
            try:
                with open(csv_file_path, 'r', encoding=encoding) as f:
                    reader = csv.DictReader(f)
                    csv_data = list(reader)
                    csv_data = [row for row in csv_data if any(row.get(key, '').strip() for key in row)]
                    if csv_data:
                        break
            except (UnicodeDecodeError, FileNotFoundError):
                continue

        if csv_data is None or len(csv_data) == 0:
            tableData = list(getvegetabletable())[:100]
            available_categories = []
        else:
            year_set = set()
            for row in csv_data:
                year_value = row.get('year', '').strip()
                if year_value:
                    try:
                        year_set.add(int(year_value))
                    except (ValueError, TypeError):
                        pass
            available_years = sorted(year_set) if year_set else [2023, 2024, 2025]

            category_set = set()
            for row in csv_data:
                category_value = row.get('category', '').strip()
                if category_value:
                    category_set.add(category_value)
            sorted_categories = sorted(category_set)
            other_categories = [cat for cat in sorted_categories if '其他' in cat]
            normal_categories = [cat for cat in sorted_categories if '其他' not in cat]
            available_categories = normal_categories + sorted(other_categories)

            selected_year_int = int(selected_year)
            selected_month_int = int(selected_month)
            filtered_data = []
            for row in csv_data:
                year_value = row.get('year', '').strip()
                month_value = row.get('month', '').strip()
                category_value = row.get('category', '').strip()

                if year_value and month_value:
                    try:
                        row_year = int(year_value)
                        row_month = int(month_value)
                        if row_year == selected_year_int and row_month == selected_month_int:
                            if not selected_category or category_value == selected_category:
                                row_dict = {
                                    'img': row.get('img', ''),
                                    'category': row.get('category', ''),
                                    'name': row.get('name', ''),
                                    'year': row.get('year', ''),
                                    'month': row.get('month', ''),
                                    'min_price': row.get('minPrice', ''),
                                    'max_price': row.get('maxPrice', ''),
                                    'volume': row.get('volume', ''),
                                    'orders': row.get('orders', ''),
                                    'hot_score': row.get('hot_score', ''),
                                    'popularity': row.get('popularity', '')
                                }
                                filtered_data.append(row_dict)
                    except (ValueError, TypeError):
                        continue

            tableData = filtered_data

    except Exception as e:
        print(f"读取 CSV 文件时出错: {e}")
        tableData = list(getvegetabletable())[:100]

    available_months = list(range(1, 13))

    if not available_categories:
        available_categories = []

    return render(request,'table.html',{
        'userInfo':userInfo,
        'tableData':tableData,
        'selected_year': int(selected_year),
        'selected_month': int(selected_month),
        'selected_category': selected_category,
        'available_years': available_years,
        'available_months': available_months,
        'available_categories': available_categories
    })


def proChart(request):
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    pieData, x1Data1, y1Data2, x2Data1, y2Data1, y2Data2 = getChartOneData()
    return render(request,'proChart.html',{
        'userInfo':userInfo,
        'pieData': pieData,
        'x1Data1': x1Data1,
        'y1Data2': y1Data2,
        'x2Data1': x2Data1,
        'y2Data1': y2Data1,
        'y2Data2': y2Data2,
    })


def comChart(request):
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    x1Data1,y1Data2,x2Data1,y2Data2 = getChartTwoData()

    return render(request,'comChart.html',{
        'userInfo':userInfo,
        'x1Data1': x1Data1,
        'y1Data2': y1Data2,
        'x2Data1': x2Data1,
        'y2Data2': y2Data2,
    })


def actChart(request):
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    x1Data1,y1Data2,x2Data1,y2Data2 = getChartForData()
    return render(request,'actChart.html',{
        'userInfo':userInfo,
        'x1Data1': x1Data1,
        'y1Data2': y1Data2,
        'x2Data1': x2Data1,
        'y2Data2': y2Data2,
    })


def load_local_monthly_rows():
    """读取 localData/csv/VegetableDate（2021-2026）.csv（2021–2026 全量月度数据），字段映射为老结构。"""
    path = os.path.join(BASE_DIR, 'localData', 'csv', 'VegetableDate（2021-2026）.csv')
    rows = []
    for enc in ['utf-8-sig', 'utf-8', 'gbk']:
        try:
            with open(path, 'r', encoding=enc) as f:
                for row in csv.DictReader(f):
                    rows.append({
                        'name': row.get('name'), 'category': row.get('category'),
                        'year': row.get('year'), 'month': row.get('month'),
                        'popularity': row.get('popularity'),
                        'volume': row.get('volume'), 'orders': row.get('orders'),
                        'min_price': row.get('minPrice'), 'max_price': row.get('maxPrice'),
                    })
            break
        except (UnicodeDecodeError, FileNotFoundError):
            continue
    return rows


def _dashboard_price_trend():
    """大屏底部价格走势：复用首页口径（近 12 个月实际均价 + 未来 12 个月预测均值）。"""
    try:
        from myApp import agri_pages
        df = agri_pages._dataset()
        monthly = df.groupby("ym").agg(price=("avgPrice", "mean")).reset_index()
        recent = monthly.tail(12)
        fc = agri_pages._forecasts()
        series_items = list((fc.get("series") or {}).values())
        if not series_items:
            raise ValueError("no forecast")
        price_fc = [0.0] * 12
        for item in series_items:
            for i, row in enumerate(item.get("priceForecast", [])):
                price_fc[i] += row["value"]
        price_fc = [round(v / max(len(series_items), 1), 2) for v in price_fc]
        fc_labels = [r["ym"] for r in series_items[0]["priceForecast"]]
        actual = [round(float(v), 2) for v in recent["price"]]
        return json.dumps({
            "labels": [d.strftime("%Y-%m") for d in recent["ym"]] + fc_labels,
            "actual": actual + [None] * 12,
            "forecast": [None] * (len(actual) - 1) + [actual[-1] if actual else None] + price_fc,
        }, ensure_ascii=False)
    except Exception:
        return json.dumps({"labels": [], "actual": [], "forecast": []}, ensure_ascii=False)


def dashboard(request):
    """数据可视化大屏"""
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    csv_rows = load_local_monthly_rows()

    # 摄像头播放地址：本机有 go2rtc 就直连；没有（他人运行的副本）自动回退公网视频地址
    host = request.get_host().split(":")[0].lower()
    is_local = host in ("127.0.0.1", "localhost")
    is_lan = bool(_re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)", host))
    local_alive = False
    if is_local or is_lan:
        try:
            _probe = _socket.create_connection(("127.0.0.1", 1984), timeout=0.2)
            _probe.close()
            local_alive = True
        except OSError:
            pass
    if local_alive:
        cam_base = ("http://127.0.0.1:1984" if is_local else "http://" + host + ":1984")
        ptz_url = "/myApp/api/camera/ptz/"
    else:
        cam_base = getattr(settings, "CAMERA_PUBLIC_BASE", "https://cam.our-zyzn.asia")
        ptz_url = cam_base + "/ptz"
    camera = {
        "model": "TL-IPC44AW 全彩",
        "ip": "169.254.122.130",
        "ptz": True,
        "ptzUrl": ptz_url,
        "muteUrl": cam_base + "/stream.html?src=camera_mute&mode=mse",
    }
    price_trend = _dashboard_price_trend()

    # 处理空数据：直接返回安全占位，避免前端 JSON.parse 报错
    if not csv_rows:
        empty_ctx = {
            'userInfo': userInfo,
            'camera': camera,
            'price_trend': price_trend,
            'summary_card': json.dumps({}, ensure_ascii=False),
            'volume_chart': json.dumps({}, ensure_ascii=False),
            'value_matrix': json.dumps({}, ensure_ascii=False),
            'soil_map_data': json.dumps({'points': []}, ensure_ascii=False),
            'heat_pages': [],
            'heat_level_pie': json.dumps([], ensure_ascii=False),
            'heat_level_detail': json.dumps({}, ensure_ascii=False),
            'category_heat': json.dumps([], ensure_ascii=False),
            'price_change_pages': [],
            'month_options': list(range(1, 13)),
            'selected_month': datetime.now().month,
        }
        return render(request, 'dashboard.html', empty_ctx)

    # 预处理并找到最新年月
    parsed_rows = []
    latest_year, latest_month = 0, 0
    month_set = set()
    for row in csv_rows:
        year = _to_int(row.get('year'))
        month = _to_int(row.get('month'))
        if month:
            month_set.add(month)
        if year and month:
            if (year > latest_year) or (year == latest_year and month > latest_month):
                latest_year, latest_month = year, month
        parsed_rows.append({
            'name': (row.get('name') or '').strip(),
            'category': (row.get('category') or '').strip(),
            'year': year,
            'month': month,
            'hot_score': _to_float(row.get('hot_score')),
            'popularity': _to_float(row.get('popularity')),
            'volume': _to_float(row.get('volume')),
            'orders': _to_float(row.get('orders')),
            'min_price': _to_float(row.get('min_price')),
            'max_price': _to_float(row.get('max_price')),
        })

    # 大屏固定展示最新年月的数据（不提供月份切换）
    month_options = sorted(list(month_set)) if month_set else list(range(1, 12 + 1))
    selected_month = latest_month or datetime.now().month
    if selected_month not in month_options:
        selected_month = month_options[-1] if month_options else datetime.now().month

    # 找到所选月份的最新年份
    month_years = [r['year'] for r in parsed_rows if r.get('month') == selected_month and r.get('year')]
    ref_year = max(month_years) if month_years else latest_year or datetime.now().year

    selected_rows = [r for r in parsed_rows if r.get('month') == selected_month and (ref_year is None or r.get('year') == ref_year)]

    # Top10 热度（按热度排序，但显示平均价格）
    top10_sorted = sorted(
        selected_rows,
        key=lambda r: (r['hot_score'] if r['hot_score'] is not None else (r['popularity'] or 0)),
        reverse=True
    )[:10]
    top10_names = [(r['name'] or '未知') for r in top10_sorted]
    top10_values = []
    top10_hot_scores = []
    for r in top10_sorted:
        price = None
        if r['min_price'] is not None and r['max_price'] is not None:
            price = (r['min_price'] + r['max_price']) / 2
        elif r['min_price'] is not None:
            price = r['min_price']
        elif r['max_price'] is not None:
            price = r['max_price']
        top10_values.append(round(price, 2) if price is not None else 0)
        hot_score = r['hot_score'] if r['hot_score'] is not None else (r['popularity'] or 0)
        top10_hot_scores.append(round(hot_score, 2))

    # 热度等级分类（最新年份全年数据，用于热度分析饼图）
    # 仅使用最新年份的所有记录，避免受月份筛选影响
    latest_year_rows = [r for r in parsed_rows if r.get('year') == latest_year]
    thresholds = [1, 2, 3, 4]
    level_names = ["等级1", "等级2", "等级3", "等级4", "等级5"]
    level_buckets = {name: [] for name in level_names}
    for r in latest_year_rows:
        score = r.get('popularity') if r.get('popularity') is not None else r.get('hot_score')
        name = r.get('name') or '未知'
        if score is None:
            continue
        try:
            score_val = float(score)
        except (TypeError, ValueError):
            continue
        if score_val <= thresholds[0]:
            level_buckets[level_names[0]].append({'name': name, 'score': round(score_val, 2)})
        elif score_val <= thresholds[1]:
            level_buckets[level_names[1]].append({'name': name, 'score': round(score_val, 2)})
        elif score_val <= thresholds[2]:
            level_buckets[level_names[2]].append({'name': name, 'score': round(score_val, 2)})
        elif score_val <= thresholds[3]:
            level_buckets[level_names[3]].append({'name': name, 'score': round(score_val, 2)})
        else:
            level_buckets[level_names[4]].append({'name': name, 'score': round(score_val, 2)})
    # 仅保留有数据的 3/4/5 档位，并使用更直观的名称
    # 同时按蔬菜名称去重（一个蔬菜可能在多个月份出现，只保留该蔬菜在该等级下的最高热度）
    display_buckets = {}
    for lv_name, items in level_buckets.items():
        if not items:
            continue
        # 先按名称聚合，取同名蔬菜的最高热度分数，避免前端弹窗出现大量重复条目
        dedup_map = {}
        for it in items:
            name = it.get('name') or '未知'
            score = it.get('score') or 0
            if name not in dedup_map or score > dedup_map[name]:
                dedup_map[name] = score

        level_items = [{'name': n, 'score': round(s, 2)} for n, s in dedup_map.items()]
        if not level_items:
            continue

        if lv_name == "等级3":
            display_buckets["热度3级"] = level_items
        elif lv_name == "等级4":
            display_buckets["热度4级"] = level_items
        elif lv_name == "等级5":
            display_buckets["热度5级"] = level_items

    heat_level_pie = [{'name': k, 'value': len(v)} for k, v in display_buckets.items()]
    heat_level_detail = display_buckets

    # 成交量数据（最新月份，按蔬菜名称聚合 volume 与 orders）
    volume_agg = defaultdict(lambda: {'volume': 0.0, 'orders': 0.0, 'category': '其他'})
    for r in selected_rows:
        name = r.get('name') or '未知'
        vol = r.get('volume')
        ords = r.get('orders')
        if r.get('category'):
            volume_agg[name]['category'] = r['category']
        if vol is not None:
            try:
                volume_agg[name]['volume'] += float(vol)
            except (TypeError, ValueError):
                pass
        if ords is not None:
            try:
                volume_agg[name]['orders'] += float(ords)
            except (TypeError, ValueError):
                pass

    volume_items = []
    for name, vals in volume_agg.items():
        total_vol = vals['volume']
        total_orders = vals['orders']
        # 过滤掉完全为 0 的品种，避免图表噪音
        if total_vol <= 0 and total_orders <= 0:
            continue
        volume_items.append({
            'name': name,
            'category': vals['category'],
            'volume': round(total_vol, 2),
            'orders': round(total_orders, 2),
        })

    # 按本月成交量降序；跑马灯只取前 20 个
    volume_items_sorted = sorted(volume_items, key=lambda x: x['volume'], reverse=True)
    top_for_ticker = volume_items_sorted[:20]
    volume_ticker = [f"{item['name']} · 月成交量 {item['volume']}" for item in top_for_ticker]

    # 成交量图表按品类组织：品类内按成交量降序，前端逐条滑动窗口轮播
    cat_groups = {}
    for item in volume_items_sorted:
        cat_groups.setdefault(item['category'], []).append(item)
    volume_pages = []
    for cat, items in cat_groups.items():
        volume_pages.append({
            'category': cat,
            'names': [it['name'] for it in items],
            'volumes': [it['volume'] for it in items],
            'orders': [it['orders'] for it in items],
            'total': round(sum(it['volume'] for it in items), 2),
        })
    volume_pages.sort(key=lambda p: p['total'], reverse=True)

    volume_chart = {
        'names': [item['name'] for item in volume_items_sorted],
        'volumes': [item['volume'] for item in volume_items_sorted],
        'orders': [item['orders'] for item in volume_items_sorted],
        'pages': volume_pages,
    }

    # ===== 蔬菜热度星级：按月热度从高到低，同星级按成交量降序，前端分页轮播 =====
    heat_sorted = sorted(
        selected_rows,
        key=lambda r: ((r['popularity'] if r['popularity'] is not None else 0), (r['volume'] or 0)),
        reverse=True
    )
    heat_items = []
    for idx, r in enumerate(heat_sorted, start=1):
        veg_name = r.get('name') or '未知'
        local_path = os.path.join(BASE_DIR, 'static', 'vegImg', veg_name + '.jpg')
        pop = r['popularity'] if r['popularity'] is not None else 0
        heat_items.append({
            'rank': idx,
            'name': veg_name,
            'category': r.get('category') or '其他',
            'popularity': pop,
            'img': ('/static/vegImg/%s.jpg' % veg_name) if os.path.exists(local_path) else '',
            'bar': round(float(pop) / 5 * 100, 1) if pop else 0,
        })
    heat_pages = [heat_items[i:i + 4] for i in range(0, len(heat_items), 4)]

    # 概要卡片
    avg_price = None
    if selected_rows:
        prices = []
        for r in selected_rows:
            if r['min_price'] is not None and r['max_price'] is not None:
                prices.append((r['min_price'] + r['max_price']) / 2)
            elif r['min_price'] is not None:
                prices.append(r['min_price'])
            elif r['max_price'] is not None:
                prices.append(r['max_price'])
        if prices:
            avg_price = round(sum(prices) / len(prices), 2)
    # 概要卡片：本月热度最高取当月热度榜第一名（真实数据）
    max_prices = [r['max_price'] for r in selected_rows if r['max_price'] is not None]
    summary_card = {
        'top_hot': (heat_sorted[0].get('name') if heat_sorted else '--'),
        'avg_price': f"{avg_price:.2f}" if avg_price is not None else '--',
        'max_price': f"{max(max_prices):.2f}" if max_prices else '--'
    }

    # 价值矩阵
    veg_group = defaultdict(lambda: {'prices': [], 'volumes': [], 'category': '其他'})
    for r in selected_rows:
        veg_name = r.get('name') or '未知'
        price = None
        if r['min_price'] is not None and r['max_price'] is not None:
            price = (r['min_price'] + r['max_price']) / 2
        elif r['min_price'] is not None:
            price = r['min_price']
        elif r['max_price'] is not None:
            price = r['max_price']
        if price is not None:
            veg_group[veg_name]['prices'].append(price)
        if r.get('volume') is not None:
            veg_group[veg_name]['volumes'].append(r['volume'])
        if r.get('category'):
            veg_group[veg_name]['category'] = r['category']

    value_points, price_refs, volume_refs = [], [], []
    for name, data in veg_group.items():
        if not data['prices'] and not data['volumes']:
            continue
        avg_price_val = sum(data['prices']) / len(data['prices']) if data['prices'] else 0
        volume_sum_val = sum(data['volumes']) if data['volumes'] else 0
        price_range = (max(data['prices']) - min(data['prices'])) if len(data['prices']) >= 2 else 0
        stability = max(0, 1 - price_range / (avg_price_val + 1e-6))
        value_points.append({
            'name': name,
            'category': data['category'],
            'avg_price': round(avg_price_val, 2),
            'volume_sum': round(volume_sum_val, 2),
            'stability': round(stability, 3)
        })
        price_refs.append(avg_price_val)
        volume_refs.append(volume_sum_val)

    value_matrix = {
        'categories': sorted({p['category'] for p in value_points}) if value_points else [],
        'points': value_points,
        'mid_price': round(sum(price_refs) / len(price_refs), 2) if price_refs else 0,
        'mid_volume': round(sum(volume_refs) / len(volume_refs), 2) if volume_refs else 0
    }

    # 品类热度对比（当月各品类平均热度，升序便于条形图顶部展示最高）
    cat_heat = defaultdict(list)
    for r in selected_rows:
        score = r.get('popularity') if r.get('popularity') is not None else r.get('hot_score')
        if score is not None and r.get('category'):
            cat_heat[r['category']].append(float(score))
    category_heat = sorted(
        [{'category': c, 'avg_pop': round(sum(v) / len(v), 2), 'count': len(v)}
         for c, v in cat_heat.items()],
        key=lambda x: x['avg_pop'])

    # 本月价格涨跌榜（环比上一月均价，全部品种按涨跌幅降序，前端分页轮播）
    prev_year, prev_month = (ref_year, selected_month - 1) if selected_month > 1 else (ref_year - 1, 12)
    cur_prices, prev_prices = {}, {}
    for r in parsed_rows:
        price = None
        if r['min_price'] is not None and r['max_price'] is not None:
            price = (r['min_price'] + r['max_price']) / 2
        elif r['min_price'] is not None:
            price = r['min_price']
        elif r['max_price'] is not None:
            price = r['max_price']
        if price is None:
            continue
        if r.get('year') == ref_year and r.get('month') == selected_month:
            cur_prices[r['name']] = price
        elif r.get('year') == prev_year and r.get('month') == prev_month:
            prev_prices[r['name']] = price
    changes = []
    for name, cur in cur_prices.items():
        prev = prev_prices.get(name)
        if prev:
            changes.append({'name': name, 'pct': round((cur - prev) / prev * 100, 1)})
    changes.sort(key=lambda x: -x['pct'])
    max_abs = max([abs(c['pct']) for c in changes] or [1]) or 1
    for c in changes:
        local_path = os.path.join(BASE_DIR, 'static', 'vegImg', c['name'] + '.jpg')
        c['img'] = ('/static/vegImg/%s.jpg' % c['name']) if os.path.exists(local_path) else ''
        c['bar'] = round(abs(c['pct']) / max_abs * 100, 1)
    price_change_pages = [changes[i:i + 4] for i in range(0, len(changes), 4)]

    # 气象/土壤占位数据
    soil_map_data = {'points': []}

    context = {
        'userInfo': userInfo,
        'top10_data': json.dumps({'names': top10_names, 'values': top10_values, 'hot_scores': top10_hot_scores}, ensure_ascii=False),
        'heat_trend': json.dumps({'months': [f"{selected_month}月"], 'values': [sum(top10_values)/len(top10_values)] if top10_values else []}, ensure_ascii=False),
        'current_month_label': f"{selected_month}月",
        'heat_detail': json.dumps({f"{selected_month}月": [{'name': item['name'], 'score': item['popularity']} for item in top10_sorted]}, ensure_ascii=False),
        'heat_level_pie': json.dumps(heat_level_pie, ensure_ascii=False),
        'heat_level_detail': json.dumps(heat_level_detail, ensure_ascii=False),
        'volume_ticker': json.dumps(volume_ticker, ensure_ascii=False),
        'volume_chart': json.dumps(volume_chart, ensure_ascii=False),
        'demand_data': json.dumps({}, ensure_ascii=False),
        'summary_card': json.dumps(summary_card, ensure_ascii=False),
        'heat_pages': heat_pages,
        'value_matrix': json.dumps(value_matrix if value_points else {}, ensure_ascii=False),
        'category_heat': json.dumps(category_heat, ensure_ascii=False),
        'price_change_pages': price_change_pages,
        'soil_map_data': json.dumps(soil_map_data, ensure_ascii=False),
        'month_options': month_options,
        'selected_month': selected_month,
        'camera': camera,
        'price_trend': price_trend,
    }
    return render(request, 'dashboard.html', context)


def predict(request):
    """预测页面视图"""
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')

    categories = []
    vegetables = []
    vegetables_by_category = {}
    veg_img_map = {}
    
    if LSTM_AVAILABLE:
        try:
            categories = get_available_categories()
            vegetables = get_all_vegetables()
            
            for category in categories:
                vegetables_by_category[category] = get_available_vegetables(category)

            # 从 CSV 中读取各蔬菜的图片链接（img 列），用于前端下拉展示
            try:
                csv_rows = load_chongqing_csv()
                for row in csv_rows:
                    name = (row.get('name') or '').strip()
                    img_url = (row.get('img') or '').strip()
                    if not name or not img_url:
                        continue
                    # 只记录第一次出现的图片链接，避免被后面重复覆盖
                    if name not in veg_img_map:
                        veg_img_map[name] = img_url
            except Exception as e:
                print(f"加载蔬菜图片链接失败: {e}")

        except Exception as e:
            print(f"获取蔬菜列表失败: {str(e)}")

    return render(request, 'predict.html', {
        'userInfo': userInfo,
        'categories': categories,
        'vegetables': vegetables,
        'vegetables_by_category': vegetables_by_category,
        # 前端下拉图片映射（键：蔬菜名称，值：img 列中的完整图片链接）
        'veg_img_map_json': json.dumps(veg_img_map, ensure_ascii=False),
    })


def editPassword(request):
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    
    if request.method == 'POST':
        old_password = request.POST.get('oldPwd')
        new_password = request.POST.get('newPwd')
        confirm_password = request.POST.get('ckdPwd')
        
        if userInfo.password != old_password:
            messages.error(request, '旧密码错误')
            return render(request, 'editPassword.html', {'userInfo': userInfo})
        
        if new_password != confirm_password:
            messages.error(request, '两次输入的新密码不一致')
            return render(request, 'editPassword.html', {'userInfo': userInfo})
        
        userInfo.password = new_password
        userInfo.save()
        messages.success(request, '密码修改成功')
        return redirect('/myApp/home/')
    
    return render(request, 'editPassword.html', {'userInfo': userInfo})


def logOut(request):
    request.session.flush()
    return redirect('/myApp/login/')


def register(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        confirm_password = request.POST.get('ckPassword')
        
        if password != confirm_password:
            messages.error(request, '两次输入的密码不一致')
            return render(request, 'register.html')
        
        if User.objects.filter(username=username).exists():
            messages.error(request, '用户名已存在')
            return render(request, 'register.html')
        
        user = User.objects.create(username=username, password=password)
        messages.success(request, '注册成功，请登录')
        return redirect('/myApp/login/')
    
    return render(request, 'register.html')


REMEMBER_COOKIE = 'zy_remember'
REMEMBER_SALT = 'zy-remember-me'
REMEMBER_AGE = 30 * 24 * 60 * 60  # 记住我有效期：30 天


def _remember_value(username, password):
    return signing.dumps({'u': username, 'p': password}, salt=REMEMBER_SALT)


def _saved_credentials(request):
    """读取“记住我”保存的账号密码，用于回填登录表单。"""
    raw = request.COOKIES.get(REMEMBER_COOKIE)
    if not raw:
        return '', ''
    try:
        data = signing.loads(raw, salt=REMEMBER_SALT, max_age=REMEMBER_AGE)
    except signing.BadSignature:
        return '', ''
    if not isinstance(data, dict):
        return '', ''
    return str(data.get('u') or ''), str(data.get('p') or '')


def login(request):
    if request.method == 'POST':
        username = request.POST.get('username', '')
        password = request.POST.get('password', '')
        remember = bool(request.POST.get('remember'))

        try:
            user = User.objects.get(username=username, password=password)
        except User.DoesNotExist:
            messages.error(request, '用户名或密码错误')
            saved_user, _ = _saved_credentials(request)
            return render(request, 'login.html', {
                'saved_username': username or saved_user,
                'saved_password': '',
                'remember_checked': remember,
            })

        request.session['username'] = username
        request.session['user_id'] = user.id
        # 关闭浏览器即失效，下次启动在登录页点击登录再进入首页
        request.session.set_expiry(0)

        response = redirect('/myApp/home/')
        if remember:
            response.set_cookie(
                REMEMBER_COOKIE, _remember_value(username, password),
                max_age=REMEMBER_AGE, httponly=True, samesite='Lax')
        else:
            response.delete_cookie(REMEMBER_COOKIE)
        return response

    # 已登录直接进首页
    if request.session.get('username') and User.objects.filter(
            username=request.session['username']).exists():
        return redirect('/myApp/home/')

    saved_user, saved_pwd = _saved_credentials(request)
    return render(request, 'login.html', {
        'saved_username': saved_user,
        'saved_password': saved_pwd,
        'remember_checked': bool(saved_user),
    })


def market_analysis(request):
    """行情分析页面"""
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')

    categories = []
    vegetables = []
    vegetables_by_category = {}
    veg_img_map = {}
    
    if LSTM_AVAILABLE:
        try:
            categories = get_available_categories()
            vegetables = get_all_vegetables()
            
            for category in categories:
                vegetables_by_category[category] = get_available_vegetables(category)

            # 从 CSV 中读取各蔬菜的图片链接（img 列），用于前端下拉展示
            try:
                csv_rows = load_chongqing_csv()
                for row in csv_rows:
                    name = (row.get('name') or '').strip()
                    img_url = (row.get('img') or '').strip()
                    if not name or not img_url:
                        continue
                    # 只记录第一次出现的图片链接，避免被后面重复覆盖
                    if name not in veg_img_map:
                        veg_img_map[name] = img_url
            except Exception as e:
                print(f"加载蔬菜图片链接失败: {e}")

        except Exception as e:
            print(f"获取蔬菜列表失败: {str(e)}")

    return render(request, 'marketAnalysis.html', {
        'userInfo': userInfo,
        'categories': categories,
        'vegetables': vegetables,
        'vegetables_by_category': vegetables_by_category,
        # 前端下拉图片映射（键：蔬菜名称，值：img 列中的完整图片链接）
        'veg_img_map_json': json.dumps(veg_img_map, ensure_ascii=False),
    })


def tianji(request):
    """天机页面"""
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    return redirect('/myApp/dashboard/')


def get_tianji_data(request):
    """天机数据API"""
    data = {
        'success': True,
        'data': {
            'temperature': 25.5,
            'humidity': 60,
            'weather': '晴天'
        }
    }
    return JsonResponse(data)


def detail(request, id):
    """详情页面"""
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    return render(request, 'detail.html', {'userInfo': userInfo, 'id': id})


def mapChart(request):
    """地图图表页面"""
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')
    return render(request, 'mapChart.html', {'userInfo': userInfo})


def wordCloud(request):
    """词云页面"""
    userInfo = _get_user(request)
    if not userInfo:
        return redirect('/myApp/login/')

    target_year = 2025
    # 默认显示一月（范围限定在 1~12）
    selected_month_raw = request.GET.get('month')
    if selected_month_raw is None:
        selected_month = 1  # 默认加载一月
    else:
        try:
            selected_month = int(selected_month_raw)
        except (TypeError, ValueError):
            selected_month = 1
    if selected_month < 1 or selected_month > 12:
        selected_month = 1

    months_list = list(range(1, 13))
    cloud_image_path = _get_precomputed_cloud_image(target_year, selected_month)

    return render(request, 'wordCloud.html', {
        'userInfo': userInfo,
        'months_list': months_list,
        'selected_month': selected_month,
        'cloud_image_path': cloud_image_path or '',
    })


def wordcloud_api(request):
    """
    词云API：根据前端选择的月份，返回 2025 年对应月份的树形词云图片路径。
    图片统一保存在 static/cloudImg2025/cloudWord_2025_{month}.png 中。
    """
    try:
        target_year = 2025
        month_raw = request.GET.get('month')
        try:
            month = int(month_raw) if month_raw is not None else datetime.now().month
        except (TypeError, ValueError):
            month = 1
        if month < 1 or month > 12:
            month = 1

        image_path = _get_precomputed_cloud_image(target_year, month)
        # 保证前端总能拿到一个可用路径（要么对应月份的树形词云，要么树形占位图）
        return JsonResponse({'success': True, 'image_path': image_path or ''})
    except Exception as e:
        print(f"wordcloud_api 出错: {e}")
        return JsonResponse({'success': False, 'error': '生成词云图失败，请稍后重试'})


def chat(request):
    """AI助手聊天页面"""
    if not request.session.get('user_id'):
        return redirect('/myApp/login/')

    userInfo = User.objects.get(id=request.session.get('user_id'))
    return render(request, 'chat.html', {'userInfo': userInfo})


def soil_data_api(request):
    """提供硬件环境监测数据（STM32 → MQTT → 缓存）。"""
    try:
        from myApp import mqtt_service
        d = mqtt_service.get_latest_soil_data()
        mqtt_status = mqtt_service.get_mqtt_status()
        return JsonResponse({
            'success': True,
            'data': {
                'status': d.get('status'),
                'temperature': d.get('temperature'),
                'soil_humidity': d.get('humidity'),
                'air_humidity': d.get('air_humidity'),
                'ph': d.get('ph'),
                'co2': d.get('co2'),
                'last_update': d.get('last_update'),
            },
            'mqtt_connected': bool(mqtt_status.get('connected')),
        })
    except ImportError:
        return JsonResponse({
            'success': False,
            'data': {'status': 'disconnected'},
            'mqtt_connected': False,
            'message': 'paho-mqtt 未安装',
        })


def mqtt_start_api(request):
    """手动启动 MQTT 客户端（正常随 Django 自启，此处作为兜底）。"""
    try:
        from myApp import mqtt_service
        mqtt_service.start_mqtt_client()
        return JsonResponse({'success': True, 'message': 'MQTT 已启动/已在运行'})
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)


# 重庆全部 38 个区县（名称与 geojson 一致）及中心坐标
CQ_DISTRICTS = [
    ('渝中区', 106.570, 29.552), ('江北区', 106.533, 29.577), ('南岸区', 106.560, 29.523),
    ('九龙坡区', 106.510, 29.497), ('沙坪坝区', 106.456, 29.541), ('大渡口区', 106.486, 29.481),
    ('渝北区', 106.630, 29.720), ('北碚区', 106.396, 29.805), ('巴南区', 106.519, 29.381),
    ('长寿区', 107.081, 29.857), ('涪陵区', 107.394, 29.703), ('永川区', 105.894, 29.355),
    ('合川区', 106.280, 29.972), ('江津区', 106.259, 29.290), ('綦江区', 106.651, 29.030),
    ('璧山区', 106.227, 29.593), ('铜梁区', 106.054, 29.849), ('潼南区', 105.839, 30.193),
    ('荣昌区', 105.596, 29.413), ('大足区', 105.768, 29.702), ('万州区', 108.408, 30.807),
    ('开州区', 108.415, 31.160), ('梁平区', 107.800, 30.675), ('黔江区', 108.770, 29.535),
    ('武隆区', 107.760, 29.325), ('丰都县', 107.732, 29.863), ('垫江县', 107.335, 30.330),
    ('忠县', 108.038, 30.303), ('云阳县', 108.697, 30.930), ('奉节县', 109.465, 31.019),
    ('巫山县', 109.878, 31.074), ('巫溪县', 109.570, 31.400), ('城口县', 108.664, 31.948),
    ('南川区', 107.099, 29.160),
    ('石柱土家族自治县', 108.116, 30.006), ('秀山土家族苗族自治县', 108.990, 28.448),
    ('酉阳土家族苗族自治县', 108.778, 28.846), ('彭水苗族土家族自治县', 108.173, 29.293),
]


def _cq_estimate_weather():
    """实时接口不可用时的气候参考值：按月份与区县地形做确定性估算（非实时数据）。"""
    import math
    month = datetime.now().month
    base_t = 17.0 + 8.2 * math.cos(2 * math.pi * (month - 7) / 12.0)
    base_h = 76 + 8 * math.cos(2 * math.pi * (month - 1) / 12.0)
    alt_adj = {
        '城口县': -6.0, '巫溪县': -4.5, '酉阳土家族苗族自治县': -3.0, '黔江区': -2.5,
        '石柱土家族自治县': -2.0, '秀山土家族苗族自治县': -2.0, '彭水苗族土家族自治县': -2.0,
        '开州区': -1.5, '奉节县': -1.5, '武隆区': -1.5, '云阳县': -1.0, '巫山县': -1.0,
    }
    data = []
    for idx, (name, lon, lat) in enumerate(CQ_DISTRICTS):
        adj = alt_adj.get(name, 0.0)
        seed = (idx * 37 + month * 11) % 9
        t = round(base_t + adj + (seed - 4) * 0.4, 1)
        h = int(round(min(94, max(42, base_h - adj * 1.2 + (seed - 4) * 1.2))))
        data.append({'name': name, 'temperature': t, 'humidity': h})
    return data


def cq_weather_api(request):
    """重庆 38 区县气象。

    优先 open-meteo 实时数据（后端代理 + 10 分钟缓存）；
    实时接口不可用时返回按月份/地形估算的气候参考值，保证大屏地图始终可渲染。
    """
    import requests as req
    from django.core.cache import cache

    cached = cache.get('cq_weather_live')
    if cached:
        return JsonResponse({'success': True, 'data': cached, 'source': 'live', 'cached': True})

    # 忽略系统代理：本机代理未开启时 requests 会直接报 ProxyError
    session = req.Session()
    try:
        session.trust_env = False
        session.proxies = {}
    except Exception:
        pass

    results = []
    errors = []
    deadline = time.time() + 12  # 总耗时上限，避免网络卡住拖慢页面
    try:
        for start in range(0, len(CQ_DISTRICTS), 10):
            if time.time() >= deadline:
                break
            batch = CQ_DISTRICTS[start:start + 10]
            lats = ','.join(str(d[2]) for d in batch)
            lons = ','.join(str(d[1]) for d in batch)
            url = ('https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s'
                   '&current=temperature_2m,relative_humidity_2m&timezone=Asia%%2FShanghai'
                   % (lats, lons))
            try:
                timeout = max(2, min(8, deadline - time.time()))
                resp = session.get(url, timeout=timeout)
                resp.raise_for_status()
                arr = resp.json()
                if not isinstance(arr, list):
                    arr = [arr]
                for d, item in zip(batch, arr):
                    cur = (item or {}).get('current') or {}
                    t, h = cur.get('temperature_2m'), cur.get('relative_humidity_2m')
                    if t is not None:
                        results.append({'name': d[0], 'temperature': t, 'humidity': h})
            except Exception as e:
                errors.append(str(e))

        if len(results) >= len(CQ_DISTRICTS) * 0.6:
            cache.set('cq_weather_live', results, 600)
            return JsonResponse({'success': True, 'data': results, 'source': 'live'})
        raise ValueError('; '.join(errors[-2:]) or '有效气象数据不足')
    except Exception as e:
        print('[气象] 实时获取失败，改用气候参考值：%s' % e, flush=True)
        est = _cq_estimate_weather()
        return JsonResponse({
            'success': True,
            'data': est,
            'source': 'estimate',
            'message': str(e),
        })


def chongqing_map_api(request):
    """提供重庆区县GeoJSON；优先本地 chongqingmap.json，失败则返回错误。"""
    try:
        geo_path = os.path.join(BASE_DIR, 'localData', 'json', 'chongqingmap.json')
        if not os.path.exists(geo_path):
            return JsonResponse({'success': False, 'message': '地图文件不存在'}, status=404)
        with open(geo_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        # 直接返回原始 geojson，前端 fetch(...).json() 可直接使用
        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({'success': False, 'message': f'读取重庆地图失败: {e}'}, status=500)


def predict_api(request):
    """
    预测API接口
    接收参数：
    - veg_name: 蔬菜名称
    - mode: 预测模式 ('single' 或 'trend')
    - months: 预测月数 (单月预测: 1-12, 趋势预测: 3,6,9,12)
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': '只支持POST请求'})
    
    try:
        import json
        data = json.loads(request.body)
        
        veg_name = data.get('veg_name')
        mode = data.get('mode')
        months = data.get('months')
        
        if not veg_name:
            return JsonResponse({'success': False, 'error': '请选择蔬菜名称'})
        
        if mode not in ['single', 'trend']:
            return JsonResponse({'success': False, 'error': '预测模式必须是single或trend'})
        
        try:
            months = int(months)
        except (ValueError, TypeError):
            return JsonResponse({'success': False, 'error': '预测月数必须是数字'})
        
        if mode == 'single':
            if not (1 <= months <= 12):
                return JsonResponse({'success': False, 'error': '单月预测月数必须在1-12之间'})
        elif mode == 'trend':
            if months not in [3, 6, 9, 12]:
                return JsonResponse({'success': False, 'error': '趋势预测月数必须是3、6、9或12'})
        
        if not LSTM_AVAILABLE:
            return JsonResponse({'success': False, 'error': 'LSTM预测模块未加载'})
        
        # 使用上方已导入的 lstm_predict，避免与视图函数 predict 同名冲突
        if mode == 'single':
            result, error = lstm_predict("全部", veg_name, "single", "volume", months)
        else:
            result, error = lstm_predict("全部", veg_name, "trend", "volume", months)
        
        if error:
            return JsonResponse({'success': False, 'error': error})
        
        if not result:
            return JsonResponse({'success': False, 'error': '预测失败，未返回结果'})
        
        # ===== 在原有基础上补充“对比+文字建议”等分析信息（参考 market_analysis_api 的风格） =====
        volumes = result.volume.tolist() if result.volume is not None else []
        if not volumes:
            return JsonResponse({'success': False, 'error': '未获取到销量预测结果'})
        
        import numpy as np
        volume_array = np.array(volumes)
        
        # 当前预测销量：单月模式取第一个值，趋势模式取最后一个值
        if mode == 'single':
            current_volume = float(volume_array[0]) if len(volume_array) > 0 else 0.0
        else:
            current_volume = float(volume_array[-1]) if len(volume_array) > 0 else 0.0
        
        avg_volume = float(np.mean(volume_array)) if len(volume_array) > 0 else 0.0
        min_volume = float(np.min(volume_array)) if len(volume_array) > 0 else 0.0
        max_volume = float(np.max(volume_array)) if len(volume_array) > 0 else 0.0
        volume_range = f"{min_volume:.2f} - {max_volume:.2f}"
        
        # 简单趋势判断（仅用于生成文字描述）
        trend = '平稳'
        change_percent = 0.0
        if len(volume_array) > 1:
            first_v = float(volume_array[0])
            last_v = float(volume_array[-1])
            if first_v > 0:
                change_percent = ((last_v - first_v) / first_v) * 100
                if change_percent > 5:
                    trend = '增长'
                elif change_percent < -5:
                    trend = '下降'
                else:
                    trend = '平稳'
        
        # 获取去年同月、上个月、下个月成交量，用于单月模式下的对比 / 柱状图显示
        historical_volume = None
        prev_month_volume = None
        next_month_volume = None
        if result.labels and len(result.labels) > 0:
            try:
                import pandas as pd
                from datetime import datetime
                csv_path = os.path.join(
                    os.path.dirname(os.path.dirname(__file__)),
                    'localData',
                    'csv',
                    'VegetableDate（2021-2026）.csv'
                )
                if os.path.exists(csv_path):
                    df = pd.read_csv(csv_path, encoding="utf-8-sig")
                    label = result.labels[0]  # 例如 "2025-07"
                    year, month = map(int, label.split('-'))
                    if "name" in df.columns and "year" in df.columns and "month" in df.columns:
                        df_veg = df[df["name"].astype(str).str.strip() == str(veg_name)]
                        
                        # 获取去年同月数据
                        last_year_data = df_veg[
                            (df_veg["year"].astype(int) == year - 1)
                            & (df_veg["month"].astype(int) == month)
                        ]
                        if not last_year_data.empty and "volume" in last_year_data.columns:
                            historical_volume = float(
                                pd.to_numeric(last_year_data.iloc[0]["volume"], errors='coerce')
                            )
                            if pd.isna(historical_volume):
                                historical_volume = None
                        
                        # 计算上个月和下个月的年份月份
                        # 上个月
                        if month == 1:
                            prev_year = year - 1
                            prev_month = 12
                        else:
                            prev_year = year
                            prev_month = month - 1
                        
                        # 下个月
                        if month == 12:
                            next_year = year + 1
                            next_month = 1
                        else:
                            next_year = year
                            next_month = month + 1
                        
                        # 获取上个月历史数据
                        prev_month_data = df_veg[
                            (df_veg["year"].astype(int) == prev_year)
                            & (df_veg["month"].astype(int) == prev_month)
                        ]
                        if not prev_month_data.empty and "volume" in prev_month_data.columns:
                            prev_month_volume = float(
                                pd.to_numeric(prev_month_data.iloc[0]["volume"], errors='coerce')
                            )
                            if pd.isna(prev_month_volume):
                                prev_month_volume = None
                        
                        # 如果上个月没有历史数据，使用预测数据
                        if prev_month_volume is None and mode == 'single':
                            try:
                                # 计算上个月相对于当前预测月份的偏移量
                                # 如果当前预测的是未来第months个月，上个月就是未来第(months-1)个月
                                prev_months_offset = months - 1
                                if prev_months_offset >= 1 and prev_months_offset <= 12:
                                    prev_result, prev_error = lstm_predict("全部", veg_name, "single", "volume", prev_months_offset)
                                    if prev_result and prev_result.volume is not None and len(prev_result.volume) > 0:
                                        prev_month_volume = float(prev_result.volume[0])
                            except Exception as e:
                                print(f"预测上个月数据失败: {e}")
                        
                        # 获取下个月历史数据（如果存在）
                        next_month_data = df_veg[
                            (df_veg["year"].astype(int) == next_year)
                            & (df_veg["month"].astype(int) == next_month)
                        ]
                        if not next_month_data.empty and "volume" in next_month_data.columns:
                            next_month_volume = float(
                                pd.to_numeric(next_month_data.iloc[0]["volume"], errors='coerce')
                            )
                            if pd.isna(next_month_volume):
                                next_month_volume = None
                        
                        # 如果下个月没有历史数据，使用预测数据
                        if next_month_volume is None and mode == 'single':
                            try:
                                # 计算下个月相对于当前预测月份的偏移量
                                # 如果当前预测的是未来第months个月，下个月就是未来第(months+1)个月
                                next_months_offset = months + 1
                                if next_months_offset >= 1 and next_months_offset <= 12:
                                    next_result, next_error = lstm_predict("全部", veg_name, "single", "volume", next_months_offset)
                                    if next_result and next_result.volume is not None and len(next_result.volume) > 0:
                                        next_month_volume = float(next_result.volume[0])
                            except Exception as e:
                                print(f"预测下个月数据失败: {e}")
            except Exception as e:
                print(f"获取历史成交量数据失败: {e}")
                historical_volume = None
                prev_month_volume = None
                next_month_volume = None
        
        # 计算环比（mom_percent）：(当前月 - 上个月) / 上个月 * 100（主要用于生成建议）
        mom_percent = None
        if mode == 'single' and prev_month_volume is not None and prev_month_volume > 0:
            mom_percent = ((current_volume - prev_month_volume) / prev_month_volume) * 100
        
        # 计算同比（去年同月成交量对比，主要用于趋势总结和参考）
        yoy_percent = None
        if historical_volume and historical_volume > 0:
            if mode == 'single':
                compare_volume = current_volume
            else:
                compare_volume = float(volume_array[0]) if len(volume_array) > 0 else 0.0
            if compare_volume > 0:
                yoy_percent = ((compare_volume - historical_volume) / historical_volume) * 100
        
        # 计算销量波动风险（仅用于给出“高/中/低风险”文字提示）
        volatility = 0.0
        if len(volume_array) > 1:
            volatility = float(np.std(volume_array) / avg_volume * 100) if avg_volume > 0 else 0.0
        
        # 生成三类文字提示（直接返回给前端，predict.html 会放在左上角）
        # 1. 总体趋势一句话总结
        trend_summary = ""
        if mode == 'single':
            # 优先使用环比数据进行分析（环比更能反映近期趋势变化）
            if mom_percent is not None:
                if mom_percent > 15:
                    trend_summary = f"预测销量约 {current_volume:.0f} 斤，较上个月大幅增长约 {mom_percent:.1f}%，需求明显放大"
                elif mom_percent > 5:
                    trend_summary = f"预测销量约 {current_volume:.0f} 斤，较上个月略有增长约 {mom_percent:.1f}%，整体走势偏强"
                elif mom_percent > -5:
                    trend_summary = f"预测销量约 {current_volume:.0f} 斤，与上个月基本持平（变化 {mom_percent:.1f}%）"
                else:
                    trend_summary = f"预测销量约 {current_volume:.0f} 斤，较上个月略有下降约 {abs(mom_percent):.1f}%，需求略显走弱"
            # 如果没有环比数据，再考虑使用同比数据作为参考
            elif yoy_percent is not None:
                if yoy_percent > 15:
                    trend_summary = f"预测销量约 {current_volume:.0f} 斤，较去年同期大幅增长约 {yoy_percent:.1f}%，需求明显放大"
                elif yoy_percent > 5:
                    trend_summary = f"预测销量约 {current_volume:.0f} 斤，较去年同期略有增长约 {yoy_percent:.1f}%，整体走势偏强"
                elif yoy_percent > -5:
                    trend_summary = f"预测销量约 {current_volume:.0f} 斤，与去年同期基本持平（变化 {yoy_percent:.1f}%）"
                else:
                    trend_summary = f"预测销量约 {current_volume:.0f} 斤，较去年同期略有下降约 {abs(yoy_percent):.1f}%，需求略显走弱"
            else:
                trend_summary = f"预测销量约 {current_volume:.0f} 斤，整体处于近年常规水平"
        else:
            # trend 模式：关注一段时间内走势
            if len(volumes) > 1:
                first_v = volumes[0]
                last_v = volumes[-1]
                if last_v > first_v * 1.15:
                    trend_summary = "未来一段时间内销量总体呈明显上升趋势，市场需求持续增强"
                elif last_v > first_v * 1.05:
                    trend_summary = "未来一段时间内销量温和上升，需求稳中有增"
                elif last_v < first_v * 0.85:
                    trend_summary = "未来一段时间内销量呈明显下降趋势，需关注需求走弱风险"
                elif last_v < first_v * 0.95:
                    trend_summary = "未来一段时间内销量略有回落，需求可能阶段性走弱"
                else:
                    trend_summary = "未来一段时间内销量整体平稳，未出现明显放大或收缩"
            else:
                trend_summary = "销量预测显示整体走势较为平稳"
        
        # 2. 风险解释 & 风险等级
        risk_explanation = ""
        risk_level = "低风险"
        if volatility > 25:
            risk_level = "高风险"
            risk_explanation = "销量波动较大，近期订单变化明显，建议谨慎安排种植与备货节奏"
        elif volatility > 12:
            risk_level = "需关注"
            risk_explanation = "销量存在一定波动，市场需求弹性较强，建议分批安排种植/出货，避免集中风险"
        else:
            risk_level = "低风险"
            risk_explanation = "销量波动不大，整体较为平稳，可按常规节奏安排生产和销售"
        
        # 3. 简单操作建议（扩大/保持/收缩种植）- 基于环比数据生成
        action_suggestion = ""
        if mode == 'single':
            # 优先使用环比数据生成建议（环比更能反映近期趋势）
            if mom_percent is not None:
                if mom_percent > 15:
                    action_suggestion = "建议适度扩大种植规模，并提前规划采收与销售渠道，以满足放大的市场需求"
                elif mom_percent > 5:
                    action_suggestion = "建议在保证质量的前提下小幅增加种植面积，适度提升供给"
                elif mom_percent > -5:
                    action_suggestion = "建议保持当前种植规模，根据订单情况灵活微调，不必大幅变动"
                elif mom_percent > -15:
                    action_suggestion = "建议观望为主，控制种植节奏，避免过量投放导致库存压力"
                else:
                    action_suggestion = "建议谨慎安排种植，优先消化现有库存，避免新增过多产能"
            # 如果没有环比数据，再考虑使用同比数据
            elif yoy_percent is not None:
                if yoy_percent > 15:
                    action_suggestion = "建议适度扩大种植规模，并提前规划采收与销售渠道，以满足放大的市场需求"
                elif yoy_percent > 5:
                    action_suggestion = "建议在保证质量的前提下小幅增加种植面积，适度提升供给"
                elif yoy_percent > -5:
                    action_suggestion = "建议保持当前种植规模，根据订单情况灵活微调，不必大幅变动"
                elif yoy_percent > -15:
                    action_suggestion = "建议观望为主，控制种植节奏，避免过量投放导致库存压力"
                else:
                    action_suggestion = "建议谨慎安排种植，优先消化现有库存，避免新增过多产能"
            else:
                action_suggestion = "建议结合本地历史销量和现实订单情况，稳步安排种植计划"
        else:
            if len(volumes) > 1:
                first_v = volumes[0]
                last_v = volumes[-1]
                if last_v > first_v * 1.1:
                    action_suggestion = "建议适度提前备货和安排种植，利用销量上升窗口期提高收益"
                elif last_v < first_v * 0.9:
                    action_suggestion = "建议控制种植规模和备货节奏，优先以销定产，降低需求下滑带来的风险"
                else:
                    action_suggestion = "建议以稳定供应为主，根据后续市场反馈灵活微调种植面积"
            else:
                action_suggestion = "建议结合本地订单情况与历史经验，稳健推进生产计划"
        
        # 拼装返回数据（兼容原有前端字段）
        response_data = {
            'success': True,
            'data': {
                'veg_name': result.veg_name,
                'category': result.category,
                'mode': result.mode,
                'target': result.target,
                'months': result.months,
                'labels': result.labels,
                # 前端优先尝试读取 volume，其次 predictions，两者保持一致
                'volume': volumes,
                'predictions': volumes,
                'historical_volume': historical_volume,
                'prev_month_volume': prev_month_volume,  # 上个月数据（历史或预测）
                'next_month_volume': next_month_volume,  # 下个月数据（历史或预测）
                # 文本分析字段（与 predict.html 中的 renderPredictionResult 对应）
                'trend_summary': trend_summary,
                'risk_explanation': risk_explanation,
                'action_suggestion': action_suggestion,
                'risk_level': risk_level,
                # 额外数值字段（目前前端未必全部使用，但保留便于扩展）
                'current_volume': round(current_volume, 2),
                'avg_volume': round(avg_volume, 2),
                'volume_range': volume_range,
                'trend': trend,
                'change_percent': round(abs(change_percent), 2),
                'mom_percent': round(mom_percent, 2) if mom_percent is not None else None,  # 环比百分比
                'yoy_percent': round(yoy_percent, 2) if yoy_percent is not None else None,  # 同比百分比（仅作参考）
            }
        }
        
        return JsonResponse(response_data)
        
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': '请求数据格式错误'})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'success': False, 'error': f'预测过程中发生错误: {str(e)}'})


def market_analysis_api(request):
    """
    行情分析API接口（价格预测）
    接收参数：
    - veg_name: 蔬菜名称
    - mode: 预测模式 ('single' 或 'trend')
    - months: 预测月数 (单月预测: 1-12, 趋势预测: 3,6,9,12)
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': '只支持POST请求'})
    
    try:
        data = json.loads(request.body)
        
        veg_name = data.get('veg_name')
        mode = data.get('mode')
        months = data.get('months')
        
        if not veg_name:
            return JsonResponse({'success': False, 'error': '请选择蔬菜名称'})
        
        if mode not in ['single', 'trend']:
            return JsonResponse({'success': False, 'error': '预测模式必须是single或trend'})
        
        try:
            months = int(months)
        except (ValueError, TypeError):
            return JsonResponse({'success': False, 'error': '预测月数必须是数字'})
        
        if mode == 'single':
            if not (1 <= months <= 12):
                return JsonResponse({'success': False, 'error': '单月预测月数必须在1-12之间'})
        elif mode == 'trend':
            if months not in [3, 6, 9, 12]:
                return JsonResponse({'success': False, 'error': '趋势预测月数必须是3、6、9或12'})
        
        if not LSTM_AVAILABLE:
            return JsonResponse({'success': False, 'error': 'LSTM预测模块未加载'})
        
        # 预测价格（target="price"）
        result, error = lstm_predict("全部", veg_name, mode, "price", months)
        
        if error:
            return JsonResponse({'success': False, 'error': error})
        
        if not result:
            return JsonResponse({'success': False, 'error': '预测失败，未返回结果'})
        
        # 计算分析结果（价格相关指标）
        prices = result.price.tolist() if result.price is not None else []
        if not prices:
            return JsonResponse({'success': False, 'error': '未获取到价格预测结果'})
        
        import numpy as np
        price_array = np.array(prices)
        # 单月预测用第一个价格，趋势预测用最后一个价格
        if mode == 'single':
            current_price = float(price_array[0]) if len(price_array) > 0 else 0.0
        else:
            current_price = float(price_array[-1]) if len(price_array) > 0 else 0.0
        avg_price = float(np.mean(price_array)) if len(price_array) > 0 else 0.0
        min_price = float(np.min(price_array)) if len(price_array) > 0 else 0.0
        max_price = float(np.max(price_array)) if len(price_array) > 0 else 0.0
        price_range = f"{min_price:.2f} - {max_price:.2f}"
        
        # 计算趋势（如果有多个月的数据）
        trend = '平稳'
        change_percent = 0.0
        if len(price_array) > 1:
            first_price = float(price_array[0])
            last_price = float(price_array[-1])
            if first_price > 0:
                change_percent = ((last_price - first_price) / first_price) * 100
                if change_percent > 5:
                    trend = '上涨'
                elif change_percent < -5:
                    trend = '下跌'
                else:
                    trend = '平稳'
        
        # 获取历史价格数据（用于对比）
        historical_price = None
        prev_month_price = None
        next_month_price = None
        if result.labels and len(result.labels) > 0:
            # 获取第一个预测月份的去年同月价格、上个月价格、下个月价格
            try:
                import pandas as pd
                csv_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'localData', 'csv', 'VegetableDate（2021-2026）.csv')
                if os.path.exists(csv_path):
                    df = pd.read_csv(csv_path, encoding="utf-8-sig")
                    # 字段映射：新数据集用驼峰命名，沿用下文的旧列名判断
                    df = df.rename(columns={
                        k: v for k, v in
                        {'minPrice': 'min_price', 'maxPrice': 'max_price', 'avgPrice': 'avg_price'}.items()
                        if k in df.columns and v not in df.columns
                    })
                    label = result.labels[0]  # 格式: "2025-07"
                    year, month = map(int, label.split('-'))
                    if "name" in df.columns and "year" in df.columns and "month" in df.columns:
                        df_veg = df[df["name"].astype(str).str.strip() == str(veg_name)]
                        
                        # 查找去年同月的数据
                        last_year_data = df_veg[(df_veg["year"].astype(int) == year - 1) & (df_veg["month"].astype(int) == month)]
                        if not last_year_data.empty:
                            # 尝试获取平均价格
                            if "avg_price" in last_year_data.columns:
                                historical_price = float(pd.to_numeric(last_year_data.iloc[0]["avg_price"], errors='coerce'))
                            elif "min_price" in last_year_data.columns and "max_price" in last_year_data.columns:
                                min_p = float(pd.to_numeric(last_year_data.iloc[0]["min_price"], errors='coerce'))
                                max_p = float(pd.to_numeric(last_year_data.iloc[0]["max_price"], errors='coerce'))
                                if not (pd.isna(min_p) or pd.isna(max_p)):
                                    historical_price = (min_p + max_p) / 2.0
                            if historical_price and pd.isna(historical_price):
                                historical_price = None
                        
                        # 单月预测模式下，获取上个月和下个月的价格
                        if mode == 'single':
                            # 计算上个月
                            prev_year = year
                            prev_month = month - 1
                            if prev_month < 1:
                                prev_month = 12
                                prev_year = year - 1
                            
                            # 查找上个月的数据
                            prev_data = df_veg[(df_veg["year"].astype(int) == prev_year) & (df_veg["month"].astype(int) == prev_month)]
                            if not prev_data.empty:
                                if "avg_price" in prev_data.columns:
                                    prev_month_price = float(pd.to_numeric(prev_data.iloc[0]["avg_price"], errors='coerce'))
                                elif "min_price" in prev_data.columns and "max_price" in prev_data.columns:
                                    min_p = float(pd.to_numeric(prev_data.iloc[0]["min_price"], errors='coerce'))
                                    max_p = float(pd.to_numeric(prev_data.iloc[0]["max_price"], errors='coerce'))
                                    if not (pd.isna(min_p) or pd.isna(max_p)):
                                        prev_month_price = (min_p + max_p) / 2.0
                                if prev_month_price and pd.isna(prev_month_price):
                                    prev_month_price = None
                            
                            # 计算下个月
                            next_year = year
                            next_month = month + 1
                            if next_month > 12:
                                next_month = 1
                                next_year = year + 1
                            
                            # 查找下个月的历史数据（如果存在）
                            next_data = df_veg[(df_veg["year"].astype(int) == next_year) & (df_veg["month"].astype(int) == next_month)]
                            if not next_data.empty:
                                if "avg_price" in next_data.columns:
                                    next_month_price = float(pd.to_numeric(next_data.iloc[0]["avg_price"], errors='coerce'))
                                elif "min_price" in next_data.columns and "max_price" in next_data.columns:
                                    min_p = float(pd.to_numeric(next_data.iloc[0]["min_price"], errors='coerce'))
                                    max_p = float(pd.to_numeric(next_data.iloc[0]["max_price"], errors='coerce'))
                                    if not (pd.isna(min_p) or pd.isna(max_p)):
                                        next_month_price = (min_p + max_p) / 2.0
                                if next_month_price and pd.isna(next_month_price):
                                    next_month_price = None
                            
                            # 如果下个月没有历史数据，使用预测数据
                            if next_month_price is None:
                                try:
                                    # 计算下个月相对于当前预测月份的偏移量
                                    # 如果当前预测的是未来第months个月，下个月就是未来第(months+1)个月
                                    next_months_offset = months + 1
                                    if next_months_offset >= 1 and next_months_offset <= 12:
                                        next_result, next_error = lstm_predict("全部", veg_name, "single", "price", next_months_offset)
                                        if next_result and next_result.price is not None and len(next_result.price) > 0:
                                            next_month_price = float(next_result.price[0])
                                except Exception as e:
                                    print(f"预测下个月价格数据失败: {e}")
                            
            except Exception as e:
                print(f"获取历史价格数据失败: {e}")
                historical_price = None
                prev_month_price = None
                next_month_price = None
        
        # 计算环比（上个月价格对比）- 仅单月预测模式
        mom_price = None
        if mode == 'single' and prev_month_price and prev_month_price > 0:
            if current_price > 0:
                mom_price = ((current_price - prev_month_price) / prev_month_price) * 100
        
        # 准备图表数据
        chart_data = {
            'product': result.veg_name,
            'region': result.category or '默认地区',
            'dates': result.labels,
            'prices': prices,
            'currentPrice': current_price,
            'basePrice': avg_price,
            'unit': '元/斤',
            'source': 'LSTM模型预测',
            'mode': mode,
            'historical_price': historical_price,  # 单月预测时包含去年同月价格
            'prev_month_price': prev_month_price if mode == 'single' else None,  # 上个月价格
            'next_month_price': next_month_price if mode == 'single' else None,  # 下个月价格
            'mom_percent': mom_price  # 环比百分比
        }
        
        # 计算同比（去年同月价格对比）
        yoy_price = None
        if historical_price and historical_price > 0:
            # 单月预测用当前价格，趋势预测用第一个月的价格
            if mode == 'single':
                compare_price = current_price
            else:
                compare_price = float(price_array[0]) if len(price_array) > 0 else 0.0
            if compare_price > 0:
                yoy_price = ((compare_price - historical_price) / historical_price) * 100
        
        # 计算价格波动风险
        price_volatility = 0.0
        if len(price_array) > 1:
            price_volatility = float(np.std(price_array) / avg_price * 100) if avg_price > 0 else 0.0
        
        # 生成四类文字提示（业务解读风格）
        # 1. 预测价格的一句话总结
        price_summary = ""
        if mode == 'single':
            # 单月预测：基于同比判断
            if yoy_price is not None:
                if yoy_price > 10:
                    price_summary = f"预测价格{current_price:.2f}元/斤，较去年同期上涨{yoy_price:.1f}%，市场预期偏强"
                elif yoy_price > 0:
                    price_summary = f"预测价格{current_price:.2f}元/斤，较去年同期略涨{yoy_price:.1f}%，市场表现良好"
                elif yoy_price > -10:
                    price_summary = f"预测价格{current_price:.2f}元/斤，较去年同期变化{yoy_price:.1f}%，价格基本平稳"
                else:
                    price_summary = f"预测价格{current_price:.2f}元/斤，较去年同期下降{abs(yoy_price):.1f}%，市场预期偏弱"
            else:
                price_summary = f"预测价格{current_price:.2f}元/斤，市场供需相对平衡"
        else:  # trend模式
            if len(prices) > 1:
                first_p = prices[0]
                last_p = prices[-1]
                trend_desc = ""
                if last_p > first_p * 1.1:
                    trend_desc = "整体呈上涨趋势，市场预期向好"
                elif last_p < first_p * 0.9:
                    trend_desc = "整体呈下跌趋势，需关注市场变化"
                else:
                    trend_desc = "趋势平稳，市场表现稳定"
                
                # 如果有同比数据，加入同比信息
                if yoy_price is not None:
                    if yoy_price > 10:
                        price_summary = f"未来价格{trend_desc}，且较去年同期上涨{yoy_price:.1f}%，市场热度较高"
                    elif yoy_price > 0:
                        price_summary = f"未来价格{trend_desc}，且较去年同期略涨{yoy_price:.1f}%"
                    elif yoy_price > -10:
                        price_summary = f"未来价格{trend_desc}，与去年同期基本持平"
                    else:
                        price_summary = f"未来价格{trend_desc}，且较去年同期下降{abs(yoy_price):.1f}%，市场可能偏弱"
                else:
                    price_summary = f"未来价格{trend_desc}"
            else:
                price_summary = "价格预测显示市场表现稳定"
        
        # 2. 去年同月的同比解读
        yoy_interpretation = ""
        if yoy_price is not None:
            if yoy_price > 15:
                yoy_interpretation = f"较去年同期上涨{yoy_price:.1f}%，价格明显高于历史同期，市场热度较高"
            elif yoy_price > 5:
                yoy_interpretation = f"较去年同期上涨{yoy_price:.1f}%，价格略高于历史同期，市场表现良好"
            elif yoy_price > -5:
                yoy_interpretation = f"较去年同期变化{yoy_price:.1f}%，价格与历史同期基本持平"
            elif yoy_price > -15:
                yoy_interpretation = f"较去年同期下降{abs(yoy_price):.1f}%，价格略低于历史同期，需关注市场变化"
            else:
                yoy_interpretation = f"较去年同期下降{abs(yoy_price):.1f}%，价格明显低于历史同期，市场可能偏弱"
        else:
            yoy_interpretation = "暂无去年同期数据对比"
        
        # 3. 价格波动风险提示和风险等级
        risk_hint = ""
        risk_level = None
        if price_volatility > 20:
            risk_hint = "价格波动较大，存在较高市场风险，建议密切关注价格变化，谨慎操作"
            risk_level = "高风险"
        elif price_volatility > 10:
            risk_hint = "价格存在一定波动，市场存在不确定性，建议适度关注并做好风险预案"
            risk_level = "需关注"
        elif price_volatility > 5:
            risk_hint = "价格波动较小，市场相对稳定，可正常进行交易规划"
            risk_level = "低风险"
        else:
            risk_hint = "价格波动很小，市场表现稳定，风险较低"
            risk_level = "低风险"
        
        # 4. 简单的操作建议（卖/囤/观望）
        operation_advice = ""
        if mode == 'single':
            # 单月预测：基于同比和价格水平判断
            if yoy_price is not None:
                if yoy_price > 15:
                    operation_advice = "建议囤货，价格明显高于历史同期，市场热度较高"
                elif yoy_price > 5:
                    operation_advice = "建议观望或小量囤货，价格略高于历史同期"
                elif yoy_price > -5:
                    operation_advice = "建议观望，价格与历史同期基本持平，可按需采购"
                elif yoy_price > -15:
                    operation_advice = "建议观望或适当销售，价格略低于历史同期"
                else:
                    operation_advice = "建议销售，价格明显低于历史同期，及时出货"
            else:
                operation_advice = "建议观望，价格保持平稳，可按需采购"
        else:  # trend模式
            if len(prices) > 1:
                first_p = prices[0]
                last_p = prices[-1]
                if last_p > first_p * 1.1:
                    operation_advice = "建议囤货，未来价格呈上涨趋势，可提前布局"
                elif last_p < first_p * 0.9:
                    operation_advice = "建议销售，未来价格呈下跌趋势，及时出货"
                else:
                    operation_advice = "建议观望，价格趋势平稳，可按需操作"
            else:
                operation_advice = "建议观望，价格趋势平稳，可按需操作"
        
        # 分析结果
        analysis_result = {
            'current_price': f"{current_price:.2f}",
            'avg_price': f"{avg_price:.2f}",
            'price_range': price_range,
            'trend': trend,
            'change_percent': f"{abs(change_percent):.2f}",
            'yoy_price': round(yoy_price, 2) if yoy_price is not None else None,  # 同比价格
            'yoy_percent': round(yoy_price, 2) if yoy_price is not None else None,  # 同比百分比（与yoy_price相同）
            'mom_percent': round(mom_price, 2) if mom_price is not None else None,  # 环比百分比
            'price_summary': price_summary,  # 价格总结
            'yoy_interpretation': yoy_interpretation,  # 同比解读
            'risk_hint': risk_hint,  # 风险提示
            'operation_advice': operation_advice,  # 操作建议
            # 参考 predict.html 的字段结构
            'trend_summary': price_summary,  # 趋势总结（使用价格总结）
            'risk_level': risk_level,  # 风险等级
            'risk_explanation': risk_hint,  # 风险解释（使用风险提示）
            'action_suggestion': operation_advice,  # 操作建议
            'suggestion': operation_advice  # 建议（兼容字段）
        }
        
        response_data = {
            'success': True,
            'data': {
                'veg_name': result.veg_name,
                'category': result.category,
                'mode': result.mode,
                'months': result.months,
                'labels': result.labels,
                'prices': prices,
                'chart_data': chart_data,
                'analysis_result': analysis_result
            }
        }
        
        return JsonResponse(response_data)
        
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': '请求数据格式错误'})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'success': False, 'error': f'预测过程中发生错误: {str(e)}'})