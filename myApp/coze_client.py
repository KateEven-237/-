# -*- coding: utf-8 -*-
"""扣子 OpenAPI 客户端：创建会话、发起对话、轮询结果、取回答。

只用一个 PAT + bot_id，服务端调用，浏览器不再直连扣子。
"""
import json
import os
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
_session.trust_env = False  # 不走系统代理，避免 Clash 代理导致的 ProxyError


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


def _chat_body(conv_id, user_key, question, image_id=None, stream=False):
    if image_id:
        content = json.dumps([
            {"type": "text", "text": question or "请帮我识别这张图片"},
            {"type": "image", "file_id": str(image_id)},
        ], ensure_ascii=False)
        message = {"role": "user", "content": content,
                   "content_type": "object_string"}
    else:
        message = {"role": "user", "content": question, "content_type": "text"}

    body = {
        "bot_id": BOT_ID,
        "user_id": user_key,
        "stream": stream,
        "auto_save_history": True,
        "additional_messages": [message],
    }
    if conv_id:
        body["conversation_id"] = conv_id
    return body


def _chat(conv_id, user_key, question, image_id=None):
    """发起一次对话，返回 chat_id。带 image_id 时按图文混合消息发送。"""
    body = _chat_body(conv_id, user_key, question, image_id, stream=False)
    r = _session.post(BASE + "/v3/chat", headers=HEADERS, json=body, timeout=60)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError("发起对话失败: %s" % data)
    d = data["data"]
    return str(d["id"]), str(d.get("conversation_id") or conv_id or "")


def upload_image(path, filename=None):
    """上传本地图片到扣子，返回 file_id，用于图文消息。"""
    fname = filename or os.path.basename(path)
    with open(path, "rb") as f:
        r = _session.post(BASE + "/v1/files/upload",
                          headers={"Authorization": "Bearer " + TOKEN},
                          files={"file": (fname, f, "image/jpeg")}, timeout=60)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError("图片上传失败: %s" % data)
    return str(data["data"]["id"])


def transcribe(audio_bytes, filename="voice.wav", content_type="audio/wav"):
    """语音转文字，返回识别文本。"""
    r = _session.post(BASE + "/v1/audio/transcriptions",
                      headers={"Authorization": "Bearer " + TOKEN},
                      files={"file": (filename, audio_bytes, content_type)},
                      timeout=90)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError("语音识别失败: %s" % data)
    return str((data.get("data") or {}).get("text") or "").strip()


def synthesize(text, voice_id, fmt="mp3", speed=1.0):
    """语音合成，返回音频二进制（mp3）。"""
    r = _session.post(BASE + "/v1/audio/speech", headers=HEADERS,
                      json={"input": text, "voice_id": str(voice_id),
                            "response_format": fmt, "speed": speed},
                      timeout=90)
    if r.status_code != 200 or "audio" not in (r.headers.get("Content-Type") or ""):
        raise RuntimeError("语音合成失败: %s" % r.text[:200])
    return r.content


_bot_voice = {"id": "", "ts": 0.0}


def get_bot_voice():
    """读取智能体在扣子平台配置的音色，缓存 10 分钟。"""
    now = time.time()
    if _bot_voice["id"] and now - _bot_voice["ts"] < 600:
        return _bot_voice["id"]
    try:
        r = _session.get(BASE + "/v1/bots/%s" % BOT_ID,
                         headers={"Authorization": "Bearer " + TOKEN},
                         params={"is_published": "true"}, timeout=15)
        infos = ((r.json().get("data") or {}).get("voice_info_list") or [])
        voice_id = ""
        for item in infos:
            if item.get("voice_id"):
                voice_id = str(item["voice_id"])
                if item.get("language_code") in ("zh", "", None):
                    break
        if voice_id:
            _bot_voice.update(id=voice_id, ts=now)
            return voice_id
    except Exception:  # noqa: BLE001
        pass
    # 兜底：智能体当前使用的音色
    return _bot_voice["id"] or "7426720361732931593"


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


def ask(conv_id, question, user_key="zhiyun-web", timeout=90, interval=1.0, image_id=None):
    """提问并等待回答，返回 (answer_text, conversation_id, reasoning_text)。

    只采纳 type=answer 的文本消息；function_call / tool_response / verbose
    都是中间过程，绝不能当作回答返回（否则会把插件调用的 JSON 显示给用户）。
    """
    chat_id, conv_id2 = _chat(conv_id, user_key, question, image_id=image_id)
    _log("chat %s 已发起，conversation=%s" % (chat_id, conv_id2))

    deadline = time.time() + timeout
    status = "in_progress"
    while time.time() < deadline:
        info = _retrieve(chat_id, conv_id2)
        status = info.get("status")
        if status in ("completed", "failed", "canceled", "requires_action"):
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

    if not answer:
        for m in msgs:
            if m.get("role") == "assistant" and str(m.get("content", "")).strip():
                answer = str(m["content"])
    return answer.strip(), conv_id2, reasoning.strip()


def ask_stream(conv_id, question, user_key="zhiyun-web", image_id=None):
    """流式对话，逐块产出事件字典：

    {"type": "chat", "conversation_id": ...}
    {"type": "reasoning", "text": ...}   思考过程增量
    {"type": "answer", "text": ...}      回答正文增量
    {"type": "tool", "state": "start"|"end", "name": ...}
    {"type": "error", "message": ...}
    {"type": "done", "answer": ..., "conversation_id": ...}

    调用方需自行累积 answer 增量；done 里的 answer 是兜底全文。
    """
    body = _chat_body(conv_id, user_key, question, image_id, stream=True)
    r = _session.post(BASE + "/v3/chat", headers=HEADERS, json=body,
                      stream=True, timeout=(15, 300))
    if r.status_code != 200:
        raise RuntimeError("流式对话失败: HTTP %s %s" % (r.status_code, r.text[:120]))

    event = ""
    answer = ""
    conv_id2 = conv_id or ""
    try:
        for raw in r.iter_lines(decode_unicode=False):
            if raw is None:
                continue
            line = raw.decode("utf-8", "replace")
            if line.startswith("event:"):
                event = line[6:].strip()
                continue
            if not line.startswith("data:"):
                continue
            try:
                d = json.loads(line[5:].strip())
            except Exception:
                continue
            if not isinstance(d, dict):
                continue

            if event == "conversation.chat.created":
                conv_id2 = str(d.get("conversation_id") or conv_id2)
                yield {"type": "chat", "conversation_id": conv_id2}
            elif event == "conversation.message.delta":
                if d.get("type") != "answer":
                    continue
                thinking = d.get("reasoning_content") or ""
                text = d.get("content") or ""
                if thinking:
                    yield {"type": "reasoning", "text": thinking}
                if text:
                    answer += text
                    yield {"type": "answer", "text": text}
            elif event == "conversation.message.completed":
                mtype = d.get("type")
                if mtype == "function_call":
                    name = ""
                    try:
                        name = (json.loads(d.get("content") or "{}") or {}).get("name", "")
                    except Exception:
                        pass
                    yield {"type": "tool", "state": "start", "name": name}
                elif mtype == "tool_response":
                    yield {"type": "tool", "state": "end", "name": ""}
                elif mtype == "answer" and not answer:
                    answer = str(d.get("content") or "")
            elif event == "conversation.chat.failed":
                msg = ((d.get("last_error") or {}).get("msg")) or "对话执行失败"
                yield {"type": "error", "message": msg}
                return
            elif event == "done":
                break
    finally:
        r.close()

    yield {"type": "done", "answer": answer, "conversation_id": conv_id2}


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
