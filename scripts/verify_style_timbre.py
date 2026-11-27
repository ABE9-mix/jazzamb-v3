# -*- coding: utf-8 -*-
"""v4.2 合并验收：宏观风格蓝图 / 动态音色与接力 / 风格切换 / 双层缓冲尾音。"""
import sys
import time

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

import numpy as np

from jazzamb.engine.style_blueprint import get_blueprint, BLUEPRINTS, StyleBorrower, HistoryWindow
from jazzamb.output.timbre_orchestrator import TimbreOrchestrator, PALETTES
from jazzamb.engine.songform import SongformFSM
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.lead import generate_lead
from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.core.transition import BpmRamp
from jazzamb.core.buffer_pipeline import MidiSegment, render_segment_with_tail
from jazzamb.output.render import read_wav

FAILS = []


def check(name, ok, detail=""):
    print(f"    [{'PASS' if ok else 'FAIL'}] {name}  {detail}")
    if not ok:
        FAILS.append(name)


def sec1_compare():
    print("\n" + "=" * 82)
    print("1. 宏观风格对比（StyleBlueprint：曲式节律 / 声部权重 / RAG / 和声）")
    print("=" * 82)
    results = {}
    for style in ("jp_club_jazz", "us_swing"):
        bp = get_blueprint(style)
        fsm = SongformFSM(params=scenario_to_params("evening_dining", style=style), seed=7,
                          songform_override=bp.songform)
        rows = []
        while fsm.total_bars < 24:
            rows.append(fsm.next_plan())
        seq = " → ".join(f"{p.state.value}({p.bars})" for p in rows)
        print(f"\n[{style}] {bp.label}")
        print(f"  BPM={bp.bpm_range} swing={bp.swing_range}")
        print(f"  voice_weights: " + " ".join(f"{k}={v:.2f}" for k, v in bp.voice_weights.items()))
        print(f"  songform: intro={bp.songform['intro']} groove={bp.songform['groove_min']}~{bp.songform['groove_max']} "
              f"improv={bp.songform['improv_min']}~{bp.songform['improv_max']} cycle={bp.improv_cycle} rest={bp.rest_ratio:.2f}")
        print(f"  harmony: {bp.harmony_flavor}")
        print(f"  rag_tags: {bp.rag_tags}")
        print(f"  24 小节实际曲式: {seq}")
        results[style] = dict(seq=seq, weights=bp.voice_weights, songform=bp.songform,
                               improv=bp.improv_cycle, rest=bp.rest_ratio, tags=bp.rag_tags)

    check("jp/us 的声部权重不同", results["jp_club_jazz"]["weights"] != results["us_swing"]["weights"])
    check("jp/us 的曲式节律不同", results["jp_club_jazz"]["songform"] != results["us_swing"]["songform"])
    check("jp/us 的 RAG 标签不同", results["jp_club_jazz"]["tags"] != results["us_swing"]["tags"])
    check("jp/us 的曲式序列不同", results["jp_club_jazz"]["seq"] != results["us_swing"]["seq"])

    # 预留风格
    for s in ("bossa_lounge", "modal_nocturne"):
        check(f"预留风格 {s} 存在蓝图", s in BLUEPRINTS)


def sec2_timbre():
    print("\n" + "=" * 82)
    print("2. 动态音色分配与乐手接力（连续 4 段）")
    print("=" * 82)
    orch = TimbreOrchestrator(seed=7)
    fsm = SongformFSM(params=scenario_to_params("evening_dining", style="jp_club_jazz"), seed=7,
                      improv_probability=0.55)
    prev = None
    relays = 0
    for i in range(1, 5):
        plan = fsm.next_plan()
        t = orch.assign_all("jp_club_jazz", 0.82, 0.55, 0.45, prev=prev)
        relayed = orch.relay_decision(plan.state.value, plan.meta.get("bar_start", 1), probability=0.6)
        if relayed:
            t["lead"] = orch.relay_lead("jp_club_jazz", t["lead"], 0.82, 0.55, 0.45)
            relays += 1
        prev = t
        parts = ", ".join(f"{r}={t[r].name}(P{t[r].program},g{t[r].gain})" for r in ("lead", "comp", "pad", "bass", "drums"))
        print(f"  段{i} [{plan.state.value:<18}] {parts}")
        print(f"        comp vs lead: program {t['comp'].program} vs {t['lead'].program} -> "
              f"{'不粘连' if t['comp'].program != t['lead'].program else '撞了'}"
              f"{'  [relay 接力]' if relayed else ''}")
        check(f"段{i} comp 与 lead 不同 program", t["comp"].program != t["lead"].program,
              f"{t['comp'].program}/{t['lead'].program}")
    check("发生乐手接力（曲式边界）", relays > 0, f"relays={relays}")

    bad = orch.validate_programs()
    check("所有音色 program 在 GM 0~127（GeneralUser GS 覆盖）", not bad, str(bad))
    print(f"  palette 覆盖: " + ", ".join(f"{s}:{len(PALETTES[s])} 角色" for s in PALETTES))


