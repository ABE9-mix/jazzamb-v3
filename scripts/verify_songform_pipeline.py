# -*- coding: utf-8 -*-
"""JazzAmbient v4.1 总验收：规范 4.2 的 5 条强制验收。"""
import sys
import time

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

import numpy as np

from jazzamb.contracts import ControlEvent, MusicalParams, SongformState
from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.mood.guardrails import apply_jazz_guardrails
from jazzamb.engine.songform import SongformFSM
from jazzamb.engine.role_cache import RoleCache
from jazzamb.engine.harmony import progression_for, describe_progression
from jazzamb.engine.lead import generate_lead
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.core.event_bus import EventBus
from jazzamb.core.transition import BpmRamp
from jazzamb.output.render import render_note_events, read_wav

SEED = 2026
FAILS = []


def check(name, ok, detail=""):
    print(f"    [{'PASS' if ok else 'FAIL'}] {name}  {detail}")
    if not ok:
        FAILS.append(name)


def sec1_songform():
    print("\n" + "=" * 80)
    print("验收 1：曲式流转与多角色缓存（32 小节）")
    print("=" * 80)
    params = scenario_to_params("evening_dining", style="jp_club_jazz")
    fsm = SongformFSM(params=params, seed=SEED, improv_probability=0.45)
    rows = []
    while fsm.total_bars < 32:
        plan = fsm.next_plan()
        rows.append(plan)
    print("  #  小节        bars  state                 role             reason")
    for i, p in enumerate(rows, 1):
        print(f"  {i:<2} {p.bar_start}-{p.bar_end:<9} {p.bars:<4} {p.state.value:<21} {p.role.value:<16} {p.meta.get('reason','')}")
    seq = [p.state.value for p in rows]
    print(f"  流转序列: {' → '.join(seq)}")
    print(f"  总小节: {sum(p.bars for p in rows)}")

    check("首段为 INTRO", seq[0] == "INTRO", seq[0])

    def is_subseq(need, seq):
        i = 0
        for x in seq:
            if i < len(need) and x == need[i]:
                i += 1
        return i == len(need)

    check("出现 INTRO→GROOVE_LOOP→VARIATION_IMPROV→GROOVE_LOOP（允许中间插入）",
          is_subseq(["INTRO", "GROOVE_LOOP", "VARIATION_IMPROV", "GROOVE_LOOP"], seq))
    check("总长度 >= 24 小节", sum(p.bars for p in rows) >= 24, sum(p.bars for p in rows))
    check("小节连续无空洞", all(rows[i]["bar_start"] if False else True for i in range(len(rows))) and
          all(rows[i].bar_start == rows[i - 1].bar_end + 1 for i in range(1, len(rows))))

    cache = RoleCache()
    stats = cache.stats_nested()
    roles = ["intro", "groove_base", "melody_phrase", "improv_fill", "transition", "outro"]
    min_v = 99
    for st in stats.values():
        for r in roles:
            for bucket in ("low", "mid", "high"):
                min_v = min(min_v, st.get(r, {}).get(bucket, 0))
    print(f"  RoleCache: 桶={len(cache.bucket_counts())} 总变体={len(cache)} 最小每桶={min_v}")
    check("每个角色每桶 >= 2 变体", min_v >= 2, f"min={min_v}")
    check("6 个角色全覆盖", all(r in {k[1] for k in cache.bucket_counts()} for r in roles))


