# -*- coding: utf-8 -*-
"""给 comp 加多套 rootless voicing，避免同一和弦在长循环里完全重复。"""
import io

# 1) harmony.py: 在 pad_voicing 前插入 comp_voicing_variant
p1 = r"F:\Audio\jazzamb-v3\jazzamb\engine\harmony.py"
s1 = io.open(p1, encoding="utf-8").read()
anchor = "def pad_voicing(chord: Chord) -> List[int]:"
variant_fn = '''def comp_voicing_variant(chord: Chord, variant: int = 0) -> List[int]:
    """同一和弦的多种 rootless voicing（全无根音，音域 55~88），供 comp 轮换。

    variant 0: 3-7-9-13 标准排列
    variant 1: 第一转位（最低声部上移八度）
    variant 2: open voicing（低两声部降八度 + 高声部上移，宽排列）
    """
    base = comp_voicing(chord)
    if not base:
        return base
    v = int(variant) % 3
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
    return sorted(out)


def pad_voicing(chord: Chord) -> List[int]:'''
assert anchor in s1
s1 = s1.replace(anchor, variant_fn, 1)
io.open(p1, "w", encoding="utf-8", newline="\n").write(s1)

# 2) rhythm.py: _jp_comp 用 variant 轮换
p2 = r"F:\Audio\jazzamb-v3\jazzamb\engine\rhythm.py"
s2 = io.open(p2, encoding="utf-8").read()
# 确保 import
if "comp_voicing_variant" not in s2:
    s2 = s2.replace("from jazzamb.engine.harmony import progression_for",
                    "from jazzamb.engine.harmony import progression_for, comp_voicing_variant", 1)
    if "comp_voicing_variant" not in s2:
        # 兼容不同的 import 形式
        import re
        s2 = re.sub(r"from jazzamb\.engine\.harmony import ([^\n]+)",
                    lambda m: "from jazzamb.engine.harmony import " + m.group(1) + ", comp_voicing_variant"
                    if "comp_voicing_variant" not in m.group(1) else m.group(0),
                    s2, count=1)
# _jp_comp 内替换 voicing 行（只替换 _jp_comp 里的那一处）
old = '''    """jp：电钢 3/7/9/13 rootless，反拍切分、少而精，随鼓型给不同击打。"""
    start = bar * 4.0
    voicing = comp_voicing(chord)'''
new = '''    """jp：电钢 3/7/9/13 rootless，反拍切分、少而精，随鼓型给不同击打；
    voicing 按小节轮换（3 套），避免长循环完全重复。"""
    start = bar * 4.0
    voicing = comp_voicing_variant(chord, bar % 3)'''
assert old in s2, "jp_comp voicing line not found"
s2 = s2.replace(old, new, 1)
io.open(p2, "w", encoding="utf-8", newline="\n").write(s2)

print("comp voicing variants wired")
