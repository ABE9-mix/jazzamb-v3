# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()
old = """    .piano-scroll{height:calc(100dvh - 16px)!important}
    .piano{width:calc(100dvh - 16px)!important;height:calc(100vw - 46px)!important}"""
new = """    .piano-scroll{height:calc(100dvh - 16px)!important}
    .piano{width:calc(100dvh - 16px)!important;height:calc(100vw - 32px)!important}"""
assert old in s
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("piano width tuned")
