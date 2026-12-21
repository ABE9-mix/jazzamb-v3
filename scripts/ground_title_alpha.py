# -*- coding: utf-8 -*-
from pathlib import Path

h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\amp-anim-entry.js")
s = h.read_text(encoding="utf-8")
a = "color: 'rgba(232,238,248,0.34)'"
b = "color: 'rgba(232,238,248,0.22)'"
assert a in s
s = s.replace(a, b, 1)
a2 = "color: 'rgba(232,163,61,0.46)'"
b2 = "color: 'rgba(232,163,61,0.30)'"
assert a2 in s
s = s.replace(a2, b2, 1)
h.write_text(s, encoding="utf-8")

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
t = p.read_text(encoding="utf-8")
a3 = "  white-space:nowrap;color:rgba(232,238,248,.30);"
b3 = "  white-space:nowrap;color:rgba(232,238,248,.20);"
assert a3 in t
t = t.replace(a3, b3, 1)
a4 = "#stageView > .hero-ground .hg-project{color:rgba(232,163,61,.42)}"
b4 = "#stageView > .hero-ground .hg-project{color:rgba(232,163,61,.28)}"
assert a4 in t
t = t.replace(a4, b4, 1)
p.write_text(t, encoding="utf-8")
print("opacity lowered runtime+DOM")