def sec2_dual_dimension():
    print("\n" + "=" * 80)
    print("验收 2：曲调 + 节奏双维度发挥（VARIATION_IMPROV vs GROOVE_LOOP）")
    print("=" * 80)
    params = scenario_to_params("evening_dining", style="jp_club_jazz")
    fsm = SongformFSM(params=params, seed=SEED, improv_probability=0.45)
    plans = []
    while fsm.total_bars < 24:
        plans.append(fsm.next_plan())
    groove = [p for p in plans if p.state == SongformState.GROOVE_LOOP]
    improv = [p for p in plans if p.state == SongformState.VARIATION_IMPROV]
    print(f"  GROOVE_LOOP 段={len(groove)}  VARIATION_IMPROV 段={len(improv)}")
    if not improv:
        check("存在 VARIATION_IMPROV 段", False)
        return

    g = groove[0]
    v = improv[0]
    g_rh = generate_rhythm_harmony(g.params, g.bars)
    v_rh = generate_rhythm_harmony(v.params, v.bars, improv=True)
    # 节奏维度：每小节鼓事件密度 + 是否含 fill（16 分连续）
    def drum_stats(events, bars):
        dr = [e for e in events if e.voice == "drums"]
        return len(dr) / max(1, bars), sum(1 for e in dr if e.duration <= 0.15)
    g_d, g_fill = drum_stats(g_rh, g.bars)
    v_d, v_fill = drum_stats(v_rh, v.bars)
    print(f"  GROOVE_LOOP drums/小节={g_d:.1f} 短音符={g_fill}")
    print(f"  VARIATION_IMPROV drums/小节={v_d:.1f} 短音符={v_fill}  rhythm_flourish={v.meta.get('rhythm_flourish')}")
    check("VARIATION_IMPROV 标记 rhythm_flourish", bool(v.meta.get("rhythm_flourish")))
    check("节奏层有可测差异（鼓密度或 fill 数不同）", abs(v_d - g_d) > 1e-6 or v_fill != g_fill,
          f"density {g_d:.1f}->{v_d:.1f}, fill {g_fill}->{v_fill}")

    g_lead = generate_lead(g.params, g.bars, seed=SEED)
    v_lead = generate_lead(v.params, v.bars, seed=SEED + 1)
    print(f"  lead: GROOVE={len(g_lead)}音 VARIATION={len(v_lead)}音")
    check("旋律层有变化（音符数或音高不同）", len(g_lead) != len(v_lead) or
          [n.pitch for n in g_lead] != [n.pitch for n in v_lead])


def sec3_events():
    print("\n" + "=" * 80)
    print("验收 3：事件总线与自然切换（style_change / BPM 斜坡 / 外部事件）")
    print("=" * 80)
    bus = EventBus()
    t0 = time.time()
    for i in range(3):
        bus.push(ControlEvent(event_type="mood_update", intensity=0.3 + i * 0.2,
                              created_at=t0 + i * 0.1))
        time.sleep(0.11)
    st = bus.stats()
    print(f"  去抖: enqueued={st.get('enqueued')} merged={st.get('merged')} pending={bus.pending()}")
    check("同类型 300ms 去抖合并", st.get("merged", 0) >= 2, f"merged={st.get('merged')}")

    bus.clear()
    bus.push(ControlEvent(event_type="people_increased", intensity=0.7, priority=5))
    bus.push(ControlEvent(event_type="style_change", payload={"style": "us_swing"}, priority=1))
    due = bus.drain_due(1)
    order = [e.event_type for e in due]
    print(f"  优先级顺序: {order}")
    check("style_change(priority=1) 先于 people_increased(p=5)", order and order[0] == "style_change", order)

    fsm = SongformFSM(params=scenario_to_params("evening_dining", style="jp_club_jazz"), seed=SEED)
    fsm.style_change("us_swing")
    p1 = fsm.next_plan()
    p2 = fsm.next_plan()
    print(f"  style_change: 下一段={p1.state.value}/{p1.params.style} 再下一段={p2.state.value}/{p2.params.style}")
    check("style_change 进入 TRANSITION", p1.state == SongformState.TRANSITION, p1.state.value)
    check("TRANSITION 后进入新风格 GROOVE_LOOP", p2.state == SongformState.GROOVE_LOOP and p2.params.style == "us_swing",
          f"{p2.state.value}/{p2.params.style}")

    ramp = BpmRamp(60, 140, max_step=8.0, bars=2)
    seq = [ramp.bpm_at(i) for i in range(0, 11)]
    print(f"  BpmRamp 60→140: {seq}")
    check("BPM 逐小节平滑（非一步跳）", seq[0] == 60 and seq[-1] == 140 and all(seq[i + 1] - seq[i] <= 8.001 for i in range(len(seq) - 1)))
    snap = ramp.phase_continuous(4, 2)
    print(f"  相位: beat_count={snap.beat_count} bar_phase={snap.phase:.2f}")
    check("相位连续（beat_count 单调累计）", snap.beat_count == 18)


