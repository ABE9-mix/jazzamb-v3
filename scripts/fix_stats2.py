# -*- coding: utf-8 -*-
import io
import re
p = r"F:\Audio\jazzamb-v3\jazzamb\engine\melody_polish.py"
s = io.open(p, encoding="utf-8").read()
pat = re.compile(r"if ia and ib and ia == ib:\s*\n\s*motif_repeats \+= 1")
new = "if ia and ib and sum(1 for x, y in zip(ia, ib) if x == y) >= max(1, len(ia) - 1):\n                        motif_repeats += 1"
s2, n = pat.subn(new, s)
print("replacements:", n)
io.open(p, "w", encoding="utf-8", newline="\n").write(s2)
