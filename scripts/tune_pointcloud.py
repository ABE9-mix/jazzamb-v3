# -*- coding: utf-8 -*-
"""点云调参：加密采样、位置抖动、点更大更实、相机拉近。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\assets\fx\jc-pointcloud.js")
s = p.read_text(encoding="utf-8")

s = s.replace("    var step = opts.step || 3;            // 采样步长（像素）",
              "    var step = opts.step || 2;            // 采样步长（像素）")

old_push = """            out.push({
              x: (x / size) * 2 - 1,
              y: (y / size) * 2 - 1,
              keep: keep
            });"""
new_push = """            var jx = opts.jitter === 0 ? 0 : (Math.random() - 0.5) * step / size * 1.6;
            var jy = opts.jitter === 0 ? 0 : (Math.random() - 0.5) * step / size * 1.6;
            out.push({
              x: (x / size) * 2 - 1 + jx,
              y: (y / size) * 2 - 1 + jy,
              keep: keep
            });"""
assert old_push in s
s = s.replace(old_push, new_push, 1)

s = s.replace("      var size = (q.tone ? 1.55 : 1.15) * near * (1 + q.energy * 1.1);",
              "      var size = (q.tone ? 2.3 : 1.7) * near * (1 + q.energy * 1.1);")
s = s.replace("      var alpha = (q.tone ? 0.92 : 0.42) * clamp(near, 0.3, 1) * (0.35 + 0.65 * q.e);",
              "      var alpha = (q.tone ? 1 : 0.5) * clamp(near, 0.35, 1) * (0.3 + 0.7 * q.e);")
s = s.replace("      if (size < 1.6) {", "      if (size < 1.8) {")
s = s.replace("      dist: opts.dist || 3.2,", "      dist: opts.dist || 2.7,")

p.write_text(s, encoding="utf-8")
print("module tuned")

p2 = Path(r"F:\Audio\jazzamb-v3\docs\assets\fx\_pctest.html")
t = p2.read_text(encoding="utf-8")
t = t.replace("sampleIcon(ICON, { size: 200, step: 3 })",
              "sampleIcon(ICON, { size: 200, step: 2 })")
p2.write_text(t, encoding="utf-8")
print("test page step -> 2")
