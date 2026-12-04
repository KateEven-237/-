# -*- coding: utf-8 -*-
"""农蛙 AI 对话：调用火山方舟豆包，并结合平台行情/预测数据回答。"""
import json
import os
import re
from datetime import datetime

import requests
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FC_PATH = os.path.join(ROOT, "localData", "forecasts.json")
KEY_FILE = os.path.join(ROOT, "localData", "ark_api_key.txt")

# 随仓库分发的共享 Key，保证别人下载后农蛙可直接对话；
# 环境变量 ARK_API_KEY 或 localData/ark_api_key.txt 可覆盖（优先级更高）。
DEFAULT_ARK_KEY = "e0e1c882-3b82-4621-8ec7-616167423bd6"


def _load_ark_key():
    """优先读环境变量，其次读本地密钥文件，最后回落到仓库内置的共享 Key。"""
    env_key = os.environ.get("ARK_API_KEY", "").strip()
    if env_key:
        return env_key
    try:
        with open(KEY_FILE, encoding="utf-8") as f:
            file_key = f.read().strip()
        if file_key:
            return file_key
    except Exception:
        pass
    return DEFAULT_ARK_KEY


ARK_KEY = _load_ark_key()
ARK_MODEL = os.environ.get("ARK_MODEL", "doubao-seed-2-1-lite-260915").strip()
ARK_BASE = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")

MAX_MSG = 500        # 单条消息长度上限
MAX_HISTORY = 6      # 带上的历史轮数
_cache = {}

# 口语叫法 -> forecasts.json 里的标准品种名
ALIASES = {
    # 番茄类
    "番茄": "西红柿", "洋柿子": "西红柿",
    # 薯类
    "洋芋": "土豆", "马铃薯": "土豆",
    "红薯": "地瓜", "红苕": "地瓜", "番薯": "地瓜",
    # 甘蓝类
    "卷心菜": "包菜", "圆白菜": "包菜", "甘蓝": "包菜", "包心菜": "包菜",
    # 辣椒类（标准名里有青椒、长尖椒、小米辣、彩椒等，不要笼统映射到“辣椒”）
    "尖椒": "长尖椒", "青尖椒": "长尖椒",
    # 花菜类
    "菜花": "花菜", "椰菜花": "花菜",
    "青花菜": "西兰花", "绿花菜": "西兰花",
    # 白菜类（避免“白菜”这种会误伤“小白菜”的短词）
    "黄秧白": "大白菜",
    # 调味类
    "老姜": "生姜", "蒜头": "大蒜", "芫荽": "香菜", "圆葱": "洋葱", "葱头": "洋葱",
    # 豆类
    "豆角": "四季豆", "芸豆": "四季豆", "长豆角": "豇豆",
    # 菌类
    "冬菇": "香菇",
    # 其他
    "莴苣": "莴笋", "西芹": "芹菜",
    "玉米": "鲜玉米", "包谷": "鲜玉米",
}


def _forecasts():
    if "fc" not in _cache:
        with open(FC_PATH, encoding="utf-8") as f:
            _cache["fc"] = json.load(f)
    return _cache["fc"]


def _matched_names(msg, names):
    """找出用户这句话里提到的品种（含常见别称），按出现顺序最多两个。"""
    found = []                     # [(位置, 标准名)]
    claimed = [False] * len(msg)   # 已被更长别名占用的字符，避免短别名重复命中

    def add(pos, name):
        if name not in [n for _, n in found]:
            found.append((pos, name))

    # 长别名优先，例如“长豆角”占住后，“豆角”就不再匹配成四季豆
    for alias in sorted(ALIASES, key=len, reverse=True):
        target = ALIASES[alias]
        if target not in names:
            continue
        start = msg.find(alias)
        while start != -1:
            end = start + len(alias)
            if not any(claimed[start:end]):
                for i in range(start, end):
                    claimed[i] = True
                add(start, target)
                break
            start = msg.find(alias, start + 1)

    for n in names:
        pos = msg.find(n)
        if pos == -1 or any(claimed[pos:pos + len(n)]):
            continue
        for i in range(pos, pos + len(n)):
            claimed[i] = True
        add(pos, n)

    found.sort(key=lambda x: x[0])
    return [n for _, n in found][:2]


