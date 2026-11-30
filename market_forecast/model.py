# -*- coding: utf-8 -*-
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ml_core.forecast import forecast_target, load_data  # noqa: E402


def build(df=None):
    """训练价格预测模型并返回全部品种的预测结果。"""
    if df is None:
        df = load_data()
    return forecast_target(df, "avgPrice")
