# 摄像头校时守护：每 3 分钟调用一次 ONVIF 校时脚本，覆盖摄像头断电重启后的时钟漂移
import os
import subprocess
import time

BASE = os.path.dirname(os.path.abspath(__file__))
PS1 = os.path.join(BASE, "sync_camera_time.ps1")
CREATE_NO_WINDOW = 0x08000000

while True:
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", PS1],
            creationflags=CREATE_NO_WINDOW,
            timeout=120,
        )
    except Exception:
        pass
    time.sleep(180)
