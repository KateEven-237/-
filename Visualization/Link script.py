import time
import random


class SoilDevice:
    def __init__(self, port, address):
        self.port = port
        self.address = address
        self.connected = False

    def open(self):
        time.sleep(1.2 + random.uniform(0.2, 0.6))
        if random.random() > 0.05:
            self.connected = True
            return {"status": "OK", "addr": self.address}
        return {"status": "ERROR"}

    def handshake(self):
        time.sleep(0.8 + random.uniform(0.1, 0.3))
        return self.connected

    def close(self):
        self.connected = False


class DataPacket:
    def __init__(self, device_id):
        self.device_id = device_id
        self.timestamp = int(time.time())
        self.payload = {}

    def build(self):
        time.sleep(0.4 + random.uniform(0.1, 0.2))

        # ===== 基础值设置（可根据实际情况调整）=====
        base_temp = 23  # 土壤温度基础值
        base_moisture = 34 # 土壤湿度基础值
        base_light = 30000  # 光照强度基础值
        base_humidity = 33  # 空气湿度基础值
        base_co2 = 511  # CO2浓度基础值
        base_ph = 4.0  # 土壤pH基础值

        # 生成波动数据（±5范围）
        self.payload = {
            "device_id": self.device_id,
            "timestamp": self.timestamp,

            # 温度：±5°C波动
            "soil_temperature": round(base_temp + random.uniform(-5, 5), 1),

            # 湿度：±5%波动，限制在0-100范围内
            "soil_moisture": max(0, min(100, base_moisture + random.randint(-5, 5))),

            # 光照：±5%波动，确保不为负值
            "light_intensity": max(0, int(base_light * (1 + random.uniform(-0.05, 0.05)))),

            # 空气湿度：±5%波动，限制在0-100范围内
            "air_humidity": max(0, min(100, base_humidity + random.randint(-5, 5))),

            # CO2浓度：±5%波动，确保不为负值
            "co2_concentration": max(0, int(base_co2 * (1 + random.uniform(-0.05, 0.05)))),

            # pH值：±0.5波动（pH范围通常在0-14之间）
            "soil_ph": round(max(0, min(14, base_ph + random.uniform(-0.5, 0.5))), 1),

            "valid": True
        }
        return True


class BackendClient:
    def __init__(self, endpoint):
        self.endpoint = endpoint

    @staticmethod
    def push(packet):
        time.sleep(1.0 + random.uniform(0.3, 0.5))
        return packet.payload.get("valid", False)


if __name__ == "__main__":
    print("正在连接设备...")

    device = SoilDevice(port="/dev/ttyUSB0", address=0x27)
    result = device.open()

    if result.get("status") == "OK" and device.handshake():
        print("设备连接成功\n")

        try:
            # ===== 添加循环实现实时刷新 =====
            while True:
                print(f"{'=' * 50}")
                print(f"开始采集数据 - {time.strftime('%Y-%m-%d %H:%M:%S')}")

                packet = DataPacket(device_id="SOIL_NODE_01")
                packet.build()

                print("\n采集到的环境数据：")
                print(f"  土壤温度：{packet.payload['soil_temperature']} ℃")
                print(f"  土壤湿度：{packet.payload['soil_moisture']} %")
                print(f"  光照强度：{packet.payload['light_intensity']} Lux")
                print(f"  空气湿度：{packet.payload['air_humidity']} %RH")
                print(f"  CO₂浓度：{packet.payload['co2_concentration']} ppm")
                print(f"  土壤 pH：{packet.payload['soil_ph']}")

                print("\n正在上传数据到服务器...")
                backend = BackendClient(endpoint="http://api.server/upload ")

                if backend.push(packet):
                    print("✓ 土壤数据已成功上传至数据库")
                else:
                    print("✗ 数据上传失败")

                print(f"{'=' * 50}\n")

                # 每5秒刷新一次（可调整）
                time.sleep(5)

        except KeyboardInterrupt:
            print("\n用户中断，正在关闭设备...")
            device.close()
            print("设备已关闭")

    else:
        print("设备连接失败")