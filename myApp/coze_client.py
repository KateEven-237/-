# -*- coding: utf-8 -*-
"""扣子 OpenAPI 客户端：创建会话、发起对话、轮询结果、取回答。

只用一个 PAT + bot_id，服务端调用，浏览器不再直连扣子。
"""
import time

import requests

TOKEN = ("pat_eL8TWSJhojIK3HoEm7burOTnL52P1wIixp2ibQyVjFRukRoKlYUFhtnfW6LIqbu8")
BOT_ID = "7714267863091167268"
BASE = "https://api.coze.cn"

HEADERS = {
    "Authorization": "Bearer " + TOKEN,
    "Content-Type": "application/json",
}

# 连接池：复用 TCP，减少握手开销
_session = requests.Session()


def _log(msg):
    print("[coze] %s" % msg, flush=True)


def create_conversation(user_key="zhiyun-web"):
    """创建扣子会话，返回 conversation_id。"""
    r = _session.post(BASE + "/v1/conversation/create", headers=HEADERS,
                      json={"bot_id": BOT_ID, "user_id": user_key}, timeout=30)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError("创建会话失败: %s" % data)
    return str(data["data"]["id"])


def _chat(conv_id, user_key, question):
    """发起一次对话，返回 chat_id。"""
    body = {
        "bot_id": BOT_ID,
        "user_id": user_key,
        "stream": False,
        "auto_save_history": True,
        "additional_messages": [
            {"role": "user", "content": question, "content_type": "text"}
        ],
    }
    if conv_id:
        body["conversation_id"] = conv_id
    r = _session.post(BASE + "/v3/chat", headers=HEADERS, json=body, timeout=60)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError("发起对话失败: %s" % data)
    d = data["data"]
    return str(d["id"]), str(d.get("conversation_id") or conv_id or "")


def _retrieve(chat_id, conv_id):
    r = _session.get(BASE + "/v3/chat/retrieve", headers=HEADERS,
                     params={"chat_id": chat_id, "conversation_id": conv_id}, timeout=30)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError("查询对话状态失败: %s" % data)
    return data["data"]


def _messages(chat_id, conv_id):
    r = _session.get(BASE + "/v3/chat/message/list", headers=HEADERS,
                     params={"chat_id": chat_id, "conversation_id": conv_id}, timeout=30)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError("拉取消息失败: %s" % data)
    return data.get("data") or []


def ask(conv_id, question, user_key="zhiyun-web", timeout=90, interval=1.0):
    """提问并等待回答，返回 (answer_text, conversation_id, reasoning_text)。

    只采纳 type=answer 的文本消息；function_call / tool_response / verbose
    都是中间过程，绝不能当作回答返回（否则会把插件调用的 JSON 显示给用户）。
    """
    chat_id, conv_id2 = _chat(conv_id, user_key, question)
    _log("chat %s 已发起，conversation=%s" % (chat_id, conv_id2))

    deadline = time.time() + timeout
    status = "in_progress"
    while time.time() < deadline:
        info = _retrieve(chat_id, conv_id2)
        status = info.get("status")
        if status in ("completed", "failed", "canceled"):
            break
        time.sleep(interval)

    if status != "completed":
        _log("对话未完成，状态=%s" % status)
    msgs = _messages(chat_id, conv_id2)

    answer, reasoning = "", ""
    for m in msgs:
        if m.get("role") != "assistant" or m.get("type") != "answer":
            continue
        if m.get("content_type") != "text":
            continue
        if not str(m.get("content", "")).strip():
            continue
        if m.get("reasoning_content"):
            reasoning += str(m["reasoning_content"])
        answer += str(m.get("content", ""))

    if not answer.strip():
        # 没有最终回答时，别把工具 JSON 抛给用户，给一句人话
        types = {m.get("type") for m in msgs}
        if "function_call" in types:
            answer = ("抱歉，这次助手的工具调用没有返回最终结果"
                      "（插件「zhiyun2_0」返回了异常内容）。请换一种问法，或稍后再试。")
        elif status != "completed":
            answer = "抱歉，这次回答超时了，请稍后再问一次。"
        else:
            answer = "抱歉，我没有生成有效回答，请换个说法再试一次。"

    return answer.strip(), conv_id2, reasoning.strip()


def delete_conversation(conv_id):
    """尽力删除扣子侧会话（失败不影响本地删除）。"""
    if not conv_id:
        return False
    try:
        r = _session.post(BASE + "/v1/conversation/delete", headers=HEADERS,
                          json={"conversation_id": conv_id}, timeout=20)
        return r.json().get("code") == 0
    except Exception as e:  # noqa: BLE001
        _log("删除扣子会话失败: %s" % e)
        return False
