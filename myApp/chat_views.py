# -*- coding: utf-8 -*-
"""知耘 AI 会话接口：会话列表 / 新建 / 重命名 / 删除 / 消息 / 发送。"""
import json
import os
import time
import uuid

from django.conf import settings
from django.db.models import Q
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from PIL import Image, ImageOps

from myApp import coze_client
from myApp.models import ChatConversation, ChatMessage

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_AUDIO_BYTES = 8 * 1024 * 1024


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


def _save_image(upload):
    """把上传图片压缩为 JPEG 存到 static/uploads/chat/，返回 (访问地址, 本地路径)。"""
    if upload.size > MAX_IMAGE_BYTES:
        raise ValueError("图片不能超过 10MB，请压缩后再试")
    try:
        img = Image.open(upload)
        img.load()
    except Exception:
        raise ValueError("无法识别这张图片，请换一张 JPG / PNG 图片")
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    img.thumbnail((1600, 1600))

    rel_dir = os.path.join("uploads", "chat", time.strftime("%Y%m%d"))
    abs_dir = os.path.join(settings.BASE_DIR, "static", rel_dir)
    os.makedirs(abs_dir, exist_ok=True)
    name = uuid.uuid4().hex + ".jpg"
    abs_path = os.path.join(abs_dir, name)
    img.save(abs_path, "JPEG", quality=85, optimize=True)
    url = "/static/" + rel_dir.replace(os.sep, "/") + "/" + name
    return url, abs_path


def _empty_conv(user_id):
    """同一用户只保留一个空的「新对话」：清掉多余空会话，返回保留的那条（没有则 None）。"""
    empties = list(
        ChatConversation.objects
        .filter(user_id=user_id, messages__isnull=True)
        .filter(Q(title="") | Q(title="新对话"))
        .order_by("-updated_at")
    )
    if not empties:
        return None
    keep = empties[0]
    extra_ids = [c.id for c in empties[1:]]
    if extra_ids:
        ChatConversation.objects.filter(id__in=extra_ids).delete()
    return keep


def conv_list(request):
    _empty_conv(_uid(request))
    qs = ChatConversation.objects.filter(user_id=_uid(request))[:60]
    return JsonResponse({"code": 0, "data": [
        {
            "id": c.id,
            "title": c.title or "新对话",
            "updated_at": timezone.localtime(c.updated_at).strftime("%Y-%m-%d %H:%M:%S"),
        } for c in qs
    ]})


@csrf_exempt
def conv_new(request):
    uid = _uid(request)
    # 已有空的「新对话」就直接复用，不再重复新建
    keep = _empty_conv(uid)
    if keep:
        return JsonResponse({"code": 0, "data": {"id": keep.id, "title": keep.title or "新对话"}})
    c = ChatConversation.objects.create(user_id=uid, title="新对话")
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
            {"role": m.role, "content": m.content, "image": m.image,
             "time": timezone.localtime(m.created_at).strftime("%H:%M")}
            for m in c.messages.all()
        ],
    }})


@csrf_exempt
def conv_send(request, cid):
    c = _owned(request, cid)
    if not c:
        return JsonResponse({"code": 404, "msg": "会话不存在"})

    if request.content_type and request.content_type.startswith("multipart/form-data"):
        text = (request.POST.get("text") or "").strip()
        upload = request.FILES.get("image")
    else:
        text = (_json(request).get("text") or "").strip()
        upload = None

    if not text and not upload:
        return JsonResponse({"code": 400, "msg": "内容不能为空"})

    image_url, image_id = "", ""
    if upload:
        try:
            image_url, abs_path = _save_image(upload)
            image_id = coze_client.upload_image(abs_path)
        except ValueError as e:
            return JsonResponse({"code": 400, "msg": str(e)})
        except Exception as e:  # noqa: BLE001
            return JsonResponse({"code": 500, "msg": "图片上传失败：%s" % str(e)[:60]})

    # 先落库用户消息，界面可以立即显示
    ChatMessage.objects.create(conv=c, role="user", content=text, image=image_url)

    # 首次提问时创建扣子会话，后续复用（对话上下文由 conversation_id 维持）
    user_key = "zhiyun-u%s" % _uid(request)
    try:
        conv_id = c.coze_conv_id
        if not conv_id:
            conv_id = coze_client.create_conversation(user_key)
            c.coze_conv_id = conv_id
            c.save(update_fields=["coze_conv_id"])

        answer, conv_id2, _reasoning = coze_client.ask(
            conv_id, text, user_key, image_id=image_id)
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
        c.title = text[:24] if text else "图片识别"
    c.save(update_fields=["title", "updated_at"])

    return JsonResponse({"code": 0, "data": {
        "answer": answer,
        "title": c.title,
        "image": image_url,
        "conv_id": c.id,
    }})


def _sse(event, payload):
    """格式化一条 SSE 消息（event + JSON data）。"""
    return "event: %s\ndata: %s\n\n" % (event, json.dumps(payload, ensure_ascii=False))


