# -*- coding: utf-8 -*-
"""知耘 AI 会话接口：会话列表 / 新建 / 重命名 / 删除 / 消息 / 发送。"""
import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from myApp import coze_client
from myApp.models import ChatConversation, ChatMessage


def _uid(request):
    """登录用户 id；未登录按 0（访客）处理。"""
    return request.session.get("user_id") or 0


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except Exception:
        return {}


def _owned(request, cid):
    try:
        return ChatConversation.objects.get(id=int(cid), user_id=_uid(request))
    except (ChatConversation.DoesNotExist, ValueError, TypeError):
        return None


def conv_list(request):
    qs = ChatConversation.objects.filter(user_id=_uid(request))[:60]
    return JsonResponse({"code": 0, "data": [
        {
            "id": c.id,
            "title": c.title or "新对话",
            "updated_at": c.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
        } for c in qs
    ]})


@csrf_exempt
def conv_new(request):
    c = ChatConversation.objects.create(user_id=_uid(request), title="新对话")
    # 扣子会话延迟到首次提问时创建，避免产生空会话
    return JsonResponse({"code": 0, "data": {"id": c.id, "title": c.title}})


@csrf_exempt
def conv_rename(request, cid):
    c = _owned(request, cid)
    if not c:
        return JsonResponse({"code": 404, "msg": "会话不存在"})
    title = (_json(request).get("title") or "").strip()[:120]
    if not title:
        return JsonResponse({"code": 400, "msg": "标题不能为空"})
    c.title = title
    c.save(update_fields=["title", "updated_at"])
    return JsonResponse({"code": 0, "data": {"id": c.id, "title": c.title}})


@csrf_exempt
def conv_delete(request, cid):
    c = _owned(request, cid)
    if not c:
        return JsonResponse({"code": 404, "msg": "会话不存在"})
    try:
        coze_client.delete_conversation(c.coze_conv_id)
    except Exception:
        pass
    c.delete()
    return JsonResponse({"code": 0})


def conv_messages(request, cid):
    c = _owned(request, cid)
    if not c:
        return JsonResponse({"code": 404, "msg": "会话不存在"})
    return JsonResponse({"code": 0, "data": {
        "id": c.id,
        "title": c.title or "新对话",
        "messages": [
            {"role": m.role, "content": m.content,
             "time": m.created_at.strftime("%H:%M")}
            for m in c.messages.all()
        ],
    }})


@csrf_exempt
def conv_send(request, cid):
    c = _owned(request, cid)
    if not c:
        return JsonResponse({"code": 404, "msg": "会话不存在"})

    text = (_json(request).get("text") or "").strip()
    if not text:
        return JsonResponse({"code": 400, "msg": "内容不能为空"})

    # 先落库用户消息，界面可以立即显示
    ChatMessage.objects.create(conv=c, role="user", content=text)

    # 首次提问时创建扣子会话，后续复用（对话上下文由 conversation_id 维持）
    user_key = "zhiyun-u%s" % _uid(request)
    try:
        conv_id = c.coze_conv_id
        if not conv_id:
            conv_id = coze_client.create_conversation(user_key)
            c.coze_conv_id = conv_id
            c.save(update_fields=["coze_conv_id"])

        answer, conv_id2, _reasoning = coze_client.ask(conv_id, text, user_key)
        if conv_id2 and conv_id2 != c.coze_conv_id:
            c.coze_conv_id = conv_id2
            c.save(update_fields=["coze_conv_id"])
    except Exception as e:  # noqa: BLE001
        answer = "抱歉，这次没能拿到回答（%s）。请稍后再问一次。" % str(e)[:80]

    if not answer:
        answer = "抱歉，我没有生成有效回答，请换个说法再试一次。"

    ChatMessage.objects.create(conv=c, role="assistant", content=answer)

    # 标题取第一条用户提问
    if c.title in ("", "新对话"):
        c.title = text[:24]
    c.save(update_fields=["title", "updated_at"])

    return JsonResponse({"code": 0, "data": {
        "answer": answer,
        "title": c.title,
        "conv_id": c.id,
    }})
