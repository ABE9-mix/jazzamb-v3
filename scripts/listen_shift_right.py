# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

s = s.replace("const YAW_LISTEN = 60 * Math.PI / 180;            /* 顺时针（俯视）60° */",
              "const YAW_LISTEN = -60 * Math.PI / 180;           /* 顺时针（俯视）60° */\n"
              "const SHIFT_LISTEN = 0.42;                        /* 试听屏：模型整体向右偏移（世界单位） */")

old = """      pivot.rotation.y = eased * YAW_LISTEN;
      camera.position.set(0, Math.sin(ELEV) * baseDist, Math.cos(ELEV) * baseDist);
      camera.lookAt(0, 0, 0);"""
new = """      pivot.rotation.y = eased * YAW_LISTEN;
      pivot.position.x = eased * SHIFT_LISTEN;
      camera.position.set(0, Math.sin(ELEV) * baseDist, Math.cos(ELEV) * baseDist);
      camera.lookAt(0, 0, 0);"""
assert old in s
s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
print("yaw back to -60, added SHIFT_LISTEN 0.42")
