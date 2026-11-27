# -*- coding: utf-8 -*-
"""Gate 1 客观验收：零尾端静音 / 双 Deck 小节对齐 / 声卡显式锁定。

运行：
    python scripts/verify_gate1.py

所有指标均由音频采样、引擎切换日志和 sounddevice 实际打开结果计算，不靠肉眼。
"""
from __future__ import annotations

import math
import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Windows 控制台默认可能是 GBK，统一成 UTF-8 便于复制验收输出
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MusicalParams  # noqa: E402
from jazzamb.core.clock import MusicalClock, LookaheadScheduler  # noqa: E402
from jazzamb.core.deck import DeckEngine  # noqa: E402
from jazzamb.output.audio import (  # noqa: E402
    find_sonar_media_outputs, probe_output, resolve_output_device,
)
from jazzamb.output.render import (  # noqa: E402
    FLUIDSYNTH_EXE, SOUNDFONT_PATH, read_wav, render_note_events,
    rms_envelope,
)

OUT_DIR = ROOT / "data" / "segments" / "gate1"
TAIL_LIMIT = 0.100          # 100ms
SWITCH_ERROR_LIMIT_MS = 10.0
RMS_JUMP_LIMIT = 0.20
RMS_FRAME_MS = 20.0          # 20ms 能量帧，兼顾瞬态分辨与听感稳定
THRESHOLD = 0.005


@dataclass
class SegmentInfo:
    label: str
    params: MusicalParams
    bars: int
    source: str
    path: str
    total_seconds: float
    last_beat: float
    last_beat_seconds: float
    tail_ms: float
    start_ms: float
    longest_silent_ms: float
    rms_last: float
    peak: float
    events: int


@dataclass
class SwitchInfo:
    from_deck: str
    to_deck: str
    bar_index: int
    scheduled_sec: float
    actual_sec: float
    error_ms: float
    max_rms_jump: float
    fade_sec: float


@dataclass
class CaseResult:
    name: str
    style: str
    bpm: int
    bars: int
    a: SegmentInfo
    b: SegmentInfo
    switches: List[SwitchInfo] = field(default_factory=list)

    @property
    def tail_ms(self) -> float:
        return max(self.a.tail_ms, self.b.tail_ms)

    @property
    def start_ms(self) -> float:
        return max(self.a.start_ms, self.b.start_ms)

    @property
    def max_switch_error_ms(self) -> float:
        return max((s.error_ms for s in self.switches), default=999.0)

    @property
    def max_rms_jump(self) -> float:
        return max((s.max_rms_jump for s in self.switches), default=999.0)

    @property
    def passed(self) -> bool:
        def trim_ok(seg: SegmentInfo) -> bool:
            return abs(seg.total_seconds - (seg.last_beat_seconds + 0.30)) < 0.002
        return (
            self.tail_ms < TAIL_LIMIT * 1000.0
            and self.start_ms < TAIL_LIMIT * 1000.0
            and self.a.longest_silent_ms < TAIL_LIMIT * 1000.0
            and self.b.longest_silent_ms < TAIL_LIMIT * 1000.0
            and self.a.rms_last > THRESHOLD
            and self.b.rms_last > THRESHOLD
            and trim_ok(self.a) and trim_ok(self.b)
            and self.max_switch_error_ms < SWITCH_ERROR_LIMIT_MS
            and self.max_rms_jump < RMS_JUMP_LIMIT
        )