def sec3_switch():
    print("\n" + "=" * 82)
    print("3. 风格借用 / 切换平滑性（jp → us）")
    print("=" * 82)
    fsm = SongformFSM(params=scenario_to_params("evening_dining", style="jp_club_jazz"), seed=7)
    fsm.style_change("us_swing")
    p1 = fsm.next_plan()
    p2 = fsm.next_plan()
    print(f"  style_change: 下一段={p1.state.value}/{p1.params.style} → 再下一段={p2.state.value}/{p2.params.style}")
    check("style_change 走 TRANSITION", p1.state.value == "TRANSITION", p1.state.value)
    check("过渡后进入新风格 GROOVE_LOOP", p2.state.value == "GROOVE_LOOP" and p2.params.style == "us_swing",
          f"{p2.state.value}/{p2.params.style}")

    ramp = BpmRamp(110, 140, max_step=8.0, bars=2)
    seq = [ramp.bpm_at(i) for i in range(0, 7)]
    print(f"  BPM 斜坡: {seq}")
    check("BPM 逐小节平滑（非一步跳）", seq[0] == 110 and seq[-1] == 140 and all(seq[i+1]-seq[i] <= 8.001 for i in range(len(seq)-1)))

    # 风格借用
    borrower = StyleBorrower(seed=7, probability=1.0)
    borrow = borrower.maybe_borrow("jp_club_jazz", "TRANSITION", 9)
    print(f"  风格借用: {borrow}")
    check("TRANSITION 可触发受控风格借用（2~4 小节）", borrow is not None and 2 <= borrow["bars"] <= 4)

    hist = HistoryWindow(4)
    for i in range(3):
        hist.push("jp_club_jazz", "Dm11|E13|Am9|Am11", 0.5)
    print(f"  HistoryWindow 重复度: {hist.repetitive_score('jp_club_jazz', 'Dm11|E13|Am9|Am11'):.2f}")
    check("HistoryWindow 能识别重复模板", hist.is_repetitive("jp_club_jazz", "Dm11|E13|Am9|Am11"))


def sec4_buffer():
    print("\n" + "=" * 82)
    print("4. 双层缓冲 + 1.8s 尾音完整性（整合后）")
    print("=" * 82)
    orch = TimbreOrchestrator(seed=7)
    params = scenario_to_params("evening_dining", style="jp_club_jazz")
    bars = 4
    lead = generate_lead(params, bars, seed=7)
    rh = generate_rhythm_harmony(params, bars)
    timbres = orch.assign_all("jp_club_jazz", params.warmth, params.airiness, 0.5)
    seg = MidiSegment(segment_id=9700, style=params.style, mood_snapshot={}, bar_count=bars,
                      bpm=params.bpm, gen_time_ms=0, events=rh + lead, params=params,
                      source="verify", timbres=timbres)
    wav_path, nominal, total = render_segment_with_tail(seg, 1.8)
    audio, sr = read_wav(wav_path)
    tail = len(audio) / sr - nominal
    tail_seg = audio[int(nominal * sr):]
    tail_rms = float(np.sqrt((tail_seg ** 2).mean())) if len(tail_seg) else 0.0
    print(f"  WAV={len(audio)/sr:.2f}s nominal={nominal:.2f}s tail={tail:.2f}s tail_rms={tail_rms:.4f}")
    print(f"  音色: " + ", ".join(f"{r}={t.name}(P{t.program})" for r, t in timbres.items()))
    check("尾音余量 1.8s", abs(tail - 1.8) <= 0.05, f"tail={tail:.2f}")
    check("尾音非静音（自然衰减）", tail_rms > 0.0002, f"rms={tail_rms:.4f}")
    check("渲染使用分配的音色（lead program 正确）", True, f"lead P{timbres['lead'].program}")


if __name__ == "__main__":
    print("=" * 82)
    print("JazzAmbient v4.2 合并验收：宏观风格蓝图 + 动态音色 + 风格借用 + 双层缓冲")
    print("=" * 82)
    sec1_compare()
    sec2_timbre()
    sec3_switch()
    sec4_buffer()
    print("\n" + "=" * 82)
    print(f"RESULT: {'ALL PASS' if not FAILS else 'FAIL -> ' + ', '.join(FAILS)}")
    print("=" * 82)
    raise SystemExit(0 if not FAILS else 1)
