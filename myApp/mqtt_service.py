"""
MQTT数据接收服务
用于接收STM32设备发送的土壤pH和湿度数据
"""
import json
import threading
import time
import logging
import os
import sys

# 检查paho-mqtt是否已安装
try:
    import paho.mqtt.client as mqtt
except ImportError:
    # 不调用 sys.exit(1)，而是抛出 ImportError，让调用者决定如何处理
    # 这样可以避免阻止 Django 启动
    print("=" * 60)
    print("警告：未安装paho-mqtt库！MQTT功能将不可用。")
    print("请运行: pip install paho-mqtt")
    print("=" * 60)
    raise ImportError("paho-mqtt library is not installed. Please run: pip install paho-mqtt")

# 配置日志
logger = logging.getLogger(__name__)

# 静默控制：若 MQTT_SILENT=1，则关闭本模块的 print 输出（保留日志 logger）
SILENT = os.getenv("MQTT_SILENT", "0") == "1"
if SILENT:
    print = lambda *args, **kwargs: None  # noqa: E305

# 全局变量存储最新数据
latest_soil_data = {
    'humidity': None,    # 土壤湿度 (sensor4) - 保留用于兼容
    'air_humidity': None, # 空气湿度 (sensor2)
    'ph': None,          # 土壤pH值 (sensor6)
    'temperature': None, # 温度 (sensor1)
    'co2': None,         # CO2 (sensor5)
    'switches': {},      # 继电器状态 {switch1..switch6}
    'timestamp': None,   # 数据接收时间
    'last_update': None  # 最后更新时间（用于判断数据是否过期）
}

# 最近一次收到的本设备数据主题（固件每次上电随机生成 subXXXXXX）
latest_device_data_topic = None

# MQTT连接状态
mqtt_client = None
mqtt_connected = False
mqtt_thread = None
mqtt_started = False  # 防止 Django autoreload 触发的重复启动

# 消息统计（用于调试）
message_stats = {
    'total_received': 0,      # 总共收到的消息数
    'processed': 0,            # 成功处理的消息数
    'filtered': 0,             # 被过滤的消息数
    'json_error': 0,           # JSON解析错误数
    'last_message_time': None, # 最后一条消息的时间
    'last_message_topic': None # 最后一条消息的主题
}

# MQTT配置（从STM32代码中获取，如需覆盖可用环境变量）
MQTT_BROKER = os.getenv("MQTT_BROKER", "47.109.89.8")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPIC = "#"
MQTT_KEEPALIVE = 60

# 允许接收的硬件主题：sub131562 为固件固定主题（FIXED_TOPIC_SUFFIX）
# sub866767 为尚未烧录新固件时板子当前随机出的主题，烧录后可删掉
ALLOWED_TOPICS = set(
    t.strip()
    for t in os.getenv("MQTT_ALLOWED_TOPICS", "sub131562,sub866767").split(",")
    if t.strip()
)


def is_allowed_topic(topic):
    """判断是否为本项目硬件主题（精确匹配）。"""
    if not ALLOWED_TOPICS or "*" in ALLOWED_TOPICS:
        return True
    return topic in ALLOWED_TOPICS

# 可选：如果需要认证，在这里配置（先尝试匿名连接）
MQTT_USERNAME = None  # 如果需要认证，设置用户名
MQTT_PASSWORD = None  # 如果需要认证，设置密码


def on_connect(client, userdata, flags, rc):
    """MQTT连接回调函数"""
    global mqtt_connected
    if rc == 0:
        mqtt_connected = True
        logger.info(f"MQTT连接成功！返回码: {rc}")
        # 仅使用 ASCII 字符，避免在 GBK 控制台下出现编码问题
        print(f"[MQTT] OK 连接成功！Broker: {MQTT_BROKER}:{MQTT_PORT}", flush=True)
        # 订阅主题（硬件主题为单层，如 subXXXXXX；部分 broker 拒绝“#”，再补订“+”做兜底）
        try:
            subs = [("#", 0), ("+", 0)]
            for topic, qos in subs:
                result, mid = client.subscribe(topic, qos=qos)
                logger.info(f"已订阅: {topic}, 结果码: {result}, 消息ID: {mid}")
        except Exception as e:
            logger.error(f"订阅主题失败: {e}")
            import traceback
            logger.error(traceback.format_exc())
    else:
        mqtt_connected = False
        logger.error(f"MQTT连接失败！返回码: {rc}")
        print(f"[MQTT] ✗ 连接失败！返回码: {rc}", flush=True)
        if rc == 5:
            logger.error("认证失败，可能需要用户名和密码")
            print(f"[MQTT] ✗ 认证失败，可能需要用户名和密码", flush=True)


