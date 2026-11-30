# -*- coding: utf-8 -*-
"""独立验证运动特征提取与参数映射。"""
import math
import sys

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.engine.motion_features import extract_features, features_to_params


def gen(freq, amp, sec=3.0, hz=33):
    n = int(sec * hz)
    out = []
    for i in range(n):
        t = i / hz
        out.append((t, amp * math.sin(2 * math.pi * freq * t),
                    amp * math.cos(2 * math.pi * freq * t) * 0.6))
    return out


print("=" * 88)
print("运动轨迹特征提取验证（三种截然不同的运动）")
print("=" * 88)
rows = []
for name, f, a in (("slow", 0.4, 0.8), ("medium", 2.5, 0.5), ("fast", 7.0, 0.15)):
    ft = extract_features(gen(f, a))
    pm = features_to_params(ft)
    rows.append((name, ft, pm))
    print(f"\n[{name}] 输入 {f}Hz amp={a}")
    print(f"  vigor={ft.vigor:.3f}  frequency={ft.frequency:.2f}Hz  "
          f"regularity={ft.regularity:.2f}  jerk={ft.jerk:.3f}  coverage={ft.coverage:.3f}")
    print(f"  -> subdivision={pm.get('subdivision')}  articulation={pm.get('articulation')}")
    print(f"  -> density={pm['density']:.3f}  tension={pm['tension']:.3f}")

print("\n" + "=" * 88)
print("差异检查（三种运动必须产生不同参数组合）")
print("=" * 88)
subs = {pm.get("subdivision") for _, _, pm in rows}
arts = {pm.get("articulation") for _, _, pm in rows}
freqs = [ft.frequency for _, ft, _ in rows]
ok = True
if len(subs) < 2:
    print(f"  [FAIL] subdivision 只有 {subs}"); ok = False
else:
    print(f"  [PASS] subdivision 有差异: {subs}")
if len(arts) < 2:
    print(f"  [FAIL] articulation 全相同: {arts}"); ok = False
else:
    print(f"  [PASS] articulation 有差异: {arts}")
if not (freqs[0] < freqs[1] < freqs[2]):
    print(f"  [FAIL] 频率未递增: {freqs}"); ok = False
else:
    print(f"  [PASS] 频率递增: {[round(f,2) for f in freqs]}")
jerk_slow = rows[0][1].jerk
jerk_fast = rows[2][1].jerk
if jerk_fast <= jerk_slow:
    print(f"  [FAIL] 快速抖动 jerk 未增大: {jerk_slow:.3f} -> {jerk_fast:.3f}"); ok = False
else:
    print(f"  [PASS] 快速抖动 jerk 更大: {jerk_slow:.3f} -> {jerk_fast:.3f}")

print("\n" + "=" * 88)
print(f"RESULT: {'ALL PASS' if ok else 'FAIL'}")
print("=" * 88)
raise SystemExit(0 if ok else 1)
