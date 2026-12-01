# -*- coding: utf-8 -*-
"""端到端验证：.env=localhost（模拟被覆盖），仅靠环境变量 MYSQL_HOST=192.168.88.1 启动。"""
import time

import paramiko
import requests

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("192.168.88.101", 22, "root", "123456", timeout=15)

sftp = c.open_sftp()
with sftp.open("/home/hadoop/zy/zhiyunzhinong/.env", "w") as f:
    f.write("""DJANGO_SECRET_KEY=remote-dev-only
MYSQL_DATABASE=noveldata
MYSQL_USER=root
MYSQL_PASSWORD=217291
MYSQL_HOST=localhost
MYSQL_PORT=3306
BIGDATA_DB_HOST=192.168.88.101
BIGDATA_DB_PORT=3306
BIGDATA_DB_USER=root
BIGDATA_DB_PASSWORD=root
BIGDATA_DB_NAME=bigdata
SERVING_BACKEND=mysql
""")
sftp.close()
print("已把远端 .env 的 MYSQL_HOST 改回 localhost（模拟 PyCharm 覆盖）\n")

cmd = ("cd /home/hadoop/zy/zhiyunzhinong && "
       "DJANGO_SETTINGS_MODULE=system.settings PYTHONUNBUFFERED=1 MYSQL_HOST=192.168.88.1 "
       "(nohup /home/hadoop/venv_zyn/bin/python manage.py runserver 0.0.0.0:8002 "
       ">/tmp/d.log 2>&1 </dev/null &) ; sleep 1; echo ok")
c.exec_command(cmd, timeout=30)
time.sleep(10)

base = "http://192.168.88.101:8002"
s = requests.Session()
ok = False
for _ in range(6):
    try:
        r = s.get(base + "/myApp/login/", timeout=8)
        print("登录页:", r.status_code, "len", len(r.text))
        ok = True
        break
    except Exception:
        time.sleep(3)

if ok:
    r = s.post(base + "/myApp/login/", data={"username": "userOne", "password": "123456"},
               timeout=60, allow_redirects=True)
    print("登录提交:", r.status_code)
    for path in ("/myApp/home/", "/myApp/table/", "/myApp/volumeForecast/"):
        try:
            r2 = s.get(base + path, timeout=180)
            print("  %-24s HTTP %d  len=%d" % (path, r2.status_code, len(r2.text)))
        except Exception as exc:
            print("  %-24s 失败: %s" % (path, str(exc)[:60]))
else:
    _, o, _ = c.exec_command("tail -12 /tmp/d.log", timeout=20)
    print("启动失败日志:\n" + o.read().decode("utf-8", "replace")[-700:])

c.exec_command("pkill -f 'runserver 0.0.0.0:8002'", timeout=20)
print("\n已关闭测试服务；远端 .env 保持 localhost（验证环境变量优先级用）")
c.close()