def _render_pair(case_name: str, style: str, bpm: int, bars: int,
                 force_stub: bool) -> CaseResult:
    params = MusicalParams(style=style, bpm=bpm, swing=(0.66 if style == "us_swing" else 0.0),
                           density=0.52, airiness=0.62, warmth=0.62, tension=0.32,
                           bars_per_segment=bars)
    segments: List[SegmentInfo] = []
    for label, seed in (("A", 101), ("B", 202)):
        out_path = OUT_DIR / f"{case_name}_{label}.wav"
        events, source, error = _generate(params, bars, seed, force_stub)
        result = render_note_events(
            events, params, str(out_path), bars=bars, source=source, engine_error=error
        )
        segments.append(SegmentInfo(
            label=label, params=params, bars=bars, source=source, path=result.path,
            total_seconds=result.total_seconds, last_beat=result.last_beat,
            last_beat_seconds=result.last_beat_seconds,
            tail_ms=result.tail_silence_seconds * 1000.0,
            start_ms=result.start_silence_seconds * 1000.0,
            longest_silent_ms=result.longest_silent_seconds * 1000.0,
            rms_last=result.rms_before_last_beat,
            peak=result.peak, events=result.event_count,
        ))
    return CaseResult(name=case_name, style=style, bpm=bpm, bars=bars,
                      a=segments[0], b=segments[1])


def _generate(params: MusicalParams, bars: int, seed: int, force_stub: bool):
    from jazzamb.output.render import generate_segment
    return generate_segment(params, bars=bars, seed=seed, force_stub=force_stub, verbose=False)


def _process_until(engine: DeckEngine, blocks: List[np.ndarray], seconds: float) -> None:
    target_sample = int(round(seconds * engine.sr))
    current = sum(len(b) for b in blocks)
    while current < target_sample:
        block = engine.process_block(engine.block_size)
        blocks.append(block)
        current += len(block)


def _analyse_switches(engine: DeckEngine, mix: np.ndarray) -> List[SwitchInfo]:
    env = rms_envelope(mix, engine.sr, window_ms=RMS_FRAME_MS)
    frame_sec = RMS_FRAME_MS / 1000.0
    out: List[SwitchInfo] = []
    for ev in engine.switch_log:
        actual = float(ev["actual_sample"]) / engine.sr
        from_bpm = engine.decks[ev["from"]].bpm
        ideal = (float(ev["from_start_sample"]) / engine.sr
                 + float(ev["bar_index"]) * 4.0 * 60.0 / from_bpm)
        err_ms = abs(actual - ideal) * 1000.0
        idx = int(round(actual / frame_sec))
        lo = max(0, idx - 6)
        hi = min(len(env), idx + 7)
        jump = float(np.max(np.abs(np.diff(env[lo:hi])))) if hi - lo >= 2 else 999.0
        out.append(SwitchInfo(
            from_deck=ev["from"], to_deck=ev["to"], bar_index=int(ev["bar_index"]),
            scheduled_sec=float(ev["scheduled_sample"]) / engine.sr,
            actual_sec=actual, error_ms=err_ms,
            max_rms_jump=jump, fade_sec=float(ev["crossfade_sec"]),
        ))
    return out


def _deck_test(case: CaseResult) -> List[SwitchInfo]:
    """A→B 在第 2 小节线，B→A 在 B 的第 2 小节线，覆盖双向切换。"""
    audio_a, sr_a = read_wav(case.a.path)
    audio_b, sr_b = read_wav(case.b.path)
    if sr_a != sr_b:
        raise RuntimeError("两个 Deck 采样率不一致")
    engine = DeckEngine(samplerate=sr_a, bpm=case.bpm, crossfade_sec=0.8,
                        block_size=512, auto_switch=False)
    engine.load_deck("A", audio_a, bpm=case.bpm, bars=case.bars)
    engine.load_deck("B", audio_b, bpm=case.bpm, bars=case.bars)
    engine.start_playback("A")
    blocks: List[np.ndarray] = []

    req1 = engine.request_switch_at_bar(2)
    if not req1.get("ok"):
        raise RuntimeError(f"第一次切换调度失败: {req1}")
    _process_until(engine, blocks, req1["target_sec"] + engine.crossfade_sec + 0.20)

    req2 = engine.request_switch_at_bar(2)
    if not req2.get("ok"):
        raise RuntimeError(f"第二次切换调度失败: {req2}")
    _process_until(engine, blocks, req2["target_sec"] + engine.crossfade_sec + 0.20)

    mix = np.concatenate(blocks) if blocks else np.zeros((0, 2), dtype=np.float32)
    if len(engine.switch_log) != 2:
        raise RuntimeError(f"预期 2 次切换，实际 {len(engine.switch_log)} 次")
    return _analyse_switches(engine, mix)


