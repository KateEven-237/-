# -*- coding: utf-8 -*-
"""现场演示：连上 MQTT 服务器，收一条硬件数据并解析。

与 myApp/mqtt_service.py 的 on_message 逻辑一致（第 129 行起）。
STM32 上报的真实格式（实测）：
    {"sensor1":19,"sensor2":51,"sensor3":0,"sensor4":0,"sensor5":409,"sensor6":4.8,...}
    sensor1=温度 sensor2=空气湿度 sensor4=土壤湿度 sensor5=CO2 sensor6=土壤pH

    python tools/demo_mqtt_listen.py          # 默认等 40 秒
    python tools/demo_mqtt_listen.py 90       # 等 90 秒
"""
import json
import sys
import time
import warnings

import paho.mqtt.client as mqtt

warnings.filterwarnings("ignore", category=DeprecationWarning)

BROKER, PORT, TOPIC = "47.109.89.8", 1883, "sub555554"
latest = {}



def on_message(client, userdata, msg):
    data = json.loads(msg.payload)
    latest["temperature"] = data.get("sensor1")
    latest["humidity"] = data.get("sensor4")
    print("温度", data.get("sensor1"), "土壤湿度", data.get("sensor4"),
          "pH", data.get("sensor6"), flush=True)



def make_client():
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION1,
                           client_id="zy-demo-%d" % int(time.time()))
    except AttributeError:
        return mqtt.Client(client_id="zy-demo-%d" % int(time.time()))


def main():
    wait = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    c = make_client()
    c.on_message = on_message
    c.connect(BROKER, PORT, 60)
    c.subscribe(TOPIC)
    print("已连接 %s:%d ，订阅 %s ，等待数据 %d 秒…" % (BROKER, PORT, TOPIC, wait), flush=True)
    c.loop_start()
    time.sleep(wait)
    c.loop_stop()
    c.disconnect()
    if latest:
        print("最后一次数据：", latest)
    else:
        print("这段时间没有收到新数据（设备当前未上报）；连接与订阅均已成功。")
        print("可切到平台「实时明细」页，查看设备最近一次上报的数值。")


if __name__ == "__main__":
    main()
