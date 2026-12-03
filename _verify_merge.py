# -*- coding: utf-8 -*-
"""合并后全站验证。"""
import time

import requests

BASE = "http://127.0.0.1:8002"
s = requests.Session()

for _ in range(40):
    try:
        r = s.get(BASE + "/myApp/login/", timeout=10)
        if r.status_code == 200:
            break
    except Exception:
        pass
    time.sleep(2)

r = s.get(BASE + "/myApp/login/", timeout=60)
print("登录页 HTTP", r.status_code, "len", len(r.text))

r = s.post(BASE + "/myApp/login/", data={"username": "userOne", "password": "123456"},
           timeout=60, allow_redirects=True)
print("登录 HTTP", r.status_code)

pages = ["/myApp/home/", "/myApp/table/", "/myApp/predict/", "/myApp/marketAnalysis/",
         "/myApp/wordCloud/", "/myApp/proChart/", "/myApp/comChart/", "/myApp/actChart/",
         "/myApp/dashboard/", "/myApp/mapChart/", "/myApp/realtime/",
         "/myApp/volumeForecast/", "/myApp/chat/"]
for p in pages:
    t0 = time.time()
    try:
        rr = s.get(BASE + p, timeout=300)
        flag = "" if rr.status_code == 200 else "  <== 异常"
        print("  %-26s HTTP %d %6.1fs len=%-7d%s"
              % (p, rr.status_code, time.time() - t0, len(rr.text), flag))
    except Exception as exc:
        print("  %-26s 失败 %s" % (p, str(exc)[:60]))