def _print_case(case: CaseResult, device_name: str, device_index: int) -> None:
    print(f"\n[{case.name}] style={case.style}, bpm={case.bpm}, bars={case.bars}")
    print(f"  总时长: A={case.a.total_seconds:.6f}s | B={case.b.total_seconds:.6f}s")
    print(f"  最后拍点时间: A={case.a.last_beat_seconds:.6f}s (beat {case.a.last_beat:g}) | "
          f"B={case.b.last_beat_seconds:.6f}s (beat {case.b.last_beat:g})")
    print(f"  尾部静音时长: A={case.a.tail_ms:.1f}ms | B={case.b.tail_ms:.1f}ms "
          f"(阈值 {THRESHOLD}, 连续 RMS < {THRESHOLD})")
    print(f"  起始静音: A={case.a.start_ms:.1f}ms | B={case.b.start_ms:.1f}ms; "
          f"最长连续静音: A={case.a.longest_silent_ms:.1f}ms | "
          f"B={case.b.longest_silent_ms:.1f}ms; "
          f"最后拍点前 RMS: A={case.a.rms_last:.6f} | B={case.b.rms_last:.6f}")
    for i, sw in enumerate(case.switches, 1):
        print(f"  切换点 {i} {sw.from_deck}→{sw.to_deck} @第 {sw.bar_index} 小节线: "
              f"计划={sw.scheduled_sec:.6f}s, 实际={sw.actual_sec:.6f}s, "
              f"误差={sw.error_ms:.3f}ms, {RMS_FRAME_MS:.0f}ms帧最大RMS跳变={sw.max_rms_jump:.3f}")
    print(f"  实际设备名: {device_name} ({device_index})")
    print(f"  片段来源: A={case.a.source}({case.a.events} events), "
          f"B={case.b.source}({case.b.events} events)")
    print(f"  判定: {'PASS' if case.passed else 'FAIL'}")


def _clock_selfcheck() -> bool:
    clock = MusicalClock(bpm=120.0, beats_per_bar=4)
    clock.start()
    b0 = clock.beat_now()
    time.sleep(0.025)
    b1 = clock.beat_now()
    scheduler = LookaheadScheduler(lookahead=0.08, tick=0.005).start()
    hits: List[float] = []
    scheduler.schedule_after(0.04, lambda: hits.append(time.monotonic()))
    time.sleep(0.12)
    scheduler.stop()
    ok = (b1 > b0 and abs(clock.bar_seconds - 2.0) < 1e-9 and len(hits) == 1)
    print(f"[clock] monotonic={'OK' if b1 > b0 else 'FAIL'}, "
          f"bar=2.000s, lookahead_hits={len(hits)} -> {'PASS' if ok else 'FAIL'}")
    return ok


