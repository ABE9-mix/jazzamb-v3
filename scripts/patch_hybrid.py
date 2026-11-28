# -*- coding: utf-8 -*-
"""混合生成：lead 用 Transformer（真实模型）+ MelodyPolisher；rhythm 保持 RAG。"""
import io

# 1) arrangement.py: transformer 分支加 MelodyPolisher
p1 = r"F:\Audio\jazzamb-v3\jazzamb\engine\arrangement.py"
s1 = io.open(p1, encoding="utf-8").read()
old1 = """            if self.backend == "transformer":
                try:
                    from jazzamb.engine.transformer_backend import TransformerBackend
                    ev, _ = TransformerBackend.instance().generate(p, bars=bars)
                    return ev
                except Exception as e:
                    print(f"[arrange] transformer 失败，RAG 兜底: {type(e).__name__}")"""
new1 = """            if self.backend == "transformer":
                try:
                    from jazzamb.engine.transformer_backend import TransformerBackend
                    ev, _ = TransformerBackend.instance().generate(p, bars=bars)
                    from jazzamb.engine.melody_polish import MelodyPolisher
                    ev = MelodyPolisher(self.plan.params, bars,
                                        seed=self.rng.randint(0, 10 ** 6)).process(ev)
                    return ev
                except Exception as e:
                    print(f"[arrange] transformer 失败，RAG 兜底: {type(e).__name__}: {e}")"""
if old1 not in s1:
    # 兼容旧写法
    old1 = '''            if self.backend == "transformer":
                try:
                    from jazzamb.engine.transformer_backend import TransformerBackend
                    ev, _ = TransformerBackend.instance().generate(p, bars=bars)
                    return ev
                except Exception as e:
                    print(f"[arrange] transformer 失败，RAG 兜底: {type(e).__name__}")'''
assert old1 in s1, "transformer branch not found"
s1 = s1.replace(old1, new1, 1)
io.open(p1, "w", encoding="utf-8", newline="\n").write(s1)

# 2) serve.py: backend 改 transformer
p2 = r"F:\Audio\jazzamb-v3\serve.py"
s2 = io.open(p2, encoding="utf-8").read()
assert 'backend="rag")' in s2
s2 = s2.replace('ParallelArrangementGenerator(plan, seed=None, backend="rag")',
                'ParallelArrangementGenerator(plan, seed=None, backend="transformer")')
io.open(p2, "w", encoding="utf-8", newline="\n").write(s2)

print("hybrid backend wired: lead=transformer, rhythm=rag")