def on_disconnect(client, userdata, rc):
    """MQTT断开连接回调"""
    global mqtt_connected
    mqtt_connected = False
    if rc != 0:
        # MQTT返回码说明：
        # 0 = 正常断开
        # 1-5 = 协议错误
        # 6-7 = 网络错误
        rc_messages = {
            1: "协议版本不正确",
            2: "客户端标识符无效",
            3: "服务器不可用",
            4: "用户名或密码错误",
            5: "未授权",
            6: "网络错误",
            7: "网络超时或连接失败"
        }
        rc_msg = rc_messages.get(rc, f"未知错误({rc})")
        logger.warning(f"MQTT意外断开连接，返回码: {rc} ({rc_msg})")
        print(f"[MQTT] [ERROR] 断开连接: 返回码 {rc} ({rc_msg})", flush=True)
        # 自动重连会在后台线程中处理
    else:
        logger.info("MQTT正常断开连接")
        print(f"[MQTT] [OK] 正常断开连接", flush=True)


def on_message(client, userdata, msg):
    """接收MQTT消息回调函数"""
    global message_stats
    message_stats['total_received'] += 1
    message_stats['last_message_time'] = time.time()
    message_stats['last_message_topic'] = msg.topic
    
    try:
        # 解码消息
        try:
            payload = msg.payload.decode('utf-8')
        except Exception as decode_error:
            payload = str(msg.payload)
            logger.warning(f"消息解码失败，使用原始数据: {decode_error}")

        # 主题过滤：优先匹配固件固定主题，同时兼容固件上电随机生成的本设备主题
        if not is_allowed_topic(msg.topic):
            is_device_topic = False
            if msg.topic.startswith("sub"):
                try:
                    probe = json.loads(payload)
                    # 本设备数据包含 switch1..6 和 threshold1..7，可与其他设备区分
                    if isinstance(probe, dict) and "switch1" in probe and "threshold1" in probe:
                        is_device_topic = True
                except Exception:
                    pass
            if not is_device_topic:
                message_stats['filtered'] += 1
                logger.warning(f"忽略非硬件主题: {msg.topic}")
                print(f"[MQTT消息] [WARNING] 忽略非硬件主题: {msg.topic}", flush=True)
                return
            logger.info(f"[OK] 识别到本设备随机主题: {msg.topic}")

        # 记录所有收到的消息（用于调试）- 使用INFO级别确保能看到
        logger.info(f"【收到MQTT消息】主题: {msg.topic}, 数据长度: {len(msg.payload)}字节")
        # 同时打印到控制台，确保能看到
        print(f"\n{'='*60}", flush=True)
        print(f"[MQTT消息] [OK] 收到消息 #{message_stats['total_received']} - 主题: {msg.topic}, 数据长度: {len(msg.payload)}字节", flush=True)
        print(f"[MQTT消息] 消息内容: {payload[:200]}...", flush=True)
        
        logger.info(f"【消息内容】{payload[:500]}...")  # 显示前500字符用于调试
        
        # 尝试处理所有可能的主题格式
        # STM32发布的主题格式是 "sub" + 6位数字，但我们也尝试处理其他格式
        topic_lower = msg.topic.lower()
        
        # 检查是否是STM32发布的主题（sub开头，或者包含sensor数据）
        # 先检查payload中是否包含sensor数据（更宽松的匹配）
        has_sensor_data = (
            "sensor2" in payload or  # 空气湿度
            "sensor4" in payload or  # 土壤湿度
            "sensor6" in payload or  # 土壤pH值
            ("sensor" in payload.lower() and ("soil" in payload.lower() or "ph" in payload.lower() or "humidity" in payload.lower()))
        )
        
        # 检查是否是JSON格式且包含传感器数据
        is_json_with_sensors = False
        try:
            test_data = json.loads(payload)
            if isinstance(test_data, dict):
                # 检查是否包含sensor字段
                sensor_keys = [k for k in test_data.keys() if 'sensor' in k.lower()]
                if len(sensor_keys) > 0:
                    is_json_with_sensors = True
                    logger.info(f"[OK] 检测到JSON格式的传感器数据，包含字段: {sensor_keys[:5]}")
        except:
            pass
        
        is_stm32_topic = (
            msg.topic.startswith("sub") or 
            has_sensor_data or
            is_json_with_sensors
        )
        
        if not is_stm32_topic:
            message_stats['filtered'] += 1
            logger.info(f"[WARNING] 忽略非STM32主题: {msg.topic} (内容: {payload[:200]}...)")
            print(f"[MQTT消息] [WARNING] 消息被过滤 (#{message_stats['filtered']}) - 原因: 主题不匹配或未包含sensor数据", flush=True)
            print(f"[MQTT消息]   主题: {msg.topic}", flush=True)
            print(f"[MQTT消息]   内容预览: {payload[:100]}...", flush=True)
            print(f"[MQTT消息]   检查结果: has_sensor_data={has_sensor_data}, is_json_with_sensors={is_json_with_sensors}, topic_starts_with_sub={msg.topic.startswith('sub')}", flush=True)
            return
        
        # 如果主题不是sub开头，但包含sensor数据，也处理
        if not msg.topic.startswith("sub") and (has_sensor_data or is_json_with_sensors):
            logger.info(f"[WARNING] 主题不是'sub'开头，但包含传感器数据，尝试处理: {msg.topic}")
        
        logger.info(f"[OK] 处理STM32数据 - 主题: {msg.topic}, 数据长度: {len(payload)}字符")
        print(f"[MQTT消息] [OK] 开始处理数据...", flush=True)
        
        # 解析JSON数据
        try:
            data = json.loads(payload)
            print(f"[MQTT消息] [OK] JSON解析成功，字段: {list(data.keys())}", flush=True)
        except json.JSONDecodeError as json_err:
            logger.error(f"JSON解析失败: {json_err}, 原始数据: {payload[:200]}")
            print(f"[MQTT消息] [ERROR] JSON解析失败: {json_err}", flush=True)
            print(f"[MQTT消息]   原始数据: {payload[:200]}...", flush=True)
            raise
        
        # 提取土壤数据
        global latest_soil_data, latest_device_data_topic
        latest_device_data_topic = msg.topic
        soil_humidity = data.get('sensor4')   # 土壤湿度
        air_humidity = data.get('sensor2')    # 空气湿度
        ph = data.get('sensor6')              # 土壤pH值
        temperature = data.get('sensor1')     # 温度
        co2 = data.get('sensor5')             # CO2
        
        print(f"[MQTT消息] 提取的数据:", flush=True)
        print(f"[MQTT消息]   sensor1 (温度): {temperature}", flush=True)
        print(f"[MQTT消息]   sensor2 (空气湿度): {air_humidity}", flush=True)
        print(f"[MQTT消息]   sensor4 (土壤湿度): {soil_humidity}", flush=True)
        print(f"[MQTT消息]   sensor5 (CO2): {co2}", flush=True)
        print(f"[MQTT消息]   sensor6 (土壤pH值): {ph}", flush=True)
        
        # 更新数据（只有当数据有效时才更新，0也是有效值）
        # 使用 is not None 检查，因为0是有效值
        if air_humidity is not None:
            try:
                air_humidity = float(air_humidity)
                latest_soil_data['air_humidity'] = air_humidity
            except (ValueError, TypeError):
                logger.warning(f"空气湿度值无效: {air_humidity}")

        if temperature is not None:
            try:
                temperature = float(temperature)
                latest_soil_data['temperature'] = temperature
            except (ValueError, TypeError):
                logger.warning(f"温度值无效: {temperature}")
        
        if soil_humidity is not None:
            try:
                soil_humidity = float(soil_humidity)
                latest_soil_data['humidity'] = soil_humidity  # 保留用于兼容
            except (ValueError, TypeError):
                logger.warning(f"土壤湿度值无效: {soil_humidity}")
        
        if ph is not None:
            try:
                ph = float(ph)
                latest_soil_data['ph'] = ph
            except (ValueError, TypeError):
                logger.warning(f"pH值无效: {ph}")

        if co2 is not None:
            try:
                co2 = float(co2)
                latest_soil_data['co2'] = co2
            except (ValueError, TypeError):
                logger.warning(f"CO2值无效: {co2}")
        
        latest_soil_data['timestamp'] = time.time()
        latest_soil_data['last_update'] = time.strftime('%Y-%m-%d %H:%M:%S')

        # 解析继电器状态（switch1..switch6），供控制页显示真实执行结果
        switches = {}
        for index in range(1, 7):
            key = 'switch%d' % index
            value = data.get(key)
            if value is not None:
                try:
                    switches[key] = int(value)
                except (ValueError, TypeError):
                    pass
        if switches:
            latest_soil_data['switches'] = switches
        
        # 同时将数据写入Django缓存（跨进程共享）
        try:
            from django.core.cache import cache
            # 使用latest_soil_data中的值（已经转换为float）
            cached_air_humidity = latest_soil_data.get('air_humidity')
            cached_ph = latest_soil_data.get('ph')
            cached_soil_humidity = latest_soil_data.get('humidity')
            cached_temperature = latest_soil_data.get('temperature')
            cached_co2 = latest_soil_data.get('co2')
            
            if cached_air_humidity is not None:
                cache.set('air_humidity', cached_air_humidity, 300)  # 缓存5分钟
            if cached_soil_humidity is not None:
                cache.set('soil_humidity', cached_soil_humidity, 300)  # 保留用于兼容
            if cached_ph is not None:
                cache.set('soil_ph', cached_ph, 300)
            if cached_temperature is not None:
                cache.set('soil_temperature', cached_temperature, 300)
            if cached_co2 is not None:
                cache.set('soil_co2', cached_co2, 300)
            cache.set('soil_timestamp', latest_soil_data['timestamp'], 300)
            cache.set('soil_last_update', latest_soil_data['last_update'], 300)
            message_stats['processed'] += 1
            logger.info(f"[OK] 数据已写入缓存 - 空气湿度: {cached_air_humidity}, pH: {cached_ph}")
            print(f"[MQTT消息] [OK] 数据已更新 (#{message_stats['processed']}) - 空气湿度: {cached_air_humidity}, pH: {cached_ph}", flush=True)
        except Exception as cache_error:
            logger.warning(f"缓存写入失败（不影响模块变量）: {cache_error}")
            print(f"[MQTT消息] [ERROR] 缓存写入失败: {cache_error}", flush=True)
        
        logger.info(f"更新土壤数据 - 空气湿度: {latest_soil_data.get('air_humidity')}, pH: {latest_soil_data.get('ph')}")
        
    except json.JSONDecodeError as e:
        message_stats['json_error'] += 1
        logger.error(f"JSON解析失败: {e}, 原始数据: {msg.payload}")
        print(f"[MQTT消息] ✗ JSON解析失败 (#{message_stats['json_error']}): {e}", flush=True)
        print(f"[MQTT消息]   原始数据: {msg.payload[:200] if len(str(msg.payload)) > 200 else msg.payload}", flush=True)
    except Exception as e:
        logger.error(f"处理MQTT消息时出错: {e}")
        import traceback
        logger.error(traceback.format_exc())
        print(f"[MQTT消息] ✗ 处理消息时出错: {e}", flush=True)
        print(f"[MQTT消息]   错误详情: {traceback.format_exc()}", flush=True)
    finally:
        print(f"{'='*60}\n", flush=True)


