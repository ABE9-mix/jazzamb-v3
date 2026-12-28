# -*- coding: utf-8 -*-
"""page-force3d subagent: static sanity checks for docs/index.html after stills/fallback removal."""
import re
import sys

p = r"F:\Audio\jazzamb-v3\docs\index.html"
s = open(p, encoding="utf-8").read()
print("len", len(s), "lines", s.count("\n") + 1)
for k in ["fallback", "stage-still", "stage-fallback", "ensureStill", "degradeToStills",
          "allow3D", "force3D", "forceFallback", "gpuLooksOk", "capTimer", "8000"]:
    print(k, s.count(k))
print("data-amp values:", sorted(set(re.findall(r'data-amp="([^"]+)"', s))))
print("data-amp total:", s.count("data-amp"))
scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", s, re.S)
print("inline scripts", len(scripts), [len(x) for x in scripts])
out = r"C:\Users\ABE9\AppData\Local\Temp\inline_check.js"
open(out, "w", encoding="utf-8").write("\n;\n".join(scripts))
print("wrote", out)
