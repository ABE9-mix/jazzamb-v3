# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\jazzamb\engine\rhythm.py"
lines = io.open(p, encoding="utf-8").readlines()
for i, ln in enumerate(lines):
    if "from jazzamb.engine.harmony import (, comp_voicing_variant" in ln:
        lines[i] = "from jazzamb.engine.harmony import (\n"
        break
# 在 bass_pitch 行后插入 comp_voicing_variant
for i, ln in enumerate(lines):
    if ln.strip() == "bass_pitch,":
        lines[i] = ln if ln.endswith("\n") else ln + "\n"
        lines.insert(i + 1, "    comp_voicing_variant,\n")
        break
io.open(p, "w", encoding="utf-8", newline="\n").writelines(lines)
print("import fixed")
