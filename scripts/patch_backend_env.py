# -*- coding: utf-8 -*-
"""给 serve.py 加 JAZZAMB_BACKEND 环境变量（rag / transformer），用于体验版打包。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
s = io.open(p, encoding="utf-8").read()

# 1) 在常量区加 BACKEND
anchor = 'OUT = Path(os.environ.get("JAZZAMB_STEM_DIR", str(ROOT / "data" / "segments" / "stems")))'
if "JAZZAMB_BACKEND" not in s:
    s = s.replace(
        anchor,
        anchor + '\n\n#: 生成后端：transformer（完整版，需 446MB 模型）/ rag（体验版，纯规则，秒级启动）\n'
        'BACKEND = os.environ.get("JAZZAMB_BACKEND", "transformer").strip().lower()\n'
        'if BACKEND not in ("transformer", "rag"):\n'
        '    BACKEND = "transformer"',
        1,
    )

# 2) _build_stems 使用 BACKEND
old = 'gen = ParallelArrangementGenerator(plan, seed=seed, backend="transformer")'
assert old in s, "backend literal"
s = s.replace(old, 'gen = ParallelArrangementGenerator(plan, seed=seed, backend=BACKEND)', 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("JAZZAMB_BACKEND support added")