def _soil_context():
    """读取可视化大屏环境监测的最新土壤传感器数据。"""
    try:
        from myApp import mqtt_service
        d = mqtt_service.get_latest_soil_data()
    except Exception as exc:
        return "【大屏环境监测】暂时读不到传感器数据（%s）。" % exc

    status = d.get("status") or "disconnected"

    def fmt(v, unit="", nd=1):
        if v is None:
            return "暂无"
        try:
            return "%.*f%s" % (nd, float(v), unit)
        except (TypeError, ValueError):
            return "暂无"

    label = {"connected": "在线", "expired": "数据已过期", "disconnected": "离线"}.get(status, status)
    lines = ["【大屏环境监测（土壤传感器）】", "状态：%s" % label]
    if status == "connected":
        lines.append("温度：%s；土壤湿度：%s；空气湿度：%s；土壤pH：%s；CO2：%s" % (
            fmt(d.get("temperature"), "℃"),
            fmt(d.get("humidity"), "%"),
            fmt(d.get("air_humidity"), "%"),
            fmt(d.get("ph"), "", 2),
            fmt(d.get("co2"), " ppm", 0),
        ))
        if d.get("last_update"):
            lines.append("最后更新：%s" % d["last_update"])
    elif status == "expired":
        lines.append("传感器数据已超过 2 分钟没更新，只能作为过期参考，回答时要说明这一点。")
        if d.get("last_update"):
            lines.append("最后更新：%s" % d["last_update"])
    else:
        lines.append("传感器当前离线，没有可用的实时读数，回答时不要编造数值。")
    return "\n".join(lines)


def _context(msg):
    """拼给模型的平台数据快照，控制长度，只带当前问题相关的品种。"""
    fc = _forecasts()
    series = fc.get("series") or {}
    names = list(series.keys())
    if not names:
        return "当前没有可用的平台数据。"

    latest = series[names[0]]["history"][-1]["ym"]
    rows = []
    for name, s in series.items():
        h = s["history"][-1]
        rows.append((name, float(h["price"]), float(h["volume"])))
    rows.sort(key=lambda x: x[2], reverse=True)

    lines = [
        "当前日期：%s" % datetime.now().strftime("%Y-%m-%d"),
        "数据最新月份：%s（月度数据；价格单位元/公斤，成交量单位公斤）" % latest,
        "成交量前5：%s" % "；".join(
            "%s 价%.2f 量%.0f" % (n, p, v) for n, p, v in rows[:5]),
    ]

    for name in _matched_names(msg, names):
        s = series[name]
        hist = s["history"][-6:]
        lines.append("【%s】品类：%s" % (name, s.get("category") or "未分类"))
        lines.append("近6个月：" + "；".join(
            "%s 价%.2f 量%.0f" % (h["ym"], h["price"], h["volume"]) for h in hist))
        pf = s["priceForecast"][:6]
        vf = s["volumeForecast"][:6]
        lines.append("价格预测：" + "；".join(
            "%s %.2f(%.2f~%.2f)" % (x["ym"], x["value"], x["low"], x["high"]) for x in pf))
        lines.append("销量预测：" + "；".join(
            "%s %.0f(%.0f~%.0f)" % (x["ym"], x["value"], x["low"], x["high"]) for x in vf))

    if not _matched_names(msg, names):
        lines.append("用户这轮没点名具体品种，需要时可以让用户说出品种名，不要自己编数据。")

    lines.append(_soil_context())
    return "\n".join(lines)


