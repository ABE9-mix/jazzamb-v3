# -*- coding: utf-8 -*-
"""Pipeline 强制验收（任务 1+2）：真实加载 midi-model-tv2o 推理。

4 项检查：
  1. 双层缓冲时序（3 片段：推理耗时 / 预渲染耗时 / 缓冲余量）
  2. 尾音完整性（nominal 前无大段静音 + 1.8s 自然衰减尾音）
  3. 艺术性指标（最大相邻音程 <=12、音域 G3~C6、长音/留白比例）
  4. 实时变更响应（push_priority < 100ms + 下一小节边界生效）
"""
import sys
import time

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

import numpy as np

from jazzamb.contracts import MusicalParams
from jazzamb.mood.scenarios import scenario_to_params, get_scenario
from jazzamb.engine.transformer_backend import TransformerBackend
from jazzamb.engine.artistic import ArtisticPostProcessor, LO, HI
from jazzamb.core.buffer_pipeline import (MidiHotQueue, WavPreRenderBuffer,
                                          TAIL_PADDING_SEC)
from jazzamb.output.render import read_wav

BARS = 4
TAIL = TAIL_PADDING_SEC
FAILS = []


def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}  {detail}")
    if not ok:
        FAILS.append(name)


def analyze_tail(wav_path, nominal):
    audio, sr = read_wav(wav_path)
    total = len(audio) / sr
    seg = audio[:int(nominal * sr)]
    rms = np.sqrt((seg ** 2).mean(axis=1))
    silent = rms < 0.003
    run = max_run = 0
    for s in silent:
        run = run + 1 if s else 0
        max_run = max(max_run, run)
    tail_seg = audio[int(nominal * sr):]
    tail_rms = float(np.sqrt((tail_seg ** 2).mean())) if len(tail_seg) else 0.0
    return dict(total=round(total, 2), nominal=round(nominal, 2),
                tail=round(total - nominal, 2),
                max_silent_before=round(max_run / sr, 3),
                tail_rms=round(tail_rms, 4))


