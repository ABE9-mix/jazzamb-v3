# -*- coding: utf-8 -*-
"""验证 Job Object 的 KILL_ON_JOB_CLOSE：杀掉管家 → 子进程必须一起消失。"""
import os
import subprocess
import sys
import time

ROOT = r"F:\Audio\jazzamb-v3"
sys.path.insert(0, ROOT)

import studio  # noqa: E402

PY = sys.executable

# 1) 起一个哑子进程（sleep 300），塞进 Job
job = studio._create_kill_on_close_job()
print("1) Job 句柄:", "OK" if job else "FAIL")
child = subprocess.Popen([PY, "-c", "import time; time.sleep(300)"])
ok = studio._assign_to_job(job, child.pid)
print("2) 子进程 PID:", child.pid, " 入 Job:", "OK" if ok else "FAIL")
time.sleep(0.5)
print("3) 子进程活着:", subprocess.run(
    ["powershell", "-NoProfile", "-Command",
     f"if(Get-Process -Id {child.pid} -ErrorAction SilentlyContinue){{'yes'}}else{{'no'}}"],
    capture_output=True, text=True).stdout.strip())

# 2) 模拟「管家被硬杀」：关掉 Job 句柄（等价于进程死亡时系统自动关句柄）
import ctypes
from ctypes import wintypes
ctypes.WinDLL("kernel32").CloseHandle(wintypes.HANDLE(job))
print("4) 已关闭 Job 句柄（等价于管家退出）")

# 3) 等系统清理，确认子进程没了
deadline = time.time() + 6
alive = True
while time.time() < deadline:
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"if(Get-Process -Id {child.pid} -ErrorAction SilentlyContinue){{'yes'}}else{{'no'}}"],
        capture_output=True, text=True).stdout.strip()
    if r == "no":
        alive = False
        break
    time.sleep(0.4)
print("5) 子进程是否仍存活:", alive)
print()
print("RESULT:", "PASS — 管家退出即杀光子进程" if not alive else "FAIL — 子进程活下来了")
raise SystemExit(0 if not alive else 1)
