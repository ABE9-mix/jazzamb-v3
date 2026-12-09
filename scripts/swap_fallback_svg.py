# -*- coding: utf-8 -*-
"""把 hero 内联兜底 SVG 换成图标 08（J = 萨克斯）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

start = s.find('<svg class="icon-fallback"')
end = s.find("</svg>", start)
assert start != -1 and end > start, "fallback svg"

new_svg = '''<svg class="icon-fallback" viewBox="0 0 24 24" aria-hidden="true">
              <!-- 图标 08 · J = 萨克斯：轮廓取自 Material Design Icons · saxophone（Apache-2.0），水平镜像 -->
              <path fill="var(--accent)" fill-opacity=".4" d="M12 1A11 11 0 1 1 12 23A11 11 0 1 1 12 1Z"/>
              <path fill="var(--accent)" transform="translate(24 0) scale(-1 1)"
                    d="M4,2A1,1 0 0,0 3,3A1,1 0 0,0 4,4A3,3 0 0,1 7,7V8.66L7,15.5C7,19.1 9.9,22 13.5,22C17.1,22 20,19.1 20,15.5V13A1,1 0 0,0 21,12A1,1 0 0,0 20,11H14A1,1 0 0,0 13,12A1,1 0 0,0 14,13V15A1,1 0 0,1 13,16A1,1 0 0,1 12,15V11A1,1 0 0,0 13,10A1,1 0 0,0 12,9V8A1,1 0 0,0 13,7A1,1 0 0,0 12,6V5.5A3.5,3.5 0 0,0 8.5,2H4Z"/>
            '''
s = s[:start] + new_svg + s[end:]

p.write_text(s, encoding="utf-8")
print("fallback svg -> icon 08")
