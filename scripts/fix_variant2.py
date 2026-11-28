# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\jazzamb\engine\harmony.py"
s = io.open(p, encoding="utf-8").read()
old = '''    v = int(variant) % 3
    if v == 0:
        return list(base)
    if v == 1:
        rot = base[1:] + [base[0] + 12]
        out = sorted(rot)
    else:
        out = sorted([base[0] - 12, base[1] - 12, base[2], base[3] + 12])
    # 音域夹紧：整体平移（不改变音级关系、仍无根音）
    while min(out) < 55:
        out = [p + 12 for p in out]
    while max(out) > 88:
        out = [p - 12 for p in out]
    return sorted(out)'''
new = '''    v = int(variant) % 3
    if v == 0:
        return list(base)
    if v == 1:
        # 第一转位：最低声部上移八度
        out = sorted(base[1:] + [base[0] + 12])
    else:
        # 第二转位：最低两声部上移八度（closed voicing，仍无根音）
        out = sorted(base[2:] + [base[0] + 12, base[1] + 12])
    # 音域夹紧（一次性整体平移，不循环）
    if min(out) < 55:
        out = [p + 12 for p in out]
    if max(out) > 88:
        out = [p - 12 for p in out]
    return sorted(out)'''
assert old in s, "variant block not found"
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("variant 2 fixed to 2nd inversion")
