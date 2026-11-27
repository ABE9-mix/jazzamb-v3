# -*- coding: utf-8 -*-
"""Gate 3 长跑：连续运行 30 分钟，每 30 秒采样内存/切换/错误。"""
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = r"F:\Audio\jazzamb-v3"
PY = sys.executable
OUT_JSON = os.path.join(ROOT, "data", "segments", "longrun.json")
OUT_LOG = os.path.join(ROOT, "data", "segments", "longrun_serve.log")

log = open(OUT_LOG, "w", encoding="utf-8")
proc = subprocess.Popen([PY, "serve.py"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)


def status():
    try:
        with urllib.request.urlopen("http://127.0.0.1:5400/api/status", timeout=5) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def rss_mb():
    try:
        import psutil
        return round(psutil.Process(proc.pid).memory_info().rss / 1024 / 1024, 1)
    except Exception:
        return None


time.sleep(22)
samples = []
t0 = time.time()
print("long run start", flush=True)
for i in range(60):                     # 60 × 30s = 30 分钟
    s = status()
    deck = s.get("deck", {}) or {}
    raw = (deck.get("engine", {}) or {}).get("raw", {}) or {}
    samples.append(dict(
        t=round(time.time() - t0),
        running=s.get("running"),
        active=deck.get("active"),
        switch_count=raw.get("switch_count"),
        callback_error=raw.get("last_callback_error"),
        rss_mb=rss_mb(),
    ))
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(samples, f, ensure_ascii=False, indent=2)
    print(samples[-1], flush=True)
    time.sleep(30)

proc.terminate()
print("LONG_RUN_DONE", flush=True)
