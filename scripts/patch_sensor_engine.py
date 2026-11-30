# -*- coding: utf-8 -*-
"""把传感器调制接入节奏与旋律生成：用户动作 → density/tension → 生成参数。"""
import io

# 1) rhythm.py：generate_rhythm_harmony 开头应用 sensor density
p1 = r"F:\Audio\jazzamb-v3\jazzamb\engine\rhythm.py"
s1 = io.open(p1, encoding="utf-8").read()
old1 = """    if bars <= 0:
        return []

    total_beats = bars * 4.0"""
new1 = """    if bars <= 0:
        return []

    # 传感器调制（用户动作 → 节奏收放）：density 0..1 缩放整体密度
    try:
        from jazzamb.engine.motif_bank import get_sensor_modulation
        _sensor_mod = get_sensor_modulation() or {}
    except Exception:
        _sensor_mod = {}
    if _sensor_mod:
        _sd = max(0.0, min(1.0, float(_sensor_mod.get("density", 0.5))))
        density_scale = max(0.2, min(1.0, float(density_scale) * (0.55 + 0.9 * _sd)))

    total_beats = bars * 4.0"""
assert old1 in s1, "rhythm anchor not found"
s1 = s1.replace(old1, new1, 1)
io.open(p1, "w", encoding="utf-8", newline="\n").write(s1)

# 2) lead.py：generate_lead 开头用 sensor density/tension 调制 params 密度
p2 = r"F:\Audio\jazzamb-v3\jazzamb\engine\lead.py"
s2 = io.open(p2, encoding="utf-8").read()
old2 = "    params: MusicalParams, bars: int, seed: Optional[int] = None, spotlight_bias: float = 0.0"
# 找 generate_lead 函数开头（可能是 def generate_lead( 之后）
import re
m = re.search(r"def generate_lead\(([\s\S]*?)\) -> List\[NoteEvent\]:", s2)
assert m, "generate_lead signature not found"
sig = m.group(0)
new_sig = sig + """
    # 传感器调制：用户动作 → 旋律密度/张力（不改全局 params，仅本次生成）
    try:
        from jazzamb.engine.motif_bank import get_sensor_modulation
        _mod = get_sensor_modulation() or {}
    except Exception:
        _mod = {}
    if _mod:
        import dataclasses as _dc
        _d = float(_mod.get("density", 0.5))
        _t = float(_mod.get("tension", 0.3))
        params = _dc.replace(params, density=max(0.15, min(0.9, 0.25 + 0.6 * _d)),
                             tension=max(0.1, min(0.9, 0.2 + 0.6 * _t)))"""
s2 = s2.replace(sig, new_sig, 1)
io.open(p2, "w", encoding="utf-8", newline="\n").write(s2)

print("sensor modulation wired into rhythm + lead")
