# -*- coding: utf-8 -*-
"""Patch serve.py: 接入 SongArc 收放 + LongContext 动机/音色绑定。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
s = io.open(p, encoding="utf-8").read()
orig = s

# imports
s = s.replace(
    "from jazzamb.engine.style_blueprint import get_blueprint, StyleBorrower, HistoryWindow",
    "from jazzamb.engine.style_blueprint import get_blueprint, StyleBorrower, HistoryWindow\n"
    "from jazzamb.engine.song_arc import SongArc\n"
    "from jazzamb.engine.long_context import LongContext",
    1,
)

# build_generator 签名
s = s.replace(
    "def build_generator(fsm: SongformFSM, orchestrator: TimbreOrchestrator,\n"
    "                   history: HistoryWindow, last_timbres: dict):",
    "def build_generator(fsm: SongformFSM, orchestrator: TimbreOrchestrator,\n"
    "                   history: HistoryWindow, last_timbres: dict,\n"
    "                   song_arc: SongArc = None, long_ctx: LongContext = None):",
    1,
)

# rhythm 用 SongArc 密度
s = s.replace(
    "        improv = plan.state == SongformState.VARIATION_IMPROV\n"
    "        rhythm = generate_rhythm_harmony(p, bars, improv=improv)",
    "        improv = plan.state == SongformState.VARIATION_IMPROV\n"
    "        arc_pos = (fsm.total_bars + 1) if song_arc is not None else 1\n"
    "        density_scale = song_arc.density_at(arc_pos) if song_arc is not None else 1.0\n"
    "        rhythm = generate_rhythm_harmony(p, bars, improv=improv, density_scale=density_scale)",
    1,
)

# Transformer 分支：动机识别 + 音色绑定 + 接力
old_ret = '''            info["bar_count"] = bars
            info["source"] = "transformer"
            info["songform_state"] = plan.state.value
            info["songform_role"] = plan.role.value
            info["timbres"] = timbres
            info["style_blueprint"] = bp.style
            return rhythm + proc, info'''
new_ret = '''            info["bar_count"] = bars
            info["source"] = "transformer"
            info["songform_state"] = plan.state.value
            info["songform_role"] = plan.role.value
            # 动机识别（lead 前 4 音的音程+节奏指纹）
            if long_ctx is not None and len(proc) >= 4:
                first = proc[:4]
                ivs = tuple(int(first[i + 1].pitch - first[i].pitch) for i in range(len(first) - 1))
                rhythm_fp = tuple(round(n.duration, 2) for n in first)
                motif_id = long_ctx.register_motif(ivs, rhythm_fp, arc_pos)
                lead_t = orchestrator.assign_for_motif(motif_id, p.style, p.warmth,
                                                         p.airiness, energy01, long_ctx)
                new_t, relayed = orchestrator.maybe_relay(
                    long_ctx, arc_pos, plan.state.value, lead_t, p.style,
                    p.warmth, p.airiness, energy01,
                    is_new_motif=long_ctx.is_new_motif(motif_id))
                if relayed:
                    lead_t = new_t
                    long_ctx.bind_timbre(motif_id, new_t.name)
                    print(f"[serve] motif relay {motif_id} -> {new_t.name}")
                timbres["lead"] = lead_t
                info["motif_id"] = motif_id
                long_ctx.record_segment(arc_pos, arc_pos + bars - 1, plan.state.value,
                                        density_scale, lead_t.name, motif_id)
            info["timbres"] = timbres
            info["style_blueprint"] = bp.style
            info["density_scale"] = round(density_scale, 3)
            return rhythm + proc, info'''
assert old_ret in s
s = s.replace(old_ret, new_ret, 1)

# main 创建 arc/ctx + build_generator 调用
s = s.replace(
    "    last_timbres = {\"current\": None}",
    "    last_timbres = {\"current\": None}\n"
    "    song_arc = SongArc(72)\n"
    "    long_ctx = LongContext(72)",
    1,
)
s = s.replace(
    "build_generator(fsm, orchestrator, history, last_timbres)",
    "build_generator(fsm, orchestrator, history, last_timbres, song_arc, long_ctx)",
    1,
)

assert s != orig
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("serve patched (song arc + long context)")
