# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\jazzamb\engine\motif_bank.py"
s = io.open(p, encoding="utf-8").read()
old = """      # 保证首项为 0（相对第一个音的起点）
      if rhythm:
          base = rhythm[0]
          rhythm = tuple(round(x - base, 4) for x in rhythm)"""
new = """      # 保证首项为 0（相对第一个音的起点）
      if rhythm:
          base = rhythm[0]
          rhythm = tuple(round(x - base, 4) for x in rhythm)
          # 归一化到 1 小节（4 拍）内：用户按键的绝对时间间隔可能很大
          span = max(rhythm) if rhythm else 0.0
          if span > 4.0:
              rhythm = tuple(round(x * 4.0 / span, 4) for x in rhythm)
          # 量化到 16 分音符网格
          rhythm = tuple(round(round(x * 4.0) / 4.0, 4) for x in rhythm)"""
assert old in s, "rhythm block not found"
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("rhythm normalization added")