@csrf_exempt
def conv_send_stream(request, cid):
    """流式发送：边生成边返回，前端不再空等整段回答。"""
    c = _owned(request, cid)
    if not c:
        return JsonResponse({"code": 404, "msg": "会话不存在"})

    if request.content_type and request.content_type.startswith("multipart/form-data"):
        text = (request.POST.get("text") or "").strip()
        upload = request.FILES.get("image")
    else:
        text = (_json(request).get("text") or "").strip()
        upload = None

    if not text and not upload:
        return JsonResponse({"code": 400, "msg": "内容不能为空"})

    image_url, image_id = "", ""
    if upload:
        try:
            image_url, abs_path = _save_image(upload)
            image_id = coze_client.upload_image(abs_path)
        except ValueError as e:
            return JsonResponse({"code": 400, "msg": str(e)})
        except Exception as e:  # noqa: BLE001
            return JsonResponse({"code": 500, "msg": "图片上传失败：%s" % str(e)[:60]})

    ChatMessage.objects.create(conv=c, role="user", content=text, image=image_url)
    user_key = "zhiyun-u%s" % _uid(request)

    def gen():
        answer, title = "", c.title
        yield _sse("status", {"text": "正在思考…"})
        try:
            conv_id = c.coze_conv_id
            if not conv_id:
                conv_id = coze_client.create_conversation(user_key)
                c.coze_conv_id = conv_id
                c.save(update_fields=["coze_conv_id"])

            for ev in coze_client.ask_stream(conv_id, text, user_key, image_id=image_id):
                kind = ev.get("type")
                if kind == "chat":
                    new_id = ev.get("conversation_id")
                    if new_id and new_id != c.coze_conv_id:
                        c.coze_conv_id = new_id
                        c.save(update_fields=["coze_conv_id"])
                elif kind == "reasoning":
                    yield _sse("reason", {"text": ev["text"]})
                elif kind == "answer":
                    answer += ev["text"]
                    yield _sse("delta", {"text": ev["text"]})
                elif kind == "tool":
                    stage = "正在调用数据工具…" if ev.get("state") == "start" else "正在整理结果…"
                    yield _sse("status", {"text": stage})
                elif kind == "error":
                    answer = "抱歉，这次没能拿到回答（%s）。请稍后再问一次。" % ev["message"][:80]
                    yield _sse("error", {"message": answer})
                elif kind == "done" and not answer and ev.get("answer"):
                    answer = ev["answer"]
                    yield _sse("delta", {"text": answer})
        except Exception as e:  # noqa: BLE001
            if not answer:
                answer = "抱歉，这次没能拿到回答（%s）。请稍后再问一次。" % str(e)[:80]
            yield _sse("error", {"message": answer})
        finally:
            if not answer:
                answer = "抱歉，我没有生成有效回答，请换个说法再试一次。"
            try:
                ChatMessage.objects.create(conv=c, role="assistant", content=answer)
                if title in ("", "新对话"):
                    title = text[:24] if text else "图片识别"
                    c.title = title
                c.save(update_fields=["title", "updated_at"])
            except Exception:  # noqa: BLE001
                pass
            yield _sse("done", {"answer": answer, "title": title, "conv_id": c.id})

    resp = StreamingHttpResponse(gen(), content_type="text/event-stream; charset=utf-8")
    resp["Cache-Control"] = "no-cache"
    resp["X-Accel-Buffering"] = "no"
    return resp


@csrf_exempt
def asr(request):
    """语音识别：前端录音（WAV）上传，返回识别文字。"""
    if request.method != "POST":
        return JsonResponse({"code": 405, "msg": "仅支持 POST"})
    upload = request.FILES.get("audio")
    if not upload:
        return JsonResponse({"code": 400, "msg": "没有收到音频"})
    if upload.size > MAX_AUDIO_BYTES:
        return JsonResponse({"code": 400, "msg": "录音太长了，请分段输入"})
    try:
        text = coze_client.transcribe(upload.read(), upload.name or "voice.wav")
    except Exception as e:  # noqa: BLE001
        return JsonResponse({"code": 500, "msg": "语音识别失败：%s" % str(e)[:60]})
    return JsonResponse({"code": 0, "data": {"text": text}})


@csrf_exempt
def tts(request):
    """把一段回答合成为语音，返回 mp3 二进制。使用智能体在扣子平台配置的音色。"""
    if request.method != "POST":
        return JsonResponse({"code": 405, "msg": "仅支持 POST"})
    data = _json(request)
    text = (data.get("text") or "").strip()
    if not text:
        return JsonResponse({"code": 400, "msg": "没有可播报的内容"})
    if len(text.encode("utf-8")) > 1024:
        return JsonResponse({"code": 400, "msg": "这段文字太长，请分段播报"})
    try:
        audio = coze_client.synthesize(text, coze_client.get_bot_voice())
    except Exception as e:  # noqa: BLE001
        return JsonResponse({"code": 500, "msg": "语音合成失败：%s" % str(e)[:60]})
    resp = HttpResponse(audio, content_type="audio/mpeg")
    resp["Cache-Control"] = "no-store"
    return resp
