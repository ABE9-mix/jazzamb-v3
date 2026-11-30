# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()
old = """    .piano{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%) rotate(90deg);
      width:calc(100dvh - 88px);height:calc(100vw - 12px);min-width:0}"""
new = """    .piano{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%) rotate(90deg);
      width:calc(100dvh - 88px);height:calc(100vw - 12px);min-width:0!important;max-width:none!important}"""
assert old in s
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("piano min-width override fixed")
