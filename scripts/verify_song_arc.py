# -*- coding: utf-8 -*-
"""2~3 分钟完整曲子验收：SongArc 弧线 / 密度收放 / 动机-音色绑定 / 确定性复现。"""
import sys

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

from jazzamb.engine.song_arc import SongArc
from jazzamb.engine.long_context import LongContext
from jazzamb.output.timbre_orchestrator import TimbreOrchestrator, PALETTES
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.mood.scenarios import scenario_to_params

TOTAL_BARS = 72
SEED = 20261127
FAILS = []


def check(name, ok, detail=""):
    print(f"    [{'PASS' if ok else 'FAIL'}] {name}  {detail}")
    if not ok:
        FAILS.append(name)


def run(seed: int):
    """跑一遍 72 小节，返回每段记录（确定性由 seed 控制）。"""
    arc = SongArc(TOTAL_BARS)
    ctx = LongContext(TOTAL_BARS)
    orch = TimbreOrchestrator(seed=seed)
    params = scenario_to_params("evening_dining", style="jp_club_jazz")

    # 三个动机指纹（M01 主题 / M02 对比 / M03 呼吸）
    MOTIFS = {
        "M01": ((2, -1, 3, -2), (0.5, 0.5, 0.75, 1.0)),
        "M02": ((-2, 3, -1, 2), (0.75, 0.5, 0.5, 1.0)),
        "M03": ((3, -2, 2, 1), (0.5, 0.5, 0.5, 1.0)),
    }
    STAGE_MOTIF = {"intro": "M01", "build": "M01", "peak": "M02",
                   "breath": "M03", "build2": "M02", "outro": "M01"}

    records = []
    bar = 1
    while bar <= TOTAL_BARS:
        stage = arc.stage_at(bar)
        seg_bars = min(8, stage.bar_end - bar + 1)
        density = arc.density_at(bar)
        rh = generate_rhythm_harmony(params, seg_bars,
                                     improv=(stage.name in ("peak", "build2")),
                                     density_scale=density)
        drum_notes = len([e for e in rh if e.voice == "drums"])
        actual_drums = round(drum_notes / seg_bars, 2)

        key = STAGE_MOTIF[stage.name]
        intervals, rhythm = MOTIFS[key]
        mid = ctx.register_motif(intervals, rhythm, bar)
        timbre = orch.assign_for_motif(mid, "jp_club_jazz", params.warmth,
                                       params.airiness, 0.6, ctx)
        state = "GROOVE_LOOP"   # 本验证无风格切换：只有「新动机」可触发接力
        new_t, relayed = orch.maybe_relay(ctx, bar, state, timbre, "jp_club_jazz",
                                          params.warmth, params.airiness, 0.6,
                                          is_new_motif=ctx.is_new_motif(mid))
        if relayed:
            timbre = new_t
            ctx.bind_timbre(mid, new_t.name)   # 接力后更新该动机的绑定，保证后续同 motif 一致
        ctx.record_segment(bar, bar + seg_bars - 1, stage.name, density, timbre.name, mid)
        records.append(dict(bars=f"{bar}-{bar + seg_bars - 1}", stage=stage.name,
                            n=seg_bars, density_target=density,
                            drums_per_bar=actual_drums, motif=mid, timbre=timbre.name,
                            relay=relayed))
        bar += seg_bars
    return records, arc, ctx


def main():
    print("=" * 86)
    print(f"JazzAmbient v4.3 长程曲子验收：{TOTAL_BARS} 小节（约 2~3 分钟） / seed={SEED}")
    print("=" * 86)
    records, arc, ctx = run(SEED)

    print("\n[1] 整曲阶段与节奏密度收放曲线")
    print(f"  {'阶段':<8}{'小节':<10}{'密度目标':<10}{'实际鼓/小节':<12}{'动机':<6}{'音色':<16}{'接力'}")
    for r in records:
        print(f"  {r['stage']:<8}{r['bars']:<10}{r['density_target']:<10.2f}"
              f"{r['drums_per_bar']:<12.2f}{r['motif']:<6}{r['timbre']:<16}{'←' if r['relay'] else ''}")

    print("\n  阶段汇总：")
    for s in arc.summary():
        print(f"    {s['stage']:<8} 小节 {s['bars']:<8} 密度 {s['density']:<12} {s['character']}")

    print("\n[2] 动机-音色绑定记录（同 motif 应始终同音色）")
    motif_timbres = {}
    for r in records:
        motif_timbres.setdefault(r["motif"], set()).add(r["timbre"])
    for m, ts in sorted(motif_timbres.items()):
        print(f"    {m}: 音色={sorted(ts)}  出现 {sum(1 for r in records if r['motif'] == m)} 段")
    check("同一动机不换音色（每个 motif 仅 1 种音色）", all(len(ts) == 1 for ts in motif_timbres.values()))

    print("\n[3] 节奏收放（禁止全程塞满）")
    densities = [r["density_target"] for r in records]
    drums = [r["drums_per_bar"] for r in records]
    print(f"    密度目标: min={min(densities):.2f} max={max(densities):.2f} 跨度={max(densities)-min(densities):.2f}")
    print(f"    实际鼓密度: min={min(drums):.2f} max={max(drums):.2f} 跨度={max(drums)-min(drums):.2f}")
    check("密度目标存在明显收放（跨度 >= 0.4）", max(densities) - min(densities) >= 0.4,
          f"span={max(densities)-min(densities):.2f}")
    check("实际鼓密度存在收放（跨度 >= 2 音符/小节）", max(drums) - min(drums) >= 2.0,
          f"span={max(drums)-min(drums):.2f}")
    check("存在低密度呼吸段（某段鼓密度 < 峰值 60%）", min(drums) < max(drums) * 0.6,
          f"min={min(drums):.2f} peak={max(drums):.2f}")

    print("\n[4] 阶段覆盖（起承转合）")
    stages = {r["stage"] for r in records}
    need = {"intro", "build", "peak", "breath", "build2", "outro"}
    print(f"    覆盖阶段: {sorted(stages)}")
    check("6 个阶段全部覆盖", need.issubset(stages), f"missing={need - stages}")

    print("\n[5] 确定性复现（同 seed 两次结果一致）")
    rec2, _, _ = run(SEED)
    same = [(a["bars"], a["stage"], a["motif"], a["timbre"], a["density_target"]) for a in records] == \
           [(b["bars"], b["stage"], b["motif"], b["timbre"], b["density_target"]) for b in rec2]
    print(f"    两次运行段落/动机/音色/密度完全一致: {same}")
    check("固定 seed 可稳定复现", same)

    print("\n[6] 音色使用记录")
    for r in ctx.summary()["timbre_history"]:
        print(f"    小节 {r['bar']}: {r['from_timbre']} -> {r['to_timbre']}")
    print(f"    接力次数: {len(ctx.summary()['timbre_history'])}")

    print("\n" + "=" * 86)
    print(f"RESULT: {'ALL PASS' if not FAILS else 'FAIL -> ' + ', '.join(FAILS)}")
    print("=" * 86)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
