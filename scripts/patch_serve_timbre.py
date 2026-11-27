# -*- coding: utf-8 -*-
"""Patch serve.py: 接入 StyleBlueprint + TimbreOrchestrator + 乐手接力。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
src = io.open(p, encoding="utf-8").read()
orig = src

# 1) imports
src = src.replace(
    "from jazzamb.mood.guardrails import apply_jazz_guardrails",
    "from jazzamb.mood.guardrails import apply_jazz_guardrails\n"
    "from jazzamb.output.timbre_orchestrator import TimbreOrchestrator\n"
    "from jazzamb.engine.style_blueprint import get_blueprint, StyleBorrower, HistoryWindow\n"
    "from jazzamb.engine.harmony import progression_for",
    1,
)

# 2) main 创建编排器
src = src.replace(
    "    fsm = SongformFSM(params=params, seed=None, improv_probability=0.35)",
    "    fsm = SongformFSM(params=params, seed=None, improv_probability=0.35)\n"
    "    orchestrator = TimbreOrchestrator(seed=None)\n"
    "    history = HistoryWindow(4)\n"
    "    borrower = StyleBorrower(seed=None)\n"
    "    last_timbres = {\"current\": None}",
    1,
)

# 3) gen 里分配音色 + 接力
old_block = '''        # 2) 爵士护栏清洗（所有参数必须经过）
        guarded = apply_jazz_guardrails(plan.params, {"scenario": "runtime"})
        p = guarded.params
        if guarded.adjustments:'''
new_block = '''        # 2) 爵士护栏清洗（所有参数必须经过）
        guarded = apply_jazz_guardrails(plan.params, {"scenario": "runtime"})
        p = guarded.params
        # 2.5) 宏观蓝图 + 动态音色分配（TimbreOrchestrator）
        bp = get_blueprint(p.style)
        energy01 = max(0.0, min(1.0, (float(p.density) - 0.2) / 0.6))
        timbres = orchestrator.assign_all(p.style, p.warmth, p.airiness, energy01,
                                          prev=last_timbres.get("current"))
        if orchestrator.relay_decision(plan.state.value, plan.meta.get("bar_start", 1)):
            timbres["lead"] = orchestrator.relay_lead(p.style, timbres["lead"],
                                                       p.warmth, p.airiness, energy01)
            print(f"[serve] timbre relay -> lead={timbres['lead'].name}")
        last_timbres["current"] = timbres
        history.push(p.style, "|".join(c.name for c in progression_for(p.style, 4)),
                     p.density, timbres["lead"].name)
        if guarded.adjustments:'''
assert old_block in src
src = src.replace(old_block, new_block, 1)

# 4) info 带 timbres（两处返回）
src = src.replace(
    '            info["songform_role"] = plan.role.value\n            return rhythm + proc, info',
    '            info["songform_role"] = plan.role.value\n'
    '            info["timbres"] = timbres\n'
    '            info["style_blueprint"] = bp.style\n'
    '            return rhythm + proc, info',
    1,
)
src = src.replace(
    '            return rhythm + generate_lead(p, bars), dict(bar_count=bars, source="rag_fallback",\n                                                          gen_time_ms=0, songform_state=plan.state.value,\n                                                          songform_role=plan.role.value)',
    '            return rhythm + generate_lead(p, bars), dict(bar_count=bars, source="rag_fallback",\n                                                          gen_time_ms=0, songform_state=plan.state.value,\n                                                          songform_role=plan.role.value, timbres=timbres,\n                                                          style_blueprint=bp.style)',
    1,
)

assert src != orig
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
print("serve patched")
