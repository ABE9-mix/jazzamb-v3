# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\jazzamb\engine\melody_polish.py"
s = io.open(p, encoding="utf-8").read()
s = s.replace("base_beat + 2.0 <= e.beat < base_beat + 4.0",
              "base_beat + 8.0 <= e.beat < base_beat + 16.0")
s = s.replace("base_beat + 6.0 <= e.beat < base_beat + 8.0",
              "base_beat + 24.0 <= e.beat < base_beat + 32.0")
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("fixed motif ranges")