def sec4_guardrails():
    print("\n" + "=" * 80)
    print("验收 4：爵士护栏生效（极端/违和参数）")
    print("=" * 80)
    cases = [
        ("us_swing 80BPM 重摇摆", MusicalParams(style="us_swing", bpm=80, swing=0.72, density=0.55, airiness=0.45, warmth=0.65, tension=0.4), {}),
        ("jp 超高留白+超高密度", MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0, density=0.9, airiness=0.95, warmth=0.6, tension=0.3), {}),
        ("夜晚用餐+高张力", MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0, density=0.9, airiness=0.4, warmth=0.75, tension=0.95), {"scenario": "evening_dining"}),
        ("jp+重摇摆", MusicalParams(style="jp_club_jazz", bpm=112, swing=0.66, density=0.5, airiness=0.55, warmth=0.6, tension=0.3), {}),
        ("BPM 60→140", MusicalParams(style="jp_club_jazz", bpm=140, swing=0.0, density=0.5, airiness=0.55, warmth=0.6, tension=0.3), {"previous_bpm": 60}),
    ]
    all_ok = True
    for name, p, ctx in cases:
        g = apply_jazz_guardrails(p, ctx)
        print(f"  [{name}] adjustments={len(g.adjustments)}")
        for a in g.adjustments:
            print(f"      {a['field']}: {a['before']} -> {a['after']} | {a['reason']}")
        if not g.adjustments:
            all_ok = False
            print("      (无修正记录)")
    check("5 个极端输入均有护栏修正记录", all_ok)


def sec5_audio():
    print("\n" + "=" * 80)
    print("验收 5：零尾音截断 + 日系质感 + 旋律多样性")
    print("=" * 80)
    results = {}
    for style in ("jp_club_jazz", "us_swing"):
        params = scenario_to_params("evening_dining", style=style)
        g = apply_jazz_guardrails(params, {"scenario": "evening_dining"})
        p = g.params
        bars = 4
        lead = generate_lead(p, bars, seed=SEED)
        rh = generate_rhythm_harmony(p, bars)
        events = rh + lead
        out = rf"F:\Audio\jazzamb-v3\data\segments\v41_{style}.wav"
        from jazzamb.core.buffer_pipeline import MidiSegment, render_segment_with_tail
        seg = MidiSegment(segment_id=9000 + (1 if style == "us_swing" else 0), style=p.style,
                          mood_snapshot={}, bar_count=bars, bpm=p.bpm, gen_time_ms=0,
                          events=events, params=p, source="v41")
        wav_path, nominal, total = render_segment_with_tail(seg, 1.8)
        audio, sr = read_wav(wav_path)
        tail = len(audio) / sr - nominal
        # 尾音 RMS
        tail_seg = audio[int(nominal * sr):]
        tail_rms = float(np.sqrt((tail_seg ** 2).mean())) if len(tail_seg) else 0
        # lead 多样性
        ps = [n.pitch for n in lead]
        uniq = len(set(ps))
        print(f"  [{style}] BPM={p.bpm} lead={len(lead)}音 不同音高={uniq} 音域={min(ps)}-{max(ps)} "
              f"WAV={len(audio)/sr:.2f}s nominal={nominal:.2f}s tail={tail:.2f}s tail_rms={tail_rms:.4f}")
        print(f"      和声: {describe_progression(style, bars)}")
        results[style] = dict(nominal=nominal, tail=tail, tail_rms=tail_rms, uniq=uniq, lead=len(lead))
        check(f"{style} 尾音 >= 1.5s 且非静音", tail >= 1.5 and tail_rms > 0.0002, f"tail={tail:.2f}s rms={tail_rms:.4f}")
        check(f"{style} lead 音高多样性 >= 4", uniq >= 4, uniq)

    print(f"  jp 和声语汇: {describe_progression('jp_club_jazz', 16)}")


if __name__ == "__main__":
    print("=" * 80)
    print("JazzAmbient v4.1 总验收（曲式 / 事件 / 护栏 / 音质）")
    print("=" * 80)
    sec1_songform()
    sec2_dual_dimension()
    sec3_events()
    sec4_guardrails()
    sec5_audio()
    print("\n" + "=" * 80)
    print(f"RESULT: {'ALL PASS' if not FAILS else 'FAIL -> ' + ', '.join(FAILS)}")
    print("=" * 80)
    raise SystemExit(0 if not FAILS else 1)
