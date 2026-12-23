"""硬件控制页面与接口（供手机 / Android 模拟器浏览器访问）"""
import json
import logging

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from .mqtt_control import ACTION_MAP, CMD_TOPIC, current_cmd_topic, publish_command

logger = logging.getLogger(__name__)


def control_page(request):
    """移动端控制页面"""
    return render(request, "control.html", {"topic": CMD_TOPIC})


@require_POST
def command_api(request):
    """接收控制指令并下发到 MQTT。"""
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "detail": "请求体不是合法 JSON"}, status=400)

    action = (data.get("action") or "").strip()
    if action not in ACTION_MAP:
        return JsonResponse({"ok": False, "detail": "未知动作: %s" % action}, status=400)

    result = publish_command(action)
    logger.info("控制指令 %s -> %s", action, result)
    return JsonResponse(result, status=200 if result.get("ok") else 502)


@require_GET
def status_api(request):
    """返回 MQTT 连接状态与最新传感器数据，供页面轮询。"""
    info = {"connected": False, "topic": CMD_TOPIC, "soil": {}}
    try:
        from myApp import mqtt_service

        info["connected"] = bool(getattr(mqtt_service, "mqtt_connected", False))
        info["broker"] = getattr(mqtt_service, "MQTT_BROKER", "")
        info["soil"] = getattr(mqtt_service, "latest_soil_data", {})
        info["device_topic"] = getattr(mqtt_service, "latest_device_data_topic", None)
        info["topic"] = current_cmd_topic()
        stats = getattr(mqtt_service, "message_stats", {})
        info["last_message_time"] = stats.get("last_message_time")
    except Exception as e:
        info["detail"] = str(e)
    return JsonResponse(info)
