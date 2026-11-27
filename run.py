# -*- coding: utf-8 -*-
"""JazzAmbient v3 调度与输出层命令行入口。

用法：
  python run.py --no-audio                 # 无设备验证：只渲染并打印指标
  python run.py                            # 生成两段、双 Deck 小节对齐播放
  python run.py --style us_swing --bpm 132 --bars 8 --seconds 40
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# 允许从任意工作目录执行
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MoodState, MusicalParams  # noqa: E402
from jazzamb.core.deck import DeckEngine  # noqa: E402
from jazzamb.output.audio import resolve_output_device  # noqa: E402
from jazzamb.output.render import read_wav, render_segment  # noqa: E402


def _choose_params(args) -> MusicalParams:
    """优先走 mapper 契约；mapper 未就绪时用等价默认参数。"""
    base = None
    try:
        from jazzamb.mood.mapper import map_mood
        mood = MoodState(style=args.style, energy=args.energy,
                         airiness=args.airiness, warmth=args.warmth)
        base = map_mood(mood)
    except Exception:
        base = None
    if base is None:
        base = MusicalParams(style=args.style, bpm=int(args.bpm),
                             swing=0.66 if args.style == "us_swing" else 0.0,
                             density=0.5, airiness=args.airiness,
                             warmth=args.warmth, bars_per_segment=args.bars)
    if args.style:
        base.style = args.style
    if args.bpm:
        base.bpm = int(args.bpm)
    if args.bars:
        base.bars_per_segment = int(args.bars)
    return base


def _render_one(params: MusicalParams, bars: int, path: Path, seed: int, force_stub: bool):
    result = render_segment(params, bars=bars, out_path=str(path), seed=seed,
                            force_stub=force_stub, verbose=True)
    print(f"[render] {path.name}: {result.total_seconds:.3f}s, "
          f"最后拍点={result.last_beat_seconds:.3f}s, "
          f"尾部静音={result.tail_silence_seconds * 1000:.1f}ms, "
          f"source={result.source}, events={result.event_count}")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="JazzAmbient v3 调度与混音输出")
    parser.add_argument("--no-audio", action="store_true", help="不打开声卡，仅渲染并做指标验证")
    parser.add_argument("--style", default="jp_club_jazz", choices=["jp_club_jazz", "us_swing"])
    parser.add_argument("--bpm", type=int, default=112)
    parser.add_argument("--bars", type=int, default=8)
    parser.add_argument("--energy", type=float, default=0.35)
    parser.add_argument("--airiness", type=float, default=0.6)
    parser.add_argument("--warmth", type=float, default=0.6)
    parser.add_argument("--seconds", type=float, default=0.0,
                        help="播放时长；0 表示播完两段 Deck 后退出")
    parser.add_argument("--stub", action="store_true", help="强制使用本地兜底事件，便于独立验证")
    parser.add_argument("--out-dir", default=str(ROOT / "data" / "segments"))
    parser.add_argument("--device", default=None, help="设备索引或名称子串，默认 Sonar+Media")
    args = parser.parse_args(argv)

    params = _choose_params(args)
    bars = max(1, int(args.bars))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[params] style={params.style}, bpm={params.bpm}, bars={bars}, "
          f"density={params.density}, airiness={params.airiness}, warmth={params.warmth}")

    first_path = out_dir / "run_deck_a.wav"
    first = _render_one(params, bars, first_path, seed=11, force_stub=args.stub)

    if args.no_audio:
        device = resolve_output_device(args.device)
        print(f"[audio] device: {device['name']} ({device['index']})")
        print("[audio] hostapi: {}; 模式: no-audio（不打开音频流）".format(device["hostapi"]))
        print("[run] 无设备验证完成")
        return 0

    second_path = out_dir / "run_deck_b.wav"
    second = _render_one(params, bars, second_path, seed=23, force_stub=args.stub)
    audio_a, sr = read_wav(first.path)
    audio_b, _ = read_wav(second.path)

    engine = DeckEngine(samplerate=sr, bpm=params.bpm, crossfade_sec=0.8,
                        block_size=512, auto_switch=False)
    engine.load_deck("A", audio_a, bpm=params.bpm, bars=bars)
    engine.load_deck("B", audio_b, bpm=params.bpm, bars=bars)
    engine.start_playback("A")
    switch_bar = max(1, bars // 2)
    req = engine.request_switch_at_bar(switch_bar)
    print(f"[deck] 计划 A→B: bar={switch_bar}, 目标={req.get('target_sec')}s")

    sink = engine.start(device=args.device)
    bar_sec = 4.0 * 60.0 / params.bpm
    play_seconds = args.seconds if args.seconds > 0 else (bars + switch_bar) * bar_sec
    started = time.monotonic()
    try:
        while time.monotonic() - started < play_seconds:
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        sink.close()
    status = engine.status()
    print(f"[run] 结束 active={status['active']}, switches={status['switch_count']}, "
          f"callback_error={status['last_callback_error']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