def main() -> int:
    print("=" * 78)
    print("Gate 1 音频连续性与混音台基线 —— 客观验证")
    print("=" * 78)
    print(f"Python: {sys.version.split()[0]}")
    print(f"FluidSynth: {FLUIDSYNTH_EXE}")
    print(f"SoundFont: {SOUNDFONT_PATH}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    matches = find_sonar_media_outputs()
    print(f"[audio] 匹配 Sonar+Media 输出设备: {len(matches)} 个")
    for dev in matches:
        print(f"  - [{dev['index']}] {dev['name']} ({dev['hostapi']})")
    resolved = resolve_output_device()
    print(f"[audio] device: {resolved['name']} ({resolved['index']})")
    print(f"[audio] hostapi: {resolved['hostapi']}")

    device_ok = False
    actual_device_name = resolved["name"]
    actual_device_index = int(resolved["index"])
    device_opened = False
    try:
        sink = probe_output()
        actual_device_name = sink.name
        actual_device_index = sink.index
        device_opened = True
        device_ok = bool(sink.is_sonar_media)
        print(f"[audio] 实际打开成功: {actual_device_name} ({actual_device_index}), "
              f"Sonar+Media={'YES' if sink.is_sonar_media else 'NO'}")
    except Exception as exc:
        print(f"[audio] 实际打开失败: {type(exc).__name__}: {exc}")
        print(f"[audio] WARNING: 回退/未打开，实际报告设备名为 {actual_device_name} ({actual_device_index})")

    clock_ok = _clock_selfcheck()

    cases_spec = [
        ("jp_club_112_auto", "jp_club_jazz", 112, 8, False),
        ("jp_club_112_stub", "jp_club_jazz", 112, 8, True),
        ("us_swing_132_auto", "us_swing", 132, 8, False),
    ]
    results: List[CaseResult] = []
    for idx, (name, style, bpm, bars, force_stub) in enumerate(cases_spec, 1):
        print(f"\n--- 测试片段 {idx}/{len(cases_spec)}: {name} ---")
        case = _render_pair(name, style, bpm, bars, force_stub)
        try:
            case.switches = _deck_test(case)
        except Exception as exc:
            print(f"  [deck] 测试异常: {type(exc).__name__}: {exc}")
            traceback.print_exc()
            case.switches = []
        results.append(case)
        _print_case(case, actual_device_name, actual_device_index)

    print("\n" + "=" * 78)
    print("验收汇总")
    print("=" * 78)
    print(f"{'片段':<22} {'总时长(s)':>11} {'最后拍点(s)':>12} {'尾部静音(ms)':>13} "
          f"{'切换误差(ms)':>13} {'RMS跳变':>9} {'结果':>6}")
    for case in results:
        print(f"{case.name:<22} {case.a.total_seconds:>11.3f} {case.a.last_beat_seconds:>12.3f} "
              f"{case.tail_ms:>13.1f} {case.max_switch_error_ms:>13.3f} "
              f"{case.max_rms_jump:>9.3f} {'PASS' if case.passed else 'FAIL':>6}")
    print(f"实际设备名: {actual_device_name} ({actual_device_index}); "
          f"Sonar+Media={device_ok}; opened={device_opened}")

    all_cases = all(c.passed for c in results)
    all_ok = all_cases and device_ok and device_opened and clock_ok
    print("\n判定明细:")
    print(f"  零尾端静音: {'PASS' if all(c.tail_ms < TAIL_LIMIT * 1000 for c in results) else 'FAIL'}")
    print(f"  起始有效音频: {'PASS' if all(c.start_ms < TAIL_LIMIT * 1000 for c in results) else 'FAIL'}")
    print(f"  片段内部无长段空白: "
          f"{'PASS' if all(c.a.longest_silent_ms < TAIL_LIMIT * 1000 and c.b.longest_silent_ms < TAIL_LIMIT * 1000 for c in results) else 'FAIL'}")
    print(f"  双 Deck 小节对齐: "
          f"{'PASS' if all(c.max_switch_error_ms < SWITCH_ERROR_LIMIT_MS for c in results) else 'FAIL'}")
    print(f"  Crossfade RMS 连续: "
          f"{'PASS' if all(c.max_rms_jump < RMS_JUMP_LIMIT for c in results) else 'FAIL'}")
    print(f"  声卡显式锁定: {'PASS' if (device_ok and device_opened) else 'FAIL'}")
    print(f"  单调时钟/前瞻调度: {'PASS' if clock_ok else 'FAIL'}")

    if all_ok:
        print("\nPASS")
        return 0
    print("\nFAIL")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
