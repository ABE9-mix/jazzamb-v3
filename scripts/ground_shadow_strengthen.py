# -*- coding: utf-8 -*-
from pathlib import Path

h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\amp-anim-entry.js")
s = h.read_text(encoding="utf-8")
pairs = [
    ("grad.addColorStop(0, 'rgba(0,0,0,0.62)');", "grad.addColorStop(0, 'rgba(0,0,0,0.88)');"),
    ("grad.addColorStop(0.30, 'rgba(0,0,0,0.46)');", "grad.addColorStop(0.30, 'rgba(0,0,0,0.64)');"),
    ("grad.addColorStop(0.62, 'rgba(0,0,0,0.22)');", "grad.addColorStop(0.62, 'rgba(0,0,0,0.28)');"),
]
for a, b in pairs:
    assert a in s, a
    s = s.replace(a, b, 1)
h.write_text(s, encoding="utf-8")
print("shadow strengthened")