def main():
    print("=" * 78)
    print("JazzAmbient Pipeline Verification  (midi-model-tv2o-medium, real inference)")
    print("=" * 78)

    # ---------- 0) 真实加载模型 ----------
    print("\n[0] 加载 midi-model-tv2o-medium（真实权重，非规则替身）...")
    t0 = time.time()
    backend = TransformerBackend.instance()
    print(f"    loaded in {time.time() - t0:.1f}s  info={backend.load_info}")

    params = scenario_to_params("evening_dining", style="jp_club_jazz")
    print(f"    scenario=evening_dining/jp  bpm={params.bpm} airiness={params.airiness:.2f}")

    # ---------- 1) 双层缓冲时序 ----------
    print("\n[1] 双层缓冲时序（连续 3 片段）")

    def gen(p):
        raw, info = backend.generate(p, bars=BARS)
        proc = ArtisticPostProcessor(p, seed=info.get("gen_time_ms", 0) % 100).process(raw, BARS)
        info["bar_count"] = BARS
        info["source"] = "transformer"
        info["raw_events"] = len(raw)
        info["processed_events"] = len(proc)
        return proc, info

    hot = MidiHotQueue(gen, target_size=2)
    hot.start(params)
    wav_buf = WavPreRenderBuffer(hot, target_size=1)
    wav_buf.start()

    buffers = []
    for i in range(1, 4):
        buf = wav_buf.get(timeout=300)
        if buf is None:
            print(f"    segment {i}: TIMEOUT")
            FAILS.append("buffer timeout")
            break
        buffers.append(buf)
        st_hot = hot.status()
        st_wav = wav_buf.status()
        print(f"    segment {i}: transformer={buf.segment.gen_time_ms} ms | "
              f"wav_render={buf.render_time_ms} ms | "
              f"MIDI队列余量={st_hot['queue_size']} WAV队列余量={st_wav['queue_size']} | "
              f"source={buf.segment.source}")

    check("双层缓冲产出 3 个片段", len(buffers) == 3, f"got={len(buffers)}")
    if buffers:
        check("播放线程零阻塞（WAV 就绪后才消费）", all(b.render_time_ms > 0 for b in buffers),
              f"render_ms={[b.render_time_ms for b in buffers]}")

    # ---------- 2) 尾音完整性 ----------
    print("\n[2] 尾音完整性（nominal + 1.8s 自然衰减）")
    for i, b in enumerate(buffers, 1):
        a = analyze_tail(b.wav_path, b.nominal_sec)
        print(f"    segment {i}: total={a['total']}s nominal={a['nominal']}s tail={a['tail']}s "
              f"max_silent_before={a['max_silent_before']}s tail_rms={a['tail_rms']}")
        check(f"片段{i} nominal 前无大段静音", a["max_silent_before"] < 0.5,
              f"max={a['max_silent_before']}s")
        check(f"片段{i} 存在 {TAIL}s 尾音", abs(a["tail"] - TAIL) <= 0.05 and a["tail_rms"] > 0.0002,
              f"tail={a['tail']}s rms={a['tail_rms']}")

    # ---------- 3) 艺术性指标 ----------
    print("\n[3] 艺术性指标（原始采样 vs ArtisticPostProcessor）")
    raw, info = backend.generate(params, bars=BARS)
    proc = ArtisticPostProcessor(params, seed=123).process(raw, BARS)
    s_raw = ArtisticPostProcessor.stats(raw, BARS)
    s_proc = ArtisticPostProcessor.stats(proc, BARS)
    print(f"    raw:       notes={s_raw['count']} max_leap={s_raw['max_leap']} "
          f"range={s_raw['range']} rest_ratio={s_raw['rest_ratio']} long={s_raw['long_note_ratio']}")
    print(f"    processed: notes={s_proc['count']} max_leap={s_proc['max_leap']} "
          f"range={s_proc['range']} rest_ratio={s_proc['rest_ratio']} long={s_proc['long_note_ratio']}")
    check("最大相邻音程跳度 <= 12 半音", s_proc["max_leap"] <= 12, f"max_leap={s_proc['max_leap']}")
    check("音域在 G3~C6 (55~84)", s_proc["range"][0] >= LO and s_proc["range"][1] <= HI,
          f"range={s_proc['range']}")
    check("保留长音/留白（rest_ratio > 0）", s_proc["rest_ratio"] > 0.0,
          f"rest={s_proc['rest_ratio']} long={s_proc['long_note_ratio']}")

    # ---------- 4) 实时变更响应 ----------
    print("\n[4] 实时变更响应（注入场景变更 → 队列刷新）")
    new_params = scenario_to_params("gathering_lively", style="us_swing")
    t0 = time.perf_counter()
    r = hot.push_priority(new_params)
    elapsed = (time.perf_counter() - t0) * 1000.0
    print(f"    push_priority: refresh_ms={r['refresh_ms']} cleared={r['cleared']} "
          f"version={r['version']} wall={elapsed:.2f}ms")
    check("队列刷新 < 100ms", r["refresh_ms"] < 100, f"{r['refresh_ms']}ms")

    bar_sec = 4.0 * 60.0 / new_params.bpm
    print(f"    新参数: {new_params.style} {new_params.bpm}BPM -> 小节边界 {bar_sec:.2f}s")
    # 清掉已渲染的旧 WAV（等价于播放端已消费），再等新参数片段
    old = []
    while True:
        ob = wav_buf.get(timeout=0.02)
        if ob is None:
            break
        old.append(ob)
    print(f"    清掉已渲染旧片段: {len(old)} 个")

    nb = wav_buf.get(timeout=300)
    if nb is not None:
        print(f"    新片段: style={nb.segment.style} bpm={nb.segment.bpm} "
              f"gen={nb.segment.gen_time_ms}ms")
        check("变更后新片段采用新参数（style/bpm）",
              nb.segment.bpm == new_params.bpm and nb.segment.style == new_params.style,
              f"got={nb.segment.style}/{nb.segment.bpm}")
        check("新参数在小节边界生效（片段时长=整数小节）",
              abs(nb.nominal_sec / bar_sec - round(nb.nominal_sec / bar_sec)) < 0.02,
              f"nominal={nb.nominal_sec}s bars={nb.nominal_sec / bar_sec:.2f}")
    else:
        check("变更后新片段生成", False, "timeout")

    hot.stop()
    wav_buf.stop()

    print("\n" + "=" * 78)
    print(f"RESULT: {'ALL PASS' if not FAILS else 'FAIL -> ' + ', '.join(FAILS)}")
    print("=" * 78)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
