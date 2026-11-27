# -*- coding: utf-8 -*-
"""Patch serve.py: 接入 guardrails + SongformFSM。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
src = io.open(p, encoding="utf-8").read()

# 1) imports
old_imp = "from jazzamb.engine.transformer_backend import TransformerBackend\nfrom jazzamb.engine.artistic import ArtisticPostProcessor"
new_imp = ("from jazzamb.engine.transformer_backend import TransformerBackend\n"
           "from jazzamb.engine.artistic import ArtisticPostProcessor\n"
           "from jazzamb.engine.songform import SongformFSM\n"
           "from jazzamb.contracts import SongformState\n"
           "from jazzamb.mood.guardrails import apply_jazz_guardrails")
assert old_imp in src, "imports not found"
src = src.replace(old_imp, new_imp, 1)

# 2) build_generator
old_gen = '''def build_generator():
    """节奏/和声底座（规则，drums+bass+comp+pad）+ Transformer 主奏（艺术后处理）。"""

    def gen(params: MusicalParams):
        bars = int(params.bars_per_segment or 4)
        # 1) 节奏与和声底座：完整 5 声部的地基（规则，稳定）
        from jazzamb.engine.rhythm import generate_rhythm_harmony
        rhythm = generate_rhythm_harmony(params, bars)
        # 2) 主奏：Transformer 真实推理 + 艺术后处理
        try:
            backend = TransformerBackend.instance()
            raw, info = backend.generate(params, bars=bars)
            proc = ArtisticPostProcessor(params, seed=int(time.time() * 1000) % 100000).process(raw, bars)
            info["bar_count"] = bars
            info["source"] = "transformer"
            return rhythm + proc, info
        except Exception as e:
            print(f"[serve] Transformer 失败，RAG 兜底: {type(e).__name__}: {e}")
            from jazzamb.engine.lead import generate_lead
            return rhythm + generate_lead(params, bars), dict(bar_count=bars, source="rag_fallback", gen_time_ms=0)

    return gen'''

new_gen = '''def build_generator(fsm: SongformFSM):
    """曲式状态机 → 爵士护栏 → 节奏和声底座 + Transformer 主奏。"""

    def gen(params: MusicalParams):
        # 1) 曲式状态机规划本段（state / role / bars）
        plan = fsm.next_plan(params=params)
        bars = int(plan.bars)
        # 2) 爵士护栏清洗（所有参数必须经过）
        guarded = apply_jazz_guardrails(plan.params, {"scenario": "runtime"})
        p = guarded.params
        if guarded.adjustments:
            short = [f"{a['field']}:{a['before']}->{a['after']}" for a in guarded.adjustments]
            print(f"[serve] guardrails: {short}")
        # 3) 节奏与和声底座（VARIATION_IMPROV 加节奏 fill）
        from jazzamb.engine.rhythm import generate_rhythm_harmony
        improv = plan.state == SongformState.VARIATION_IMPROV
        rhythm = generate_rhythm_harmony(p, bars, improv=improv)
        # 4) 主奏：Transformer 真实推理 + 艺术后处理
        try:
            backend = TransformerBackend.instance()
            raw, info = backend.generate(p, bars=bars)
            proc = ArtisticPostProcessor(p, seed=int(time.time() * 1000) % 100000).process(raw, bars)
            info["bar_count"] = bars
            info["source"] = "transformer"
            info["songform_state"] = plan.state.value
            info["songform_role"] = plan.role.value
            return rhythm + proc, info
        except Exception as e:
            print(f"[serve] Transformer 失败，RAG 兜底: {type(e).__name__}: {e}")
            from jazzamb.engine.lead import generate_lead
            return rhythm + generate_lead(p, bars), dict(bar_count=bars, source="rag_fallback",
                                                          gen_time_ms=0, songform_state=plan.state.value,
                                                          songform_role=plan.role.value)

    return gen'''

assert old_gen in src, "build_generator not found"
src = src.replace(old_gen, new_gen, 1)

# 3) main 创建 fsm
old_hot = "    hot = MidiHotQueue(build_generator(), target_size=2)"
new_hot = ("    fsm = SongformFSM(params=params, seed=None, improv_probability=0.35)\n"
           "    hot = MidiHotQueue(build_generator(fsm), target_size=2)")
assert old_hot in src, "hot creation not found"
src = src.replace(old_hot, new_hot, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(src)
print("patched OK")
