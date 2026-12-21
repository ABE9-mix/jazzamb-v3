# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, r"F:\Audio\jazzamb-v3")
from jazzamb.mood import guardrails as g
import inspect

src = inspect.getsource(g)
key = 'if style == "jp_club_jazz"'
i = src.find(key)
print("=== guardrails style block ===")
print(src[max(0, i - 600):i + 2000])
