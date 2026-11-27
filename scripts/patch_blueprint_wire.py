# -*- coding: utf-8 -*-
"""Patch: blueprint songform 差异化 + FSM 接 blueprint + serve/verify 使用 override。"""
import io

# 1) us_swing 的 songform 与 jp 拉开差异
p1 = r"F:\Audio\jazzamb-v3\jazzamb\engine\style_blueprint.py"
s1 = io.open(p1, encoding="utf-8").read()
old1 = ("songform=dict(intro=2, groove_min=4, groove_max=8, improv_min=2, improv_max=4, transition=1),\n"
        "        improv_cycle=8,")
new1 = ("songform=dict(intro=2, groove_min=3, groove_max=6, improv_min=2, improv_max=3, transition=1),\n"
        "        improv_cycle=8,")
assert old1 in s1, "us songform block not found"
s1 = s1.replace(old1, new1, 1)
io.open(p1, "w", encoding="utf-8", newline="\n").write(s1)

# 2) 验收脚本 sec1 用 blueprint 的 songform
p2 = r"F:\Audio\jazzamb-v3\scripts\verify_style_timbre.py"
s2 = io.open(p2, encoding="utf-8").read()
old2 = '        fsm = SongformFSM(params=scenario_to_params("evening_dining", style=style), seed=7)'
new2 = '        fsm = SongformFSM(params=scenario_to_params("evening_dining", style=style), seed=7,\n                          songform_override=bp.songform)'
assert old2 in s2
s2 = s2.replace(old2, new2, 1)
io.open(p2, "w", encoding="utf-8", newline="\n").write(s2)

# 3) serve 的 fsm 用 blueprint songform
p3 = r"F:\Audio\jazzamb-v3\serve.py"
s3 = io.open(p3, encoding="utf-8").read()
old3 = "    fsm = SongformFSM(params=params, seed=None, improv_probability=0.35)"
new3 = ("    fsm = SongformFSM(params=params, seed=None, improv_probability=0.35,\n"
        "                      songform_override=get_blueprint(params.style).songform)")
assert old3 in s3
s3 = s3.replace(old3, new3, 1)
io.open(p3, "w", encoding="utf-8", newline="\n").write(s3)

print("patched: blueprint songform / verify / serve")
