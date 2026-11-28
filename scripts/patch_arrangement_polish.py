# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\jazzamb\engine\arrangement.py"
s = io.open(p, encoding="utf-8").read()
old = '''            lead = generate_lead(p, bars, seed=self.rng.randint(0, 10 ** 6))
            if sec.spotlight_role == "lead":'''
new = '''            lead = generate_lead(p, bars, seed=self.rng.randint(0, 10 ** 6))
            # 旋律审美优化：和弦咬合 + 轮廓 + 动机呼应 + 律动对齐
            from jazzamb.engine.melody_polish import MelodyPolisher
            lead = MelodyPolisher(self.plan.params, bars,
                                  seed=self.rng.randint(0, 10 ** 6)).process(lead)
            if sec.spotlight_role == "lead":'''
assert old in s, "lead block not found"
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("arrangement patched with MelodyPolisher")
