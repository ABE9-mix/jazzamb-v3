# -*- coding: utf-8 -*-
"""修 rhythm.py 的 motion/sensor 调制：只在新鲜数据 + sensor 模式下生效，且为乘性调制。"""
import io

p = r"F:\Audio\jazzamb-v3\jazzamb\engine\rhythm.py"
s = io.open(p, encoding="utf-8").read()

old = '''    # 运动特征优先：用户的动作轨迹（2~3 秒窗口）决定节奏密度与细分。
    motion = {}
    try:
        from jazzamb.engine.motif_bank import get_motion_features
        motion = get_motion_features() or {}
    except Exception:
        motion = {}
    motion_params = motion.get("params") if isinstance(motion.get("params"), dict) else {}
    if motion_params:
        try:
            _md = max(0.0, min(1.0, float(motion_params.get("density", 0.5))))
            density_scale = min(float(density_scale), max(0.2, 0.15 + 0.85 * _md))
        except (TypeError, ValueError):
            pass
    else:
        # 兼容旧版 sensor 映射（没有 motion 数据时才回退）。
        try:
            from jazzamb.engine.motif_bank import get_sensor_modulation
            _sensor_mod = get_sensor_modulation() or {}
        except Exception:
            _sensor_mod = {}
        if _sensor_mod:
            _sd = max(0.0, min(1.0, float(_sensor_mod.get("density", 0.5))))
            density_scale = max(0.2, min(1.0, 0.15 + 0.85 * _sd))
'''

new = '''    # 运动特征：只有「手机正在姿态模式 + 数据新鲜（15 秒内）」才调制节奏。
    # 过期/离线的 motion 数据一律忽略——否则离线残留值会污染所有生成（曾导致
    # 鼓型档位被固定、拍位覆盖不足的回归）。
    motion = {}
    motion_params = {}
    try:
        from jazzamb.engine import motif_bank as _mb
        if _mb.motion_is_live(max_age_sec=15.0):
            motion = _mb.get_motion_features() or {}
            mp = motion.get("params")
            motion_params = mp if isinstance(mp, dict) else {}
    except Exception:
        motion = {}
        motion_params = {}
    if motion_params:
        # 乘性调制（保留调用方给的密度基线），并夹在合理区间内。
        try:
            _md = max(0.0, min(1.0, float(motion_params.get("density", 0.5))))
            density_scale = max(0.2, min(1.0, float(density_scale) * (0.55 + 0.90 * _md)))
        except (TypeError, ValueError):
            pass
'''
assert old in s, "motion block not found"
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("rhythm motion modulation fixed")