def on_subscribe(client, userdata, mid, granted_qos):
    """订阅成功回调"""
    logger.info(f"订阅成功，消息ID: {mid}, QoS: {granted_qos}")


def start_mqtt_client():
    """启动MQTT客户端（在后台线程运行，支持自动重连）"""
    global mqtt_client, mqtt_thread, mqtt_connected, mqtt_started

    # 如果已经启动过且处于连接中/已连接，则直接返回
    if mqtt_thread is not None and mqtt_thread.is_alive():
        logger.info("MQTT 后台线程已在运行，跳过重复启动")
        return
    if mqtt_started and mqtt_client is not None:
        try:
            if mqtt_client.is_connected() or mqtt_connected:
                logger.info("MQTT客户端已启动，跳过重复启动")
                return
        except Exception:
            # 状态检查失败时允许继续重启
            pass
    
    # 如果已经启动且已连接，检查是否真的连接
    if mqtt_client is not None:
        try:
            if mqtt_client.is_connected():
                logger.info("MQTT客户端已在运行且已连接")
                return
            else:
                logger.warning("MQTT客户端存在但未连接，重新启动...")
                try:
                    mqtt_client.loop_stop()
                    mqtt_client.disconnect()
                except:
                    pass
                mqtt_client = None
        except:
            logger.warning("MQTT客户端状态检查失败，重新启动...")
            mqtt_client = None
    
    def connect_with_retry():
        """带重试的连接函数"""
        global mqtt_client, mqtt_connected
        max_retries = 5
        retry_delay = 5  # 秒
        
        for attempt in range(max_retries):
            try:
                # 如果已有客户端，先清理
                if mqtt_client is not None:
                    try:
                        mqtt_client.loop_stop()
                        mqtt_client.disconnect()
                    except:
                        pass
                    mqtt_client = None
                
                # 创建MQTT客户端
                client_id = f"django_soil_monitor_{int(time.time())}"
                mqtt_client = mqtt.Client(client_id=client_id)
                
                # 设置回调函数
                mqtt_client.on_connect = on_connect
                mqtt_client.on_disconnect = on_disconnect
                mqtt_client.on_message = on_message
                mqtt_client.on_subscribe = on_subscribe
                
                # 如果需要认证，设置用户名和密码
                if MQTT_USERNAME and MQTT_PASSWORD:
                    mqtt_client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
                    logger.info("使用用户名密码认证")
                else:
                    logger.info("尝试匿名连接")
                
                # 连接到MQTT Broker
                logger.info(f"正在连接到MQTT Broker: {MQTT_BROKER}:{MQTT_PORT} (尝试 {attempt + 1}/{max_retries})")
                try:
                    # 设置连接超时时间（秒）
                    mqtt_client.connect(MQTT_BROKER, MQTT_PORT, MQTT_KEEPALIVE)
                    
                    # 在后台线程运行
                    mqtt_client.loop_start()
                    logger.info("MQTT客户端已启动（后台线程）")
                    
                    # 等待连接建立（增加等待时间）
                    time.sleep(5)
                except Exception as conn_error:
                    logger.error(f"连接异常: {conn_error}")
                    raise
                
                if mqtt_connected:
                    logger.info("[OK] MQTT连接成功！")
                    return True
                else:
                    logger.warning(f"连接失败，{retry_delay}秒后重试...")
                    if attempt < max_retries - 1:
                        time.sleep(retry_delay)
                    
            except Exception as e:
                logger.error(f"连接尝试 {attempt + 1} 失败: {e}")
                if attempt < max_retries - 1:
                    logger.info(f"{retry_delay}秒后重试...")
                    time.sleep(retry_delay)
                else:
                    logger.error("达到最大重试次数，MQTT连接失败。请检查：")
                    logger.error("1. 网络连接是否正常")
                    logger.error("2. MQTT Broker地址是否正确: " + MQTT_BROKER)
                    logger.error("3. 是否需要认证（如需认证，请在mqtt_service.py中设置MQTT_USERNAME和MQTT_PASSWORD）")
        
        return False
    
    # 在后台线程中执行连接
    def background_connect():
        connect_with_retry()
        # 如果连接失败，定期尝试重连
        reconnect_interval = 10  # 每10秒尝试一次重连（网络错误时更频繁重试）
        while True:
            time.sleep(reconnect_interval)
            # 检查连接状态
            if mqtt_client is not None:
                try:
                    if not mqtt_client.is_connected():
                        logger.info("检测到MQTT连接断开，尝试重新连接...")
                        print(f"[MQTT] 检测到连接断开，尝试重新连接...", flush=True)
                        connect_with_retry()
                    else:
                        # 连接正常，延长检查间隔
                        reconnect_interval = 30
                except:
                    logger.warning("检查MQTT连接状态时出错，尝试重新连接...")
                    connect_with_retry()
            else:
                logger.info("MQTT客户端不存在，尝试重新连接...")
                connect_with_retry()
                reconnect_interval = 10  # 连接失败时使用较短的间隔
    
    mqtt_thread = threading.Thread(target=background_connect, daemon=True)
    mqtt_thread.start()
    mqtt_started = True
    logger.info("MQTT连接线程已启动")


