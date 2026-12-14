# -*- coding: utf-8 -*-
"""农蛙 AI 对话：调用火山方舟豆包，并结合平台行情/预测数据回答。"""
import json
import os
import re
from datetime import datetime

import pandas as pd
import requests
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from myApp import coze_client

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FC_PATH = os.path.join(ROOT, "localData", "json", "forecasts.json")
REC_PATH = os.path.join(ROOT, "localData", "json", "recommendations.json")
DATASET_CSV = os.path.join(ROOT, "localData", "csv", "VegetableDate（2021-2026）.csv")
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

    for n in sorted(names, key=len, reverse=True):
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


def _dataset():
    """月度数据集（2021-2026），带缓存。"""
    if "ds" not in _cache:
        df = pd.read_csv(DATASET_CSV, encoding="utf-8-sig")
        df["ym"] = pd.to_datetime(df["ym"] + "-01")
        _cache["ds"] = df
    return _cache["ds"]


def _recommendations():
    """种植推荐，按品种建索引。"""
    if "rec" not in _cache:
        try:
            with open(REC_PATH, encoding="utf-8") as f:
                data = json.load(f)
            _cache["rec"] = {x["name"]: x for x in data.get("items", [])}
        except Exception:
            _cache["rec"] = {}
    return _cache["rec"]


def _live_quotes(name=None, limit=400):
    """重庆专区实时行情；数据库不可用时返回空列表。"""
    try:
        from utils import liveData
        rows = liveData.load_quotes(limit, "cq")
    except Exception:
        return []
    if name:
        rows = [r for r in rows if r.get("name") == name]
    return rows


def _overview_context():
    try:
        df = _dataset()
        latest = df["ym"].max()
        cur = df[df["ym"] == latest]
        top = cur.sort_values("volume", ascending=False).head(5)
        return ("【平台概览】数据覆盖 %s ~ %s，共 %d 个品种、%d 个月份；最新月 %s 均价 %.2f 元/公斤，总成交量 %.0f 公斤；成交量前五：%s。"
                % (df["ym"].min().strftime("%Y-%m"), latest.strftime("%Y-%m"),
                   df["name"].nunique(), df["ym"].nunique(), latest.strftime("%Y-%m"),
                   cur["avgPrice"].mean(), cur["volume"].sum(),
                   "、".join("%s(%.0f)" % (r["name"], r["volume"]) for _, r in top.iterrows())))
    except Exception as exc:
        return "【平台概览】暂时读不到月度数据集（%s）。" % exc


def _variety_context(name, item, live_rows=None):
    lines = ["【%s】品类：%s" % (name, item.get("category") or "未分类")]
    hist = item.get("history") or []
    if hist:
        lines.append("近12月历史：" + "；".join(
            "%s 价%.2f 量%.0f" % (h["ym"], h["price"], h["volume"]) for h in hist[-12:]))
    pf = (item.get("priceForecast") or [])[:12]
    vf = (item.get("volumeForecast") or [])[:12]
    if pf:
        lines.append("价格预测（元/公斤）：" + "；".join("%s %.2f" % (x["ym"], x["value"]) for x in pf))
    if vf:
        lines.append("销量预测（公斤）：" + "；".join("%s %.0f" % (x["ym"], x["value"]) for x in vf))
    try:
        g = _dataset()
        g = g[g["name"] == name]
        yr = g.groupby("year").agg(p=("avgPrice", "mean"), v=("volume", "sum"))
        if len(yr):
            lines.append("年度：" + "；".join(
                "%d 均价%.2f 总量%.0f" % (int(y), r["p"], r["v"]) for y, r in yr.iterrows()))
    except Exception:
        pass
    rec = _recommendations().get(name)
    if rec:
        lines.append("种植推荐：%s，评分%.2f，%s" % (
            rec.get("level") or "-", float(rec.get("score") or 0), (rec.get("advice") or "")[:60]))
    quotes = [r for r in (live_rows or _live_quotes(name)) if r.get("name") == name]
    if quotes:
        lines.append("最新实时报价（元/斤）：" + "；".join(
            "%s %s %.2f" % (q["date"], q.get("region") or q.get("source") or "", q["price"])
            for q in quotes[:3]))
    return "\n".join(lines)


def _live_only_context(name, rows):
    """只有实时行情、没有月度历史/预测的品种（如贡菜、魔芋）。"""
    q = [r for r in rows if r.get("name") == name][:5]
    if not q:
        return "【%s】平台暂无该品种的数据。" % name
    return ("【%s】月度数据集里没有该品种，只有实时行情（元/斤）：" % name
            + "；".join("%s %s %.2f" % (x["date"], x.get("region") or x.get("source") or "", x["price"])
                       for x in q))


def _hot_context():
    try:
        df = _dataset()
        latest = df["ym"].max()
        cur = df[df["ym"] == latest].sort_values(
            ["popularity", "volume"], ascending=[False, False]).head(8)
        return "【本月热度榜】" + "；".join(
            "%s %d星(量%.0f)" % (r["name"], int(r["popularity"]), r["volume"]) for _, r in cur.iterrows())
    except Exception as exc:
        return "【本月热度榜】暂时不可用（%s）。" % exc


