# -*- coding: utf-8 -*-
from pathlib import Path
h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\amp-anim-entry.js")
s = h.read_text(encoding="utf-8")
old = "xw: -0.12, z0: 0.42, z1: 1.32, d: 0.20"
new = "xw: -0.12, z0: 0.40, z1: 1.20, d: 0.20"
assert old in s
s = s.replace(old, new, 1)
h.write_text(s, encoding="utf-8")
print("line2 adjusted")
