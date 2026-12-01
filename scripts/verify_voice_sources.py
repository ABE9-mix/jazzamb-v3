# -*- coding: utf-8 -*-
"""P0-2 验收：Transformer 声部使用率 + 统计指标 + 新旧版 A/B WAV 导出。

做四件事：

  1. 用真实后端（``backend="transformer"``）跑一遍 72 小节 ``ArrangementPlan``，
     打印**每个 stem** 的 ``(section, stage, role, source, events, events/bar)``；
  2. 统计 ``transformer 占比``（目标 >= 80%）与 ``generate_full`` 实际调用次数
     （必须 == 段数，证明 P0-2 没有增加推理次数）。分母只算**有声 stem**：
     ``us_swing`` 的 pad 模型与 RAG 都给不出音符，那种空 stem 不算「被丢弃的
     Transformer 产出」；
  3. 用与 ``scripts/verify_gate2.py`` **同一套**统计函数（鼓点密度带 / 低音统计 /
     起点落位 / 鼓组整拍占比）验算 Transformer 产出，证明 Gate2 新阈值对两种声部
     来源都成立（不放水，也不认死 RAG 模板）。统计域按「该声部真正在场的段」计算，
     不会被 intro/breath 这类本来就没有鼓的段落稀释；
  4. ``--ab`` 时导出 jp / us 各 1 段 32 小节的**旧版 vs 新版**对比 WAV 到
     ``data/segments/ab_test/``：
        旧版 = comp/pad 来自 Transformer，lead 仅 peak/build2 用 Transformer，
               其余（intro/build/breath/outro 的 lead、drums、bass）走 RAG；
        新版 = 五个声部全段优先 Transformer（P0-2 生效后的真实产物）。
     两版共用同一份 ``generate_full`` 缓存，**不额外采样**。

运行：
  python scripts\\verify_voice_sources.py            # 只做 1~3
  python scripts\\verify_voice_sources.py --ab        # 附带 A/B WAV 导出

注意：本脚本会加载 446 MB 模型，运行前必须确保没有第二个加载模型的进程
（``serve.py`` / ``motif_server.py`` 若在跑，先停掉，跑完再拉起）。
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

import numpy as np                                                    # noqa: E402

from jazzamb.contracts import MusicalParams, NoteEvent                 # noqa: E402
from jazzamb.engine.arrangement import (                               # noqa: E402
    ArrangementGenerator,
    build_arrangement,
)
from jazzamb.core.stem_rack import _PROG, read_wav, render_stem        # noqa: E402
from jazzamb.output.render import write_wav                            # noqa: E402
# 与 Gate2 共用同一套统计口径（阈值只在一个地方维护）
import scripts.verify_gate2 as gate2                                   # noqa: E402

TOTAL_BARS = 72
AB_BARS = 32
AB_DIR = ROOT / "data" / "segments" / "ab_test"
LANES = ("lead", "comp", "bass", "drums", "pad")
RESULTS: List[tuple] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"：{detail}" if detail else ""))
    RESULTS.append((name, bool(ok), detail))
    return bool(ok)


def section(title: str) -> None:
    print()
    print("=" * 92)
    print(title)
    print("=" * 92)


def _params(style: str) -> MusicalParams:
    """与 serve 的典型参数一致（jp 114 / us 138），并经护栏后仍合法。"""
    if style == "us_swing":
        return MusicalParams(style=style, bpm=138, swing=0.66, density=0.55,
                             airiness=0.50, warmth=0.60, tension=0.30, bars_per_segment=4)
    return MusicalParams(style=style, bpm=114, swing=0.0, density=0.50,
                         airiness=0.55, warmth=0.60, tension=0.30, bars_per_segment=4)


# --------------------------------------------------------------------------- #
# 1~2) 72 小节 plan：每个 stem 的来源与事件数
# --------------------------------------------------------------------------- #
def collect_plan(style: str, bars: int = TOTAL_BARS) -> dict:
    """跑一遍 plan，只生成事件不渲染（渲染留给 A/B 那一节）。"""
    params = _params(style)
    plan = build_arrangement(style, params, bars)
    gen = ArrangementGenerator(plan, seed=None, backend="transformer")
    rows: List[dict] = []
    for sec in plan.sections:
        for role in sec.active_roles:
            events = gen._events_for(sec, role)
            source = gen.stem_sources.get((sec.index, role), "rag")
            detail = gen.stem_details.get((sec.index, role), {})
            rows.append(dict(section=sec.index, stage=sec.stage, bars=sec.bars,
                             role=role, source=source, events=len(events),
                             fallback=detail.get("fallback", ""),
                             per_bar=len(events) / sec.bars if sec.bars else 0.0,
                             items=events))
    return dict(style=style, params=params, plan=plan, gen=gen, rows=rows)


def report_plan(info: dict) -> dict:
    style = info["style"]
    plan, gen, rows = info["plan"], info["gen"], info["rows"]
    print(f"  风格 {style}: {len(plan.sections)} 段 / {plan.total_bars} 小节 / {len(rows)} 个 stem")
    print(f"  {'sec':<4}{'stage':<9}{'bars':<5}{'role':<7}{'source':<13}{'events':<7}{'ev/bar':<8}"
          f"{'模型覆盖':<9}{'RAG补齐':<8}回落")
    for r in rows:
        d = gen.stem_details.get((r["section"], r["role"]), {}) or {}
        cov = d.get("covered_bars")
        gap = d.get("gap_bars")
        cov_txt = f"{cov}/{r['bars']}" if cov is not None else "-"
        print(f"  {r['section']:<4}{r['stage']:<9}{r['bars']:<5}{r['role']:<7}"
              f"{r['source']:<13}{r['events']:<7}{r['per_bar']:<8.2f}"
              f"{cov_txt:<9}{(str(gap) if gap is not None else '-'):<8}{r['fallback']}")
    summary = gen.source_summary()
    audible = [r for r in rows if r["events"] > 0]
    audible_tf = sum(1 for r in audible if r["source"] == "transformer")
    audible_ratio = audible_tf / len(audible) if audible else 0.0
    by_role: Dict[str, Counter] = defaultdict(Counter)
    audible_by_role: Dict[str, Counter] = defaultdict(Counter)
    reasons_by_role: Dict[str, List[tuple]] = defaultdict(list)
    for r in rows:
        by_role[r["role"]][r["source"]] += 1
        if r["events"] > 0:
            audible_by_role[r["role"]][r["source"]] += 1
        if r["source"] == "rag" and r["events"] > 0:
            d = gen.stem_details.get((r["section"], r["role"]), {}) or {}
            reasons_by_role[r["role"]].append((r["stage"], d.get("fallback", "unknown")))
    print(f"  ---- 来源汇总（全部 stem）: transformer {summary['transformer']}/{summary['total']} "
          f"= {summary['ratio'] * 100:.1f}%  rag={summary['rag']}  "
          f"generate_full 调用={summary['full_sample_count']}（段数={len(plan.sections)}）")
    print(f"  ---- 来源汇总（有声 stem）: transformer {audible_tf}/{len(audible)} "
          f"= {audible_ratio * 100:.1f}%  "
          f"（空 stem {len(rows) - len(audible)} 个：模型与 RAG 都没有该声部音符）")
    print(f"  ---- 模型素材覆盖小节 {summary['covered_bars']} 个，RAG 补齐 {summary['gap_bars']} 个 "
          f"（模型单次只弹约 7 小节，超出部分不补就是静音）")
    for role in ("lead", "comp", "bass", "drums", "pad"):
        if role not in by_role:
            continue
        c, a = by_role[role], audible_by_role.get(role, Counter())
        tot, aud = sum(c.values()), sum(a.values())
        aud_ratio = (a.get("transformer", 0) / aud) if aud else 0.0
        print(f"       {role:<6}: 段 {tot}（有声 {aud}）  transformer {a.get('transformer', 0)}"
              f"/{aud} = {aud_ratio * 100:.0f}%  rag {a.get('rag', 0)}"
              + ("  ← 该风格模型无此声部" if aud == 0 else ""))
    return dict(summary=summary, audible=dict(n=len(audible), transformer=audible_tf,
                                              ratio=audible_ratio),
                by_role={k: dict(v) for k, v in by_role.items()},
                audible_by_role={k: dict(v) for k, v in audible_by_role.items()},
                reasons_by_role={k: list(v) for k, v in reasons_by_role.items()})


# --------------------------------------------------------------------------- #
# 3) Gate2 同款统计指标在 Transformer 产出上的表现
# --------------------------------------------------------------------------- #
def _role_rows(rows: Sequence[dict], role: str) -> List[dict]:
    return [r for r in rows if r["role"] == role]


def _drum_stats(rows: Sequence[dict], plan) -> dict:
    """只在「有鼓的段」内统计鼓点密度（intro/breath 本来没有鼓，不该被算成空小节）。"""
    per_bar: List[int] = []
    for r in _role_rows(rows, "drums"):
        sec = plan.sections[r["section"]]
        per_bar.extend(gate2.per_bar_counts(r["items"], "drums", sec.bars))
    if not per_bar:
        return dict(mean=0.0, min=0, max=0, empty_ratio=1.0, per_bar=[])
    return dict(mean=sum(per_bar) / len(per_bar), min=min(per_bar), max=max(per_bar),
                empty_ratio=sum(1 for c in per_bar if c == 0) / len(per_bar),
                per_bar=per_bar)


def _bass_stats(rows: Sequence[dict], plan) -> dict:
    notes = sorted((e for r in _role_rows(rows, "bass") for e in r["items"]),
                   key=lambda e: e.beat)
    bars = sum(plan.sections[r["section"]].bars for r in _role_rows(rows, "bass"))
    if not notes or not bars:
        return dict(per_bar=0.0, pitch_lo=0, pitch_hi=0, in_range=0.0,
                    interval_mean=0.0, leap_ratio=1.0, notes=0)
    pitches = [n.pitch for n in notes]
    intervals = [abs(pitches[i + 1] - pitches[i]) for i in range(len(pitches) - 1)]
    leaps = [i for i in intervals if i > 12]
    return dict(per_bar=len(notes) / bars,
                pitch_lo=min(pitches), pitch_hi=max(pitches),
                in_range=sum(1 for p in pitches if gate2.BASS_PITCH_LO <= p <= gate2.BASS_PITCH_HI) / len(pitches),
                interval_mean=(sum(intervals) / len(intervals)) if intervals else 0.0,
                leap_ratio=(len(leaps) / len(intervals)) if intervals else 1.0,
                notes=len(notes))


def report_stats(info: dict) -> None:
    plan, rows = info["plan"], info["rows"]
    all_events = [e for r in rows for e in r["items"]]
    drums = [e for r in _role_rows(rows, "drums") for e in r["items"]]
    drum_stats = _drum_stats(rows, plan)
    bass_stats = _bass_stats(rows, plan)
    onset = gate2.onset_grid_stats(all_events)
    drum_onset = gate2.onset_grid_stats(drums)
    lead_onset = gate2.onset_grid_stats([e for r in _role_rows(rows, "lead") for e in r["items"]])
    pad_notes = [e for r in _role_rows(rows, "pad") for e in r["items"]]

    print(f"  每小节鼓点（只在有鼓的段内统计）：均值 {drum_stats['mean']:.2f}"
          f"（带 {gate2.DRUM_PER_BAR_MIN}~{gate2.DRUM_PER_BAR_MAX}）"
          f" min/max={drum_stats['min']}/{drum_stats['max']} "
          f"空小节 {drum_stats['empty_ratio'] * 100:.0f}%")
    print(f"  低音：{bass_stats['per_bar']:.2f} 音/小节 音域 {bass_stats['pitch_lo']}.."
          f"{bass_stats['pitch_hi']}（{bass_stats['in_range'] * 100:.0f}% 在 "
          f"{gate2.BASS_PITCH_LO}..{gate2.BASS_PITCH_HI}） 平均音程 "
          f"{bass_stats['interval_mean']:.2f} 大跳 {bass_stats['leap_ratio'] * 100:.1f}%")
    print(f"  起点落位（全部声部）：残差 {onset['residual_mean']:.4f} 拍 "
          f"网格合规 {onset['compliance'] * 100:.1f}% 整拍 {onset['on_beat'] * 100:.1f}% "
          f"三连音后半拍 {onset['offbeat'] * 100:.1f}%")
    print(f"  鼓声部：整拍 {drum_onset['on_beat'] * 100:.1f}% 切分 "
          f"{drum_onset['syncopation'] * 100:.1f}% 16 分切分 {drum_onset['sixteenth'] * 100:.1f}%")
    print(f"  lead 声部：残差 {lead_onset['residual_mean']:.4f} 拍 "
          f"整拍 {lead_onset['on_beat'] * 100:.1f}%  音符 "
          f"{len([e for r in _role_rows(rows, 'lead') for e in r['items']])}")
    print(f"  pad 音符 {len(pad_notes)} 个，最短 {min((e.duration for e in pad_notes), default=0.0):.2f} 拍")

    ok, detail = gate2.drum_density_ok(drum_stats)
    check("Gate2 阈值｜鼓点密度带（Transformer 产出）", ok, detail)
    ok, detail = gate2.bass_range_ok(bass_stats)
    check("Gate2 阈值｜低音密度 + 音域（Transformer 产出）", ok, detail)
    ok, detail = gate2.bass_interval_ok(bass_stats)
    check("Gate2 阈值｜低音音程分布（Transformer 产出）", ok, detail)
    ok, detail = gate2.onset_grid_ok(onset)
    check("Gate2 阈值｜起点落位统计（Transformer 产出）", ok, detail)
    ok, detail = gate2.drum_offbeat_ok(drum_onset)
    check("Gate2 阈值｜鼓组整拍/切分占比（Transformer 产出）", ok, detail)
    # P0-2 新增：模型同时产出 comp / lead，必须仍按不同 GM program 渲染（不能混成一条）
    check("comp / lead 渲染 program 不同",
          _PROG["comp"] != _PROG["lead"],
          f"comp={_PROG['comp']} lead={_PROG['lead']} bass={_PROG['bass']} "
          f"pad={_PROG['pad']} drums={_PROG['drums']}(is_drum)")


# --------------------------------------------------------------------------- #
# 4) A/B 导出：旧版（comp/pad + peak lead）vs 新版（全声部 Transformer）
# --------------------------------------------------------------------------- #
def old_voice_events(gen: ArrangementGenerator, sec, role: str) -> List[NoteEvent]:
    """P0-2 之前的行为（复刻 arrangement.py 旧版 _events_for）。"""
    need_full = (role in ("comp", "pad")
                 or (role == "lead" and sec.stage in ("peak", "build2")))
    full = gen._full_voices(sec) if need_full else None
    if role == "lead":
        use_tf = full is not None and sec.stage in ("peak", "build2")
        ev = full.get("lead") if use_tf else None
        if ev:
            return gen._polish_lead(ev, sec)
        from jazzamb.engine.lead import generate_lead
        return gen._polish_lead(generate_lead(gen.plan.params, sec.bars,
                                              seed=gen.rng.randint(0, 10 ** 6)), sec)
    if role in ("comp", "pad") and full is not None:
        ev = full.get(role) or []
        if ev:
            return ev
    return gen._rag_rhythm(sec, role)


def _shift(events: Sequence[NoteEvent], beat_offset: float) -> List[NoteEvent]:
    return [NoteEvent(e.beat + beat_offset, e.pitch, e.duration, e.velocity, e.bus, e.voice)
            for e in events]


def _timeline_events(gen: ArrangementGenerator, plan, use_new: bool
                     ) -> Dict[str, List[NoteEvent]]:
    """整段（AB_BARS 小节）每个声部一份扁平事件表（beat 已加小节偏移）。"""
    out: Dict[str, List[NoteEvent]] = {r: [] for r in LANES}
    for sec in plan.sections:
        offset = (sec.bar_start - 1) * 4.0
        for role in sec.active_roles:
            events = gen._events_for(sec, role) if use_new else old_voice_events(gen, sec, role)
            out[role].extend(_shift(events, offset))
    for role in out:
        out[role].sort(key=lambda e: e.beat)
    return out


def _pad_add(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    n = max(len(a), len(b))
    width = a.shape[1] if a.ndim > 1 else 1
    out = np.zeros((n, width), dtype=np.float32)
    out[:len(a)] += a[:, :width]
    out[:len(b)] += b[:, :width]
    return out


def export_ab(style: str) -> Optional[dict]:
    params = _params(style)
    plan = build_arrangement(style, params, AB_BARS)
    gen = ArrangementGenerator(plan, seed=None, backend="transformer")
    AB_DIR.mkdir(parents=True, exist_ok=True)
    meta = {"style": style, "bars": plan.total_bars, "bpm": params.bpm, "files": {}}

    print(f"  段结构: {[(s.stage, s.bar_start, s.bar_end) for s in plan.sections]}")
    # 先跑新版（触发每段一次 generate_full），旧版随后共用同一份缓存 → 零额外采样
    orders = (("new", True), ("old", False))
    for label, use_new in orders:
        tracks = _timeline_events(gen, plan, use_new)
        sub = AB_DIR / f"{style}_{label}"
        sub.mkdir(parents=True, exist_ok=True)
        mixed = None
        sr = 44100
        stem_counts = {}
        for role in LANES:
            events = tracks[role]
            stem_counts[role] = len(events)
            if not events:
                continue
            raw = str(sub / f"{role}.wav")
            render_stem(role, events, plan.total_bars, params.bpm, raw)
            audio, sr = read_wav(raw)
            mixed = audio if mixed is None else _pad_add(mixed, audio)
        if mixed is None:
            continue
        peak = float(np.max(np.abs(mixed))) or 1.0
        mixed = (mixed / peak) * 0.92
        out = str(AB_DIR / f"{style}_{label}_{plan.total_bars}bars.wav")
        write_wav(out, mixed, sr)
        info = dict(path=out, seconds=round(len(mixed) / sr, 2),
                    peak=round(peak, 4), stems=stem_counts)
        meta["files"][label] = info
        print(f"  [{label}] {out}")
        print(f"        {info['seconds']}s  声部事件数={stem_counts}  归一化前峰值={info['peak']}")

    # 来源审计：新版每个 stem 到底用了模型还是 RAG
    sources = defaultdict(dict)
    for sec in plan.sections:
        for role in sec.active_roles:
            sources[role][sec.stage] = gen.stem_sources.get((sec.index, role), "-")
    raw_counts = {plan.sections[i].stage: c
                  for i, c in enumerate(_last_voice_counts(gen, plan))}
    print(f"  每段 generate_full 原始声部数: {raw_counts}")
    print(f"  新版 stem 来源: { {k: dict(v) for k, v in sources.items()} }")
    print(f"  generate_full 实际调用: {gen.full_sample_count} 次（段数 {len(plan.sections)}）")
    meta["sources"] = {k: dict(v) for k, v in sources.items()}
    meta["full_sample_count"] = gen.full_sample_count
    return meta


def _last_voice_counts(gen: ArrangementGenerator, plan) -> List[dict]:
    """每段 generate_full 的原始声部事件数（TransformerBackend.last_full_info）。"""
    out = []
    for sec in plan.sections:
        voices = gen._last_full.get((sec.index, sec.bars)) or {}
        out.append({v: len(ev) for v, ev in voices.items()})
    return out


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ab", action="store_true", help="顺带导出 jp/us 32 小节新旧对比 WAV")
    ap.add_argument("--styles", default="jp_club_jazz,us_swing")
    args = ap.parse_args()

    styles = [s.strip() for s in str(args.styles).split(",") if s.strip()]
    print("=" * 92)
    print(f"P0-2 验收：Transformer 声部使用率（{TOTAL_BARS} 小节 plan）")
    print("=" * 92)
    print(f"Python: {sys.version.split()[0]}   ROOT={ROOT}")
    print(f"阈值（与 scripts/verify_gate2.py 同一份）：鼓 {gate2.DRUM_PER_BAR_MIN}~"
          f"{gate2.DRUM_PER_BAR_MAX} 个/小节；低音 {gate2.BASS_PER_BAR_MIN}~"
          f"{gate2.BASS_PER_BAR_MAX} 个/小节；音域 {gate2.BASS_PITCH_LO}~{gate2.BASS_PITCH_HI}")

    infos = {}
    for style in styles:
        section(f"[1] {style} · 72 小节 plan 的 stem 来源")
        t0 = time.time()
        info = collect_plan(style)
        elapsed = time.time() - t0
        infos[style] = info
        summary = report_plan(info)
        print(f"  生成耗时 {elapsed:.1f}s（{TOTAL_BARS} 小节，"
              f"{summary['summary']['full_sample_count']} 次采样）")
        check(f"{style} 有声 stem 的 transformer 占比 >= 80%",
              summary["audible"]["ratio"] >= 0.80,
              f"{summary['audible']['ratio'] * 100:.1f}% "
              f"({summary['audible']['transformer']}/{summary['audible']['n']})")
        # [P1-2] 段落复用后同源段落只采样一次：72 小节 6 段 → 4 次
        # （intro / A / B / outro），断言改为「不超过段数」——不额外推理仍成立。
        check(f"{style} generate_full 调用次数 <= 段数（不额外推理）",
              summary["summary"]["full_sample_count"] <= len(info["plan"].sections),
              f"{summary['summary']['full_sample_count']} vs {len(info['plan'].sections)}"
              f"（P1-2 复用后 {summary['summary'].get('reused_sections', 0)} 段复用）")
        for role in ("lead", "drums", "bass", "comp", "pad"):
            c = summary["audible_by_role"].get(role, {})
            tot = sum(c.values())
            if tot == 0:
                print(f"  [SKIP] {style} {role}：模型与 RAG 都没有该声部音符（空 stem，比例不适用）")
                continue
            ratio = c.get("transformer", 0) / tot
            reasons = summary["reasons_by_role"].get(role, [])
            justified = all(reason in ("sparse", "empty") for _, reason in reasons)
            check(f"{style} {role} 声部 Transformer 覆盖率（回落须有稀疏/空原因）",
                  ratio >= 0.80 or (justified and ratio >= 0.5),
                  f"{c.get('transformer', 0)}/{tot} = {ratio * 100:.0f}%"
                  + (f"；回落段={reasons}" if reasons else ""))

    section("[2] Gate2 统计阈值对 Transformer 产出同样成立")
    for style, info in infos.items():
        print(f"  ---- {style}")
        report_stats(info)

    if args.ab:
        section(f"[3] A/B 导出：{AB_BARS} 小节 · 旧版 vs 新版")
        for style in styles:
            print(f"  ---- {style}")
            meta = export_ab(style)
            if meta and meta["files"]:
                old = meta["files"].get("old", {})
                new = meta["files"].get("new", {})
                check(f"{style} 新旧两版 WAV 均已导出",
                      bool(old.get("path")) and bool(new.get("path")),
                      f"{old.get('seconds')}s / {new.get('seconds')}s")
                check(f"{style} 新版声部不空（bass/drums/lead 都有事件）",
                      all((new.get("stems") or {}).get(r, 0) > 0 for r in ("bass", "drums", "lead")),
                      str(new.get("stems")))
                check(f"{style} 新版 drums 事件数与旧版不同（确实换了声部来源）",
                      (new.get("stems") or {}).get("drums") != (old.get("stems") or {}).get("drums"),
                      f"old={old.get('stems', {}).get('drums')} new={new.get('stems', {}).get('drums')}")

    print()
    print("=" * 92)
    print("验收汇总")
    print("=" * 92)
    fails = [n for n, ok, _ in RESULTS if not ok]
    for name, ok, _ in RESULTS:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print("-" * 92)
    print(f"通过项：{len(RESULTS) - len(fails)}/{len(RESULTS)}")
    print("ALL PASS" if not fails else "FAIL：" + "；".join(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
