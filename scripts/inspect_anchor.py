# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
s = io.open(p, encoding="utf-8").read()
i = s.find("</header>")
print("HEADER:", repr(s[i:i+150]))
print("---")
i2 = s.find('<div class="rack-wrap">')
print("RACK:", repr(s[i2-60:i2+120]))
print("---")
i3 = s.find("markChips(); updateToggle(); refresh();")
print("INIT:", repr(s[i3-80:i3+80]))
