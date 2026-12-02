# -*- coding: utf-8 -*-
"""频谱动态范围：加逐帧 AGC + gamma，让条高有起伏而不是一整块。"""
import io

p = r"F:\Audio\jazzamb-v3\jazzamb\output\spectrum.py"
s = io.open(p, encoding="utf-8").read()

# 1) 常量
s = s.replace(
    "ATTACK = 0.55\nRELEASE = 0.12",
    "ATTACK = 0.55\nRELEASE = 0.12\n# 视觉动态范围：先按慢速 AGC 归一，再做 gamma 扩张（否则弱频段也被抬到 0.7，看起来像色块）\nAGC_RELEASE = 0.995\nAGC_FLOOR = 0.015\nGAMMA = 1.7",
    1,
)

# 2) __init__ 加 AGC 状态
s = s.replace(
    "        self._silence = False",
    "        self._silence = False\n        self._agc = 0.05",
    1,
)

# 3) _analyse 里在写入 _values 前做 AGC + gamma
old = """        # 快起慢落
        prev = self._values"""
new = """        # 逐帧 AGC：跟踪本帧最强频段，慢速回落，保证弱信号也有起伏
        frame_peak = float(np.max(out)) if out.size else 0.0
        self._agc = max(frame_peak, self._agc * AGC_RELEASE, AGC_FLOOR)
        if self._agc > 1e-6:
            out = np.clip(out / self._agc, 0.0, 1.0)
        out = np.power(out, GAMMA).astype(np.float32)

        # 快起慢落
        prev = self._values"""
assert old in s
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("AGC + gamma added")