SYSTEM_HEADER = (
    "你是「知耘智农」平台的农蛙助手，一只戴草帽、扛锄头的黄色小农蛙。\n"
    "回答要求：口语化、简短（一般不超过120字），可以带一点可爱的语气。\n"
    "回复里禁止使用任何 emoji、表情符号或颜文字，只输出纯文字。\n"
    "涉及行情、销量、预测时，只能依据下面给出的平台数据回答；"
    "数据里没有的就直说没有，不要编造。价格单位是元/公斤，成交量是公斤，预测是月度预测。\n"
    "涉及土壤、温度、湿度、pH、CO2 等环境问题时，以大屏环境监测数据为准；"
    "传感器离线或数据过期要如实说明。\n"
    "不要输出 Markdown 表格，最多用分号分隔的短句。\n\n"
    "【平台数据】\n"
)


def _clean_reply(text):
    """兜底清掉模型偶尔带出来的 emoji 和多余空白。"""
    text = re.sub(
        "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\uFE0F\u200D]",
        "", text or "")
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


@csrf_exempt
def mascot_chat_api(request):
    if not request.session.get("username"):
        return JsonResponse({"ok": False, "error": "请先登录后再和农蛙聊天"},
                            json_dumps_params={"ensure_ascii": False})
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "仅支持 POST 请求"},
                            json_dumps_params={"ensure_ascii": False})
    if not ARK_KEY:
        return JsonResponse({"ok": False, "error": "这台电脑没有配置 AI Key：请把 Key 写入 localData/ark_api_key.txt，或设置环境变量 ARK_API_KEY 后重启项目"},
                            json_dumps_params={"ensure_ascii": False})

    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return JsonResponse({"ok": False, "error": "请求格式不正确"},
                            json_dumps_params={"ensure_ascii": False})

    msg = str(body.get("message") or "").strip()[:MAX_MSG]
    if not msg:
        return JsonResponse({"ok": False, "error": "先说点什么吧"},
                            json_dumps_params={"ensure_ascii": False})

    history = []
    for item in (body.get("history") or [])[-MAX_HISTORY:]:
        role = item.get("role")
        content = str(item.get("content") or "").strip()[:MAX_MSG]
        if role in ("user", "assistant") and content:
            history.append({"role": role, "content": content})

    messages = [{"role": "system", "content": SYSTEM_HEADER + _context(msg)}]
    messages.extend(history)
    messages.append({"role": "user", "content": msg})

    try:
        sess = requests.Session()
        sess.trust_env = False  # 不走系统代理，避免 ProxyError
        resp = sess.post(
            ARK_BASE + "/chat/completions",
            headers={"Authorization": "Bearer " + ARK_KEY,
                     "Content-Type": "application/json"},
            json={"model": ARK_MODEL, "messages": messages, "temperature": 0.7,
                  "max_tokens": 400, "thinking": {"type": "disabled"}},
            timeout=60,
        )
        data = resp.json()
    except Exception as exc:
        return JsonResponse({"ok": False, "error": "连接 AI 服务失败：%s" % exc},
                            json_dumps_params={"ensure_ascii": False})

    if resp.status_code != 200:
        detail = ""
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                detail = err.get("message") or err.get("code") or ""
            detail = detail or data.get("message") or ""
        return JsonResponse({"ok": False, "error": "AI 服务返回 %s：%s" % (resp.status_code, str(detail)[:200])},
                            json_dumps_params={"ensure_ascii": False})

    try:
        reply = _clean_reply(data["choices"][0]["message"]["content"])
    except Exception:
        return JsonResponse({"ok": False, "error": "AI 返回内容格式异常"},
                            json_dumps_params={"ensure_ascii": False})
    if not reply:
        return JsonResponse({"ok": False, "error": "AI 没返回内容，再问一次试试"},
                            json_dumps_params={"ensure_ascii": False})

    return JsonResponse({"ok": True, "reply": reply},
                        json_dumps_params={"ensure_ascii": False})
