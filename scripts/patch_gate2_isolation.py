# -*- coding: utf-8 -*-
"""给 verify_gate2.py 加用户动机隔离：验收必须在「无用户输入」基线上跑。"""
import io

p = r"F:\Audio\jazzamb-v3\scripts\verify_gate2.py"
s = io.open(p, encoding="utf-8").read()

old = """from __future__ import annotations

import math
import sys"""
new = """from __future__ import annotations

import math
import os
import sys
import tempfile

# 验收隔离：真机上的用户动机（data/motifs/current.json）会条件化节奏生成，
# 使「无输入基线」的硬指标失效。这里把动机文件指向一个不存在的路径，
# 保证 Gate 2 永远在「引擎默认行为」上判定。
os.environ.setdefault(
    "JAZZAMB_MOTIF_FILE",
    str(Path(tempfile.gettempdir()) / "jazzamb-gate2" / "no-motif.json"),
)"""
assert old in s, "import block not found"
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("gate2 isolation added")