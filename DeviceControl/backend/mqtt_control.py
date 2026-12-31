"""
硬件控制指令下发。

固件（Stm32Code/User/mqttwifi/mqtt_drv.c）的控制协议：
    1. 先发送文本 "Manual" 进入手动模式（固件只在手动模式下执行开关指令）
    2. 再发送具体开关指令，如 "PumpOn" / "PumpOff"
    3. 发送 "Automatic" 可恢复自动模式

指令通过 MQTT 发布到设备的订阅主题，默认 pub555554，可用环境变量覆盖：
    MQTT_CMD_TOPIC   默认 pub555554
    MQTT_CMD_QOS     默认 0（固件只解析 QoS0 的 PUBLISH 报文，QoS1 会被丢弃）
"""
import os
import time
import logging

logger = logging.getLogger(__name__)

CMD_TOPIC = os.getenv("MQTT_CMD_TOPIC", "pub555554")
CMD_QOS = int(os.getenv("MQTT_CMD_QOS", "0"))

MANUAL_CMD = "Manual"
AUTO_CMD = "Automatic"

# 动作 -> (设备, 状态, 固件指令, 是否需要先切到手动模式)
# 实际接线：风扇接固件水泵通道，水泵接固件加湿通道，加湿器接固件降温风扇通道
ACTION_MAP = {
    "fan_on": ("风扇", "开", "PumpOn", True),
    "fan_off": ("风扇", "关", "PumpOff", True),
    "pump_on": ("水泵", "开", "HumiOn", True),
    "pump_off": ("水泵", "关", "HumiOff", True),
    "humidifier_on": ("加湿器", "开", "JWOn", True),
    "humidifier_off": ("加湿器", "关", "JWOff", True),
    "light_on": ("补光灯", "开", "LightOn", True),
    "light_off": ("补光灯", "关", "LightOff", True),
    "buzzer_on": ("报警蜂鸣器", "开", "BuzzerOn", True),
    "buzzer_off": ("报警蜂鸣器", "关", "BuzzerOff", True),
    "mode_auto": ("运行模式", "自动", AUTO_CMD, False),
    "mode_manual": ("运行模式", "手动", MANUAL_CMD, False),
}


def current_cmd_topic():
    """优先使用从硬件数据主题推导出的控制主题（subXXXXXX -> pubXXXXXX）。"""
    try:
        from myApp import mqtt_service

        topic = getattr(mqtt_service, "latest_device_data_topic", None)
        if topic and topic.startswith("sub"):
            return "pub" + topic[3:]
    except Exception:
        pass
    return CMD_TOPIC


def _publish_text(topic, text):
    """发布一条文本指令，返回 (是否成功, 说明)。"""
    # 优先复用 Django 启动时建立的 MQTT 长连接
    try:
        from myApp import mqtt_service

        client = getattr(mqtt_service, "mqtt_client", None)
        if client is not None and client.is_connected():
            info = client.publish(topic, text, qos=CMD_QOS)
            if info.rc == 0:
                return True, "已通过主连接发布"
            logger.warning("主连接发布失败 rc=%s，尝试临时连接", info.rc)
        else:
            logger.warning("主连接未连接，尝试临时连接")
    except Exception as e:
        logger.warning("加载 mqtt_service 失败: %s", e)

    # 主连接不可用时，临时建连发布
    try:
        import paho.mqtt.client as mqtt
        from myApp.mqtt_service import MQTT_BROKER, MQTT_PORT, MQTT_KEEPALIVE

        tmp = mqtt.Client(client_id="django_cmd_%d" % int(time.time()))
        tmp.connect(MQTT_BROKER, MQTT_PORT, MQTT_KEEPALIVE)
        tmp.loop_start()
        try:
            info = tmp.publish(topic, text, qos=CMD_QOS)
            info.wait_for_publish(timeout=5)
            ok = info.rc == 0
        finally:
            tmp.loop_stop()
            tmp.disconnect()
        return ok, "已通过临时连接发布" if ok else "临时连接发布失败"
    except Exception as e:
        logger.error("临时连接发布失败: %s", e)
        return False, "MQTT 发布失败: %s" % e


def publish_command(action):
    """按固件协议下发一条控制动作，返回执行结果。"""
    item = ACTION_MAP.get(action)
    if item is None:
        return {"ok": False, "detail": "未知动作: %s" % action}

    cmd_topic = current_cmd_topic()
    device, state, command, need_manual = item
    commands = [MANUAL_CMD, command] if need_manual else [command]

    for index, text in enumerate(commands):
        ok, detail = _publish_text(cmd_topic, text)
        if not ok:
            return {
                "ok": False,
                "topic": cmd_topic,
                "payload": command,
                "commands": commands,
                "detail": "%s 发送失败: %s" % (text, detail),
            }
        # 固件主循环约 1.2 秒才解析一条 MQTT 消息，两条指令间隔太短会被合并丢弃
        if index < len(commands) - 1:
            time.sleep(2.6)

    return {
        "ok": True,
        "topic": cmd_topic,
        "payload": command,
        "commands": commands,
        "detail": "、".join(commands) + " 已下发",
        "device": device,
        "state": state,
    }