def stop_mqtt_client():
    """停止MQTT客户端"""
    global mqtt_client, mqtt_connected
    
    if mqtt_client is not None:
        try:
            mqtt_client.loop_stop()
            mqtt_client.disconnect()
            mqtt_connected = False
            logger.info("MQTT客户端已停止")
        except Exception as e:
            logger.error(f"停止MQTT客户端时出错: {e}")
        finally:
            mqtt_client = None


def get_latest_soil_data():
    """获取最新的土壤数据"""
    global latest_soil_data
    
    def build_status(timestamp):
        """若最近120秒内有数据，则视为已连接（即便瞬时掉线）。"""
        if timestamp:
            delta = time.time() - timestamp
            if delta <= 120:
                return 'connected'
            if delta <= 300:
                return 'expired'
        return 'disconnected'

    # 首先尝试从缓存读取（跨进程共享）
    try:
        from django.core.cache import cache
        cache_humidity = cache.get('soil_humidity')
        cache_air_humidity = cache.get('air_humidity')
        cache_ph = cache.get('soil_ph')
        cache_temperature = cache.get('soil_temperature')
        cache_co2 = cache.get('soil_co2')
        cache_timestamp = cache.get('soil_timestamp')
        cache_last_update = cache.get('soil_last_update')
        
        # 如果缓存中有数据，使用缓存数据
        if cache_air_humidity is not None or cache_ph is not None or cache_humidity is not None or cache_temperature is not None or cache_co2 is not None:
            # 同步更新模块变量
            latest_soil_data['humidity'] = cache_humidity
            latest_soil_data['air_humidity'] = cache_air_humidity
            latest_soil_data['ph'] = cache_ph
            latest_soil_data['temperature'] = cache_temperature
            latest_soil_data['co2'] = cache_co2
            latest_soil_data['timestamp'] = cache_timestamp
            latest_soil_data['last_update'] = cache_last_update
            
            status = build_status(cache_timestamp)
            return {
                'humidity': cache_humidity,
                'air_humidity': cache_air_humidity,
                'ph': cache_ph,
                'temperature': cache_temperature,
                'co2': cache_co2,
                'switches': latest_soil_data.get('switches', {}),
                'timestamp': cache_timestamp,
                'last_update': cache_last_update,
                'status': status if status != 'connected' else 'connected'
            }
    except Exception as e:
        logger.error(f"从缓存读取数据失败: {e}")
    
    # 如果缓存中没有数据，使用模块变量
    # 检查数据是否过期（超过5分钟未更新则认为过期）
    status = build_status(latest_soil_data.get('timestamp'))
    if status == 'expired':
        logger.warning("土壤数据已过期（超过5分钟未更新）")
        return {
            'humidity': None,
            'air_humidity': None,
            'ph': None,
            'temperature': None,
            'co2': None,
            'timestamp': None,
            'last_update': None,
            'status': 'expired'
        }
    
    return {
        'humidity': latest_soil_data.get('humidity'),
        'air_humidity': latest_soil_data.get('air_humidity'),
        'ph': latest_soil_data.get('ph'),
        'temperature': latest_soil_data.get('temperature'),
        'co2': latest_soil_data.get('co2'),
        'switches': latest_soil_data.get('switches', {}),
        'timestamp': latest_soil_data.get('timestamp'),
        'last_update': latest_soil_data.get('last_update'),
        'status': status if status != 'connected' else 'connected'
    }


def get_mqtt_status():
    """获取MQTT连接状态"""
    return {
        'connected': mqtt_connected,
        'broker': MQTT_BROKER,
        'port': MQTT_PORT,
        'topic': MQTT_TOPIC
    }


def get_message_stats():
    """获取消息统计信息"""
    global message_stats
    stats = message_stats.copy()
    
    # 计算最后一条消息的时间差
    if stats['last_message_time']:
        time_diff = time.time() - stats['last_message_time']
        stats['seconds_since_last_message'] = round(time_diff, 1)
    else:
        stats['seconds_since_last_message'] = None
    
    return stats

