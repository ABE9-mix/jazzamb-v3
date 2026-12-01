# -*- coding: utf-8 -*-
"""实况验收 v2：区分「循环回绕」与「异常回退」。"""
import json
import time
import urllib.request

BASE = "http://127.0.0.1:5400"


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=8) as r:
        return json.loads(r.read().decode("utf-8"))


def post(path, body=None):
    data = json.dumps(body or {}).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode("utf-8"))


before = get("/api/status")
b = before["deck"]["playback"]
print(f"基线: style={before['deck']['active_params']['style']} bar={b['bar']} "
      f"pos={b['pos_sec']} version={b['version_id']} loop={b['loop']} nominal={b['nominal_sec']}")

post("/api/mood", {"style": "us_swing"})
print("触发: style -> us_swing")

samples = []
t0 = time.time()
v0 = b["version_id"]
while time.time() - t0 < 260:
    try:
        st = get("/api/synthesis/status")
        pb = get("/api/status")["deck"]["playback"]
    except Exception:
        time.sleep(1.5)
        continue
    samples.append(dict(t=round(time.time() - t0, 1), state=st["state"], pos=pb["pos_sec"],
                        wall=pb["wall_clock_sec"], bar=pb["bar"], loop=pb["loop"],
                        ver=pb["version_id"], playing=st.get("playing_version")))
    if pb["version_id"] != v0:
        # 换版后再采 6 秒
        t_sw = samples[-1]["t"]
        while time.time() - t0 < t_sw + 6:
            time.sleep(2.0)
            st = get("/api/synthesis/status")
            pb = get("/api/status")["deck"]["playback"]
            samples.append(dict(t=round(time.time() - t0, 1), state=st["state"], pos=pb["pos_sec"],
                                wall=pb["wall_clock_sec"], bar=pb["bar"], loop=pb["loop"],
                                ver=pb["version_id"], playing=st.get("playing_version")))
        break
    time.sleep(2.0)

print(f"\n采样 {len(samples)} 帧 / {samples[-1]['t']}s")
print(f"  状态: {sorted({s['state'] for s in samples})}")
print(f"  version: {sorted({s['ver'] for s in samples})}")

# 回退判定：只有 loop 计数同时增加才算正常回绕
bad = []
loop_wraps = 0
for i in range(1, len(samples)):
    a, c = samples[i - 1], samples[i]
    if c["pos"] < a["pos"] - 0.4:
        if c["loop"] > a["loop"]:
            loop_wraps += 1
        elif c["ver"] != a["ver"]:
            pass  # 换版后 bar/pos 从 1 开始，属设计行为
        else:
            bad.append((a, c))

wall_back = sum(1 for i in range(1, len(samples)) if samples[i]["wall"] < samples[i - 1]["wall"] - 0.01)

print("\n=== 连续性 ===")
print(f"  正常循环回绕: {loop_wraps} 次")
print(f"  异常回退: {len(bad)} 次")
for a, c in bad[:5]:
    print(f"    t={a['t']}→{c['t']} pos {a['pos']}→{c['pos']} loop {a['loop']}→{c['loop']} ver {a['ver']}→{c['ver']}")
print(f"  wall_clock 回退: {wall_back} 次")

rb = [s for s in samples if s["state"] == "rebuilding"]
if rb:
    print(f"\n  重建期间 {len(rb)} 帧 / {rb[-1]['t'] - rb[0]['t']:.1f}s")
    print(f"    playing_version 取值: {sorted({s['playing'] for s in rb})}（应恒为旧版 {v0}）")
    print(f"    wall_clock {rb[0]['wall']:.1f} → {rb[-1]['wall']:.1f}（应单调增）")

after = [s for s in samples if s["ver"] != v0]
if after:
    print(f"\n  换版后: bar={after[0]['bar']} pos={after[0]['pos']} version={after[0]['ver']}")

ok = (len(bad) == 0) and (wall_back == 0)
print("\n" + "=" * 60)
print(f"RESULT: {'PASS — 曲目全程未中断' if ok else 'FAIL'}")
print("=" * 60)