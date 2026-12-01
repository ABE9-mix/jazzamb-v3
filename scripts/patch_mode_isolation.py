# -*- coding: utf-8 -*-
"""输入模式严格隔离：melody 只用旋律动机、rhythm 只用律动、sensor 只用运动特征。"""
import io

p = r"F:\Audio\jazzamb-v3\jazzamb\engine\motif_bank.py"
s = io.open(p, encoding="utf-8").read()

# 1) 加辅助函数 _active_mode / mode_allows
anchor = "def motion_is_live(max_age_sec: float = 15.0,"
assert anchor in s
helper = '''def active_input_mode(path: Optional[Path] = None) -> str:
    """当前输入模式：melody / rhythm / sensor（缺省 melody）。"""
    data = load_current(path)
    if not data:
        return "melody"
    mode = str(data.get("input_mode") or "melody").strip().lower()
    return mode if mode in ("melody", "rhythm", "sensor") else "melody"


def mode_allows(role: str, path: Optional[Path] = None) -> bool:
    """该角色是否允许消费用户输入（严格互斥，避免不同模式的素材互相污染）。

    melody 模式只放行 lead 使用旋律动机；rhythm 模式只放行 drums/bass 使用律动；
    sensor 模式只用运动特征，不放行旋律/律动。
    """
    mode = active_input_mode(path)
    if mode == "melody":
        return role == "melody"
    if mode == "rhythm":
        return role == "rhythm"
    return False


''' + anchor
s = s.replace(anchor, helper, 1)

# 2) get_motif_theme 开头加模式门控
old_theme = '''    snapshot = melody_snapshot(path)
    if not snapshot or len(snapshot["pitch_sequence"]) < 2:
        return None'''
new_theme = '''    if not mode_allows("melody", path):
        return None
    snapshot = melody_snapshot(path)
    if not snapshot or len(snapshot["pitch_sequence"]) < 2:
        return None'''
assert old_theme in s
s = s.replace(old_theme, new_theme, 1)

# 3) get_rhythm_pattern 开头加模式门控（找到函数体的第一行）
import re
m = re.search(r"def get_rhythm_pattern\(path: Optional\[Path\] = None\)[^\n]*\n(\s+)(\"\"\"[\s\S]*?\"\"\"\n)?", s)
assert m, "get_rhythm_pattern not found"
insert_at = m.end()
indent = m.group(1)
gate = f'{indent}if not mode_allows("rhythm", path):\n{indent}    return None\n'
s = s[:insert_at] + gate + s[insert_at:]

# 4) 导出新函数
s = s.replace('"motion_is_live",', '"motion_is_live",\n    "active_input_mode",\n    "mode_allows",', 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("input mode isolation added")
