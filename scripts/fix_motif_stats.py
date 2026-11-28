# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\jazzamb\engine\melody_polish.py"
s = io.open(p, encoding="utf-8").read()
old = """                ia = [a[k + 1] - a[k] for k in range(min(3, len(a) - 1))]
                ib = [b[k + 1] - b[k] for k in range(min(3, len(b) - 1))]
                if ia and ib and ia == ib:
                    motif_repeats += 1"""
new = """                def _dirs(seq):
                    return [1 if seq[k + 1] > seq[k] else (-1 if seq[k + 1] < seq[k] else 0)
                            for k in range(min(4, len(seq) - 1))]
                ia = _dirs(a)
                ib = _dirs(b)
                if ia and ib and ia == ib:
                    motif_repeats += 1"""
assert old in s, "stats block not found"
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("stats direction compare patched")
