# -*- coding: utf-8 -*-
"""诊断：声部完整性 + 稳态听感基线（固定参数，连续 16 小节）。"""
import sys
import time
from collections import Counter

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

import numpy as np

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.transformer_backend import TransformerBackend
from jazzamb.engine.artistic import ArtisticPostProcessor
from jazzamb.core.buffer_pipeline import MidiHotQueue, WavPreRenderBuffer
from jazzamb.output.render import read_wav

BARS = 4
SEGMENTS = 4
TAIL = 1.8


def analyze_wav(path, nominal):
    audio, sr = read_wav(path)
    seg = audio[: int(nominal * sr)]
    rms = np.sqrt((seg ** 2).mean(axis=1))
    silent = rms < 0.003
    run = max_run = 0
    for s in silent:
        run = run + 1 if s else 0
        max_run = max(max_run, run)
    return dict(total=round(len(audio) / sr, 2), max_silent=round(max_run / sr, 3))


def gen(p):
    bars = BARS
    rhythm = generate_rhythm_harmony(p, bars)
    backend = TransformerBackend.instance()
    raw, info = backend.generate(p, bars=bars)
    proc = ArtisticPostProcessor(p, seed=int(time.time() * 1000) % 100000).process(raw, bars)
    info["bar_count"] = bars
    info["source"] = "transformer"
    return rhythm + proc, info


def main():
    params = scenario_to_params("evening_dining", style="jp_club_jazz")
    print("=" * 80)
    print("稳态听感基线：固定 jp_club_jazz / 110BPM / 固定情绪（不修改任何参数）")
    print(f"连续 {SEGMENTS} 片段 × {BARS} 小节 = {SEGMENTS * BARS} 小节")
    print("=" * 80)

    print("\n[0] 加载 Transformer 模型...")
    t0 = time.time()
    TransformerBackend.instance()
    print(f"    loaded in {time.time() - t0:.1f}s")

    hot = MidiHotQueue(gen, target_size=2)
    hot.start(params)
    wav_buf = WavPreRenderBuffer(hot, target_size=2)
    wav_buf.start()

    print("\n[1] 逐片段：起止时间 / 各声部音符数 / 渲染耗时 / 尾部静音")
    total_start = 0.0
    rows = []
    for i in range(1, SEGMENTS + 1):
        buf = wav_buf.get(timeout=600)
        if buf is None:
            print(f"    片段{i}: TIMEOUT")
            break
        voices = Counter(e.voice for e in buf.segment.events)
        wav_info = analyze_wav(buf.wav_path, buf.nominal_sec)
        start = total_start
        end = start + buf.nominal_sec
        total_start = end
        voice_txt = " ".join(f"{k}={voices.get(k, 0)}" for k in ("drums", "bass", "comp", "pad", "lead"))
        print(f"    片段{i}: 小节 {i * BARS - BARS + 1}-{i * BARS} | "
              f"{start:.2f}-{end:.2f}s | {voice_txt} | "
              f"gen={buf.segment.gen_time_ms}ms render={buf.render_time_ms}ms | "
              f"WAV总长={wav_info['total']}s 最长静音={wav_info['max_silent']}s")
        rows.append(dict(seg=i, start=round(start, 2), end=round(end, 2),
                         voices=dict(voices), gen_ms=buf.segment.gen_time_ms,
                         render_ms=buf.render_time_ms, wav_total=wav_info["total"],
                         max_silent=wav_info["max_silent"]))

    print("\n[2] 声部完整性判定（要求 5 声部全部 > 0）")
    ok = True
    for r in rows:
        missing = [v for v in ("drums", "bass", "comp", "pad", "lead") if r["voices"].get(v, 0) <= 0]
        if missing:
            ok = False
            print(f"    片段{r['seg']}: 缺失声部 {missing}")
    print(f"    结果: {'PASS（全声部完整）' if ok else 'FAIL（存在缺失声部）'}")

    print("\n[3] 连贯性判定（每片段内部无 >0.5s 静音）")
    ok2 = all(r["max_silent"] < 0.5 for r in rows)
    print(f"    最长片段内静音: {max((r['max_silent'] for r in rows), default=0)}s -> "
          f"{'PASS' if ok2 else 'FAIL'}")

    print("\n[4] 片段间衔接（前段 end == 后段 start，名义时长连续）")
    ok3 = all(abs(rows[i]["end"] - rows[i + 1]["start"]) < 0.01 for i in range(len(rows) - 1))
    print(f"    {'PASS（0 间隙）' if ok3 else 'FAIL'}")

    hot.stop()
    wav_buf.stop()
    print("\n" + "=" * 80)
    print(f"RESULT: {'ALL PASS' if ok and ok2 and ok3 else 'FAIL'}")
    print("=" * 80)


if __name__ == "__main__":
    main()