def _recommend_context(hits):
    items = _recommendations()
    if not items:
        return "【种植推荐】暂无推荐数据。"
    picked = [items[n] for n in hits if n in items]
    if not picked:
        picked = sorted(items.values(), key=lambda x: float(x.get("score") or 0), reverse=True)[:5]
    return "【种植推荐】" + "；".join(
        "%s %s %.2f %s" % (x.get("name"), x.get("level") or "-",
                           float(x.get("score") or 0), (x.get("advice") or "")[:40])
        for x in picked)


def _quote_context(hits, rows=None):
    rows = rows if rows is not None else _live_quotes()
    if not rows:
        return "【实时行情】现在读不到实时行情（MySQL 可能未启动），不要编造实时价格。"
    prices = [r["price"] for r in rows if r.get("price")]
    avg = sum(prices) / len(prices) if prices else 0
    n_names = len({r["name"] for r in rows})
    lines = ["【实时行情】重庆专区 %d 条、%d 个品种，最新日期 %s，全部品种均价 %.2f 元/斤"
             % (len(rows), n_names, rows[0].get("date") or "-", avg)]
    for n in hits:
        q = [r for r in rows if r.get("name") == n][:3]
        if q:
            lines.append("%s 实时报价：" % n + "；".join(
                "%s %s %.2f" % (x["date"], x.get("region") or "", x["price"]) for x in q))
        else:
            lines.append("实时行情库里暂时没有%s的报价，不要用整体均价代替。" % n)
    if not hits:
        lines.append("样例：" + "；".join(
            "%s %s %.2f" % (r["name"], r["date"], r["price"]) for r in rows[:5]))
    return "\n".join(lines)


def _context(msg):
    """拼给模型的平台数据快照：概览 + 命中品种 + 按问题追加专题。"""
    fc = _forecasts()
    series = fc.get("series") or {}
    names = list(series.keys())
    if not names:
        return "当前没有可用的平台数据。"

    live_rows = _live_quotes()
    live_names = {r["name"] for r in live_rows if r.get("name")}
    universe = list(dict.fromkeys(names + sorted(live_names)))
    hits = _matched_names(msg, universe)

    parts = [
        "当前日期：%s" % datetime.now().strftime("%Y-%m-%d"),
        _overview_context(),
    ]

    for name in hits:
        if name in series:
            parts.append(_variety_context(name, series[name], live_rows))
        else:
            parts.append(_live_only_context(name, live_rows))

    if not hits:
        parts.append("用户这轮没点名具体品种；涉及具体品种时，可以引导用户说出品种名，不要编造数据。")

    if any(k in msg for k in ("热", "热门", "排行", "榜", "人气")):
        parts.append(_hot_context())
    if any(k in msg for k in ("推荐", "种什么", "种植", "适合", "种啥")):
        parts.append(_recommend_context(hits))
    if any(k in msg for k in ("实时", "今天", "最新", "现在", "报价", "市场价", "行情")):
        parts.append(_quote_context(hits, live_rows))

    parts.append(_soil_context())
    return "\n".join(p for p in parts if p)


SYSTEM_HEADER = (
    "你是「知耘智农」平台的农蛙助手，一只戴草帽、扛锄头的黄色小农蛙。\n"
    "回答要求：口语化、简短（一般不超过120字），可以带一点可爱的语气。\n"
    "回复里禁止使用任何 emoji、表情符号或颜文字，只输出纯文字。\n"
    "你掌握平台的全部数据：2021-2026 月度历史行情、未来 12 个月预测、种植推荐、"
    "本月热度排行、重庆实时行情、大屏土壤环境监测。\n"
    "涉及行情、销量、预测时，只能依据下面给出的平台数据回答；"
    "数据里没有的就直说没有，不要编造。历史与预测价格单位是元/公斤，成交量是公斤；"
    "实时行情单位是元/斤，回答时要标清单位。\n"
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


def _agent_reply(username, msg, conv_id):
    """深度思考：直接调用扣子智能体，返回 (回复, 会话 id, 错误信息)。"""
    user_key = "zhiyun-mascot-%s" % (username or "guest")
    try:
        if not conv_id:
            conv_id = coze_client.create_conversation(user_key)
        answer, conv_id2, _reasoning = coze_client.ask(
            conv_id, msg, user_key, timeout=90)
    except Exception as exc:  # noqa: BLE001
        return "", conv_id, str(exc)[:200]
    answer = _clean_reply(answer)
    return answer, (conv_id2 or conv_id), ("" if answer else "智能体没有返回内容")


@csrf_exempt
def mascot_chat_api(request):
    if not request.session.get("username"):
        return JsonResponse({"ok": False, "error": "请先登录后再和农蛙聊天"},
                            json_dumps_params={"ensure_ascii": False})
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "仅支持 POST 请求"},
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

    # 深度思考：直接调扣子智能体；失败时回落到豆包，保证有回答
    if body.get("deep"):
        reply, conv_id, err = _agent_reply(
            request.session.get("username"), msg,
            str(body.get("conversation_id") or "").strip())
        if reply:
            return JsonResponse({"ok": True, "reply": reply, "engine": "coze",
                                 "conversation_id": conv_id},
                                json_dumps_params={"ensure_ascii": False})
        print("[mascot] 智能体调用失败，回落豆包：%s" % err, flush=True)

    if not ARK_KEY:
        return JsonResponse({"ok": False, "error": "这台电脑没有配置 AI Key：请把 Key 写入 localData/ark_api_key.txt，或设置环境变量 ARK_API_KEY 后重启项目"},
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

    return JsonResponse({"ok": True, "reply": reply, "engine": "doubao"},
                        json_dumps_params={"ensure_ascii": False})
