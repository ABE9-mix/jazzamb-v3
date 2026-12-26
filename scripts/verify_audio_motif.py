# -*- coding: utf-8 -*-
"""验收：jazzamb.engine.audio_motif —— basic-pitch「音频 → 动机」核心模块。

跑法::

    C:\\Users\\ABE9\\AppData\\Local\\Programs\\Python\\Python310\\python.exe scripts\\verify_audio_motif.py

6 项验收（全部通过 exit 0；任一 FAIL exit 1）：

1. 用 ``jazzamb.output.render.render_note_events`` 合成 8 音单旋律 → ``audio_to_melody(path, bpm=120)``
   → ok、note_count ≥4、pitch_sequence 对原始 8 音命中 ≥60%（LCS），并打印全部；
2. 纯静音 wav → 返回 ``ok=False`` 且 ``error`` 有内容，不崩；
3. 手造 polyphonic note_events（60/64/67 同时）→ ``melody_from_notes`` top line 取 67、
   输出 dict 字段齐全、intervals 计算正确；
4. ``basic_pitch_available() == True``；不存在路径 → 返回 error 不炸；
5. 打印第一次 / 第二次 elapsed（第一次含 basic_pitch 首次 import + 模型加载 + 首次 predict）；
6. 全跑 exit 0。

产物写到 ``data/verify/audio_motif_verify/``（wav、report.json）。
"""
from __future__ import annotations

import datetime
import json
import os
import sys
import time

# 控制台是 cp936 时也能正常显示中文
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

OUT_DIR = os.path.join(ROOT, "data", "verify", "audio_motif_verify")

REQUIRED_MELODY_KEYS = [
    "notes", "pitch_sequence", "intervals", "rhythm", "contour",
    "note_count", "bars", "range", "velocity_mean",
]
REQUIRED_NOTE_KEYS = ["pitch", "velocity", "start_beat", "duration_beats", "channel", "source"]

_CHECKS = []


def check(name, cond, detail=""):
    """记录一条检查（不 raise，最后统一汇总 exit code）。"""
    ok = bool(cond)
    _CHECKS.append({"name": name, "ok": ok, "detail": str(detail)})
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  — " + str(detail)) if detail else ""))
    return ok


def _lcs_len(a, b):
    """最长公共子序列长度：衡量原始音高序列被识别序列保留了多少（允许有插队杂音）。"""
    if not a or not b:
        return 0
    dp = [0] * (len(b) + 1)
    for x in a:
        prev = 0
        for j in range(1, len(b) + 1):
            tmp = dp[j]
            if x == b[j - 1]:
                dp[j] = prev + 1
            elif dp[j - 1] > dp[j]:
                dp[j] = dp[j - 1]
            prev = tmp
    return dp[-1]


def _hit_stats(orig, got):
    """原 8 音被 top line 找回多少：LCS 召回 / 逐位相等 / 音高集合召回。"""
    orig = [int(x) for x in orig]
    got = [int(x) for x in got]
    lcs = _lcs_len(orig, got)
    pos = sum(1 for i in range(min(len(orig), len(got))) if orig[i] == got[i])
    inter = len(set(orig) & set(got))
    return {
        "orig_count": len(orig),
        "got_count": len(got),
        "lcs": lcs,
        "lcs_rate": round(lcs / max(1, len(orig)), 4),
        "pos_match": pos,
        "pos_rate": round(pos / max(1, len(orig)), 4),
        "set_recall": round(inter / max(1, len(set(orig))), 4),
    }


def _synth_melody8_wav(path):
    """用项目自带的 render_note_events 合成 8 音单旋律（120 bpm，2 小节）。"""
    from jazzamb.contracts import MusicalParams, NoteEvent
    from jazzamb.output.render import render_note_events

    melody = [(0.0, 60), (0.5, 64), (1.0, 67), (1.5, 72),
              (2.0, 71), (2.5, 67), (3.0, 64), (3.5, 60)]
    events = [
        NoteEvent(beat=b, pitch=p, duration=0.45, velocity=96, bus="lead", voice="lead")
        for b, p in melody
    ]
    params = MusicalParams(style="jp_club_jazz", bpm=120)
    r = render_note_events(events, params, path, bars=2, source="audio_motif_verify")
    return [p for _, p in melody], float(getattr(r, "total_seconds", 0.0) or 0.0)


def _numpy_melody8_wav(path, melody, sr=22050):
    """render_note_events 不可用时的 numpy 兜底合成（纯正弦 + 谐波，够 basic-pitch 识别）。"""
    import numpy as np
    from jazzamb.output.render import write_wav

    sec_per_beat = 60.0 / 120.0
    dur = 0.45 * sec_per_beat
    total = max(b for b, _ in melody) * sec_per_beat + 1.0
    audio = np.zeros(int(sr * total), dtype=np.float32)
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float32) / float(sr)
    env = np.minimum(1.0, np.minimum(t / 0.01, (dur - t) / 0.03)).clip(0.0, 1.0)
    for b, p in melody:
        f = 440.0 * (2.0 ** ((p - 69) / 12.0))
        sig = (0.45 * np.sin(2 * np.pi * f * t)
               + 0.12 * np.sin(4 * np.pi * f * t)
               + 0.05 * np.sin(6 * np.pi * f * t)).astype(np.float32)
        i0 = int(round(b * sec_per_beat * sr))
        audio[i0:i0 + n] += sig * env
    write_wav(path, audio, sr)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    wav8 = os.path.join(OUT_DIR, "melody8_120.wav")
    wav_sil = os.path.join(OUT_DIR, "silence_3s.wav")
    missing = os.path.join(OUT_DIR, "no_such_audio.wav")
    bad_ext = os.path.join(OUT_DIR, "not_audio.txt")
    report_path = os.path.join(OUT_DIR, "report.json")

    print("=" * 78)
    print("audio_motif 验收  —  scripts/verify_audio_motif.py")
    print("=" * 78)

    t_import = time.perf_counter()
    from jazzamb.engine import audio_motif
    import_s = time.perf_counter() - t_import
    lazy_before = "basic_pitch" in sys.modules
    print("import jazzamb.engine.audio_motif: %.4fs（懒导入：此刻 basic_pitch in sys.modules = %s）"
          % (import_s, lazy_before))

    report = {
        "script": "scripts/verify_audio_motif.py",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "root": ROOT,
        "import_audio_motif_sec": round(import_s, 4),
        "lazy_import_before_any_call": lazy_before,
        "checks": _CHECKS,
    }

    # ------------------------------------------------------------------
    # [1] 8 音单旋律 → audio_to_melody(bpm=120)
    # ------------------------------------------------------------------
    print()
    print("-" * 78)
    print("[1] 8 音单旋律 → audio_to_melody(bpm=120)")
    print("-" * 78)
    melody8 = [60, 64, 67, 72, 71, 67, 64, 60]
    try:
        orig_pitches, total_sec = _synth_melody8_wav(wav8)
        synth_by = "render_note_events"
    except Exception as exc:  # noqa: BLE001 - 兜底：fluidsynth 缺失时换 numpy 合成
        print("  render_note_events 合成失败（%s），回退 numpy 合成" % exc)
        _numpy_melody8_wav(wav8, [(i * 0.5, p) for i, p in enumerate(melody8)])
        orig_pitches, total_sec, synth_by = melody8, 0.0, "numpy"
    print("  wav: %s  (%.2fs, synth=%s)" % (wav8, total_sec, synth_by))
    print("  original pitches: %s" % orig_pitches)

    t0 = time.perf_counter()
    r1 = audio_motif.audio_to_melody(wav8, bpm=120)
    elapsed1 = time.perf_counter() - t0
    print("  第一次 audio_to_melody: elapsed=%.3fs  ok=%s  note_count=%s" % (elapsed1, r1["ok"], r1["note_count"]))
    print("  meta: %s" % json.dumps(r1["meta"], ensure_ascii=False))
    if r1["ok"]:
        m1 = r1["melody"]
        print("  melody.notes:")
        for i, n in enumerate(m1["notes"]):
            print("    [%2d] pitch=%-3d start_beat=%-5s duration_beats=%-4s velocity=%-3d channel=%s source=%s"
                  % (i, n["pitch"], n["start_beat"], n["duration_beats"], n["velocity"], n["channel"], n["source"]))
        print("  pitch_sequence: %s" % m1["pitch_sequence"])
        print("  intervals: %s" % m1["intervals"])
        print("  rhythm: %s" % m1["rhythm"])
        print("  contour=%s  bars=%s  range=%s  velocity_mean=%s"
              % (m1["contour"], m1["bars"], m1["range"], m1["velocity_mean"]))
        hs = _hit_stats(orig_pitches, m1["pitch_sequence"])
        print("  命中率: LCS %d/%d = %.1f%%（门槛 60%%）| 逐位相等 %d/%d | 集合召回 %.0f%%"
              % (hs["lcs"], hs["orig_count"], hs["lcs_rate"] * 100, hs["pos_match"], hs["orig_count"],
                 hs["set_recall"] * 100))
        raw_notes = audio_motif.transcribe_notes(wav8)
        print("  raw note events（basic-pitch 原样 %d 个 → top line %d 个）:"
              % (len(raw_notes), m1["note_count"]))
        for i, rn in enumerate(raw_notes):
            print("    (%2d) start=%.2f end=%.2f pitch=%d amp=%.2f"
                  % (i, rn["start"], rn["end"], rn["pitch"], rn["amplitude"]))
        report["melody8"] = {"result": r1, "hit": hs, "raw_notes": raw_notes}
    else:
        hs = {}
        report["melody8"] = {"result": r1, "hit": hs}

    check("1.1 audio_to_melody 返回 ok=True", r1.get("ok") is True, r1.get("error"))
    check("1.2 note_count ≥ 4", int(r1.get("note_count") or 0) >= 4, r1.get("note_count"))
    check("1.3 pitch_sequence 对原始 8 音命中 ≥ 60%",
          bool(hs) and hs.get("lcs_rate", 0) >= 0.6,
          "LCS %s/%s = %.1f%%" % (hs.get("lcs"), hs.get("orig_count"), (hs.get("lcs_rate") or 0) * 100)
          if hs else "no melody")
    if r1.get("ok"):
        m1 = r1["melody"]
        check("1.4 melody 字段齐全",
              all(k in m1 for k in REQUIRED_MELODY_KEYS) and all(k in n for n in m1["notes"] for k in REQUIRED_NOTE_KEYS))
        sb = [n["start_beat"] for n in m1["notes"]]
        check("1.5 start_beat 首音为 0、整体递增", sb and sb[0] == 0.0 and all(sb[i] <= sb[i + 1] for i in range(len(sb) - 1)), sb)
        check("1.6 每个 duration_beats ≥ 0.25", all(n["duration_beats"] >= 0.25 for n in m1["notes"]))
        check("1.7 error is None", r1.get("error") is None)
        check("1.8 首次调用后 basic_pitch 已加载（懒导入生效）", "basic_pitch" in sys.modules)

    # ------------------------------------------------------------------
    # [2] 纯静音 wav → ok=False，error 有内容，不崩
    # ------------------------------------------------------------------
    print()
    print("-" * 78)
    print("[2] 纯静音 wav → audio_to_melody")
    print("-" * 78)
    import numpy as np
    import soundfile as sf

    sf.write(wav_sil, np.zeros(22050 * 3, dtype=np.float32), 22050)
    print("  silence wav: %s (3.0s, 全 0)" % wav_sil)
    r2 = audio_motif.audio_to_melody(wav_sil, bpm=120)
    print("  → ok=%s note_count=%s error=%r" % (r2["ok"], r2["note_count"], r2["error"]))
    print("  meta: %s" % json.dumps(r2["meta"], ensure_ascii=False))
    check("2.1 静音返回 ok=False（不崩）", r2.get("ok") is False)
    check("2.2 error 是非空字符串", isinstance(r2.get("error"), str) and len(r2["error"]) > 0, r2.get("error"))
    check("2.3 note_count == 0", r2.get("note_count") == 0)
    report["silence"] = r2

    # ------------------------------------------------------------------
    # [3] 手造 polyphonic → melody_from_notes → top line 取 67
    # ------------------------------------------------------------------
    print()
    print("-" * 78)
    print("[3] melody_from_notes 手造 polyphonic（60/64/67 同时）→ top line")
    print("-" * 78)
    poly = [
        {"start": 0.0, "end": 0.5, "pitch": 60, "amplitude": 0.80},
        {"start": 0.0, "end": 0.5, "pitch": 64, "amplitude": 0.70},
        {"start": 0.0, "end": 0.5, "pitch": 67, "amplitude": 0.90},
        {"start": 0.5, "end": 1.0, "pitch": 72, "amplitude": 0.85},
        {"start": 1.0, "end": 1.5, "pitch": 70, "amplitude": 0.65},
        {"start": 1.0, "end": 1.5, "pitch": 74, "amplitude": 0.80},
    ]
    m3 = audio_motif.melody_from_notes(poly, bpm=120, max_notes=16)
    print("  input: 6 个 polyphonic events（3 个同时音 60/64/67，再看 0.5s 72、1.0s 70+74）")
    print("  → pitch_sequence: %s" % m3["pitch_sequence"])
    print("  → intervals: %s" % m3["intervals"])
    print("  → contour=%s bars=%s range=%s velocity_mean=%s note_count=%s"
          % (m3["contour"], m3["bars"], m3["range"], m3["velocity_mean"], m3["note_count"]))
    print("  → notes: %s" % json.dumps(m3["notes"], ensure_ascii=False))
    check("3.1 top line 取 67（同时音 60/64/67 的最高音）",
          m3["pitch_sequence"] and m3["pitch_sequence"][0] == 67, m3["pitch_sequence"][:1])
    check("3.2 去掉同簇低音后 pitch_sequence == [67, 72, 74]", m3["pitch_sequence"] == [67, 72, 74], m3["pitch_sequence"])
    exp_int = [m3["pitch_sequence"][i + 1] - m3["pitch_sequence"][i] for i in range(len(m3["pitch_sequence"]) - 1)]
    check("3.3 intervals 计算正确 == [5, 2]", m3["intervals"] == exp_int == [5, 2], m3["intervals"])
    check("3.4 melody dict 字段齐全",
          all(k in m3 for k in REQUIRED_MELODY_KEYS)
          and all(all(k in n for k in REQUIRED_NOTE_KEYS) for n in m3["notes"]))
    check("3.5 note 字段 source/channel 正确",
          all(n["source"] == "basic-pitch" and n["channel"] == 1 for n in m3["notes"]))
    check("3.6 note_count == 3", m3["note_count"] == 3, m3["note_count"])
    check("3.7 首音 start_beat == 0", m3["notes"][0]["start_beat"] == 0.0, m3["notes"][0]["start_beat"])
    report["polyphonic"] = {"input": poly, "melody": m3}

    # ------------------------------------------------------------------
    # [4] basic_pitch_available() == True；不存在路径 → 返回 error 不炸
    # ------------------------------------------------------------------
    print()
    print("-" * 78)
    print("[4] basic_pitch_available() 与 异常路径")
    print("-" * 78)
    avail = audio_motif.basic_pitch_available()
    print("  basic_pitch_available() = %r  (basic_pitch in sys.modules=%s)"
          % (avail, "basic_pitch" in sys.modules))
    check("4.0 import audio_motif 时未 import basic_pitch（懒导入）", lazy_before is False, lazy_before)
    check("4.1 basic_pitch_available() is True", avail is True, avail)

    r4 = audio_motif.audio_to_melody(missing, bpm=120)
    print("  不存在路径 → ok=%s error=%r" % (r4["ok"], r4["error"]))
    check("4.2 不存在路径 → ok=False 且有 error（不炸）",
          r4.get("ok") is False and bool(r4.get("error")), r4.get("error"))

    raised = False
    try:
        audio_motif.transcribe_notes(missing)
    except audio_motif.AudioMotifError as exc:
        raised = True
        print("  transcribe_notes 不存在路径 → raise AudioMotifError: %s" % exc)
    check("4.3 transcribe_notes 不存在路径 raise AudioMotifError", raised)

    with open(bad_ext, "w", encoding="utf-8") as fh:
        fh.write("not audio")
    r4b = audio_motif.audio_to_melody(bad_ext, bpm=120)
    print("  不支持后缀 → ok=%s error=%r" % (r4b["ok"], r4b["error"]))
    check("4.4 不支持后缀 → ok=False 且有 error", r4b.get("ok") is False and bool(r4b.get("error")))
    report["availability"] = {"basic_pitch_available": avail, "missing": r4, "bad_ext": r4b}
    report["lazy_import_after_first_call"] = "basic_pitch" in sys.modules

    # ------------------------------------------------------------------
    # [5] elapsed 第一次 / 第二次（模型缓存生效）
    # ------------------------------------------------------------------
    print()
    print("-" * 78)
    print("[5] elapsed：第一次（冷） vs 第二次（模型缓存）")
    print("-" * 78)
    t0 = time.perf_counter()
    r5 = audio_motif.audio_to_melody(wav8, bpm=120)
    elapsed2 = time.perf_counter() - t0
    print("  第一次 audio_to_melody (含 basic_pitch import + 模型加载 + 首次 predict): %.3fs" % elapsed1)
    print("  第二次 audio_to_melody (复用 _MODEL): %.3fs" % elapsed2)
    print("  meta.elapsed_sec: first=%s second=%s | _MODEL_LOAD_SEC=%s | _MODEL is not None=%s"
          % (r1["meta"]["elapsed_sec"], r5["meta"]["elapsed_sec"],
             audio_motif._MODEL_LOAD_SEC, audio_motif._MODEL is not None))
    check("5.1 第二次 elapsed 明显小于第一次（模型缓存生效）", elapsed2 < elapsed1,
          "%.3fs < %.3fs" % (elapsed2, elapsed1))
    check("5.2 _MODEL 已缓存", audio_motif._MODEL is not None)
    report["elapsed"] = {"first_sec": round(elapsed1, 3), "second_sec": round(elapsed2, 3),
                         "meta_first": r1["meta"]["elapsed_sec"], "meta_second": r5["meta"]["elapsed_sec"],
                         "model_load_sec": audio_motif._MODEL_LOAD_SEC}

    # ------------------------------------------------------------------
    # 汇总
    # ------------------------------------------------------------------
    passed = sum(1 for c in _CHECKS if c["ok"])
    total = len(_CHECKS)
    print()
    print("=" * 78)
    print("汇总: %d/%d 项 PASS" % (passed, total))
    failed = [c["name"] for c in _CHECKS if not c["ok"]]
    if failed:
        print("FAILED: " + "; ".join(failed))
    print("report: %s" % report_path)
    print("=" * 78)

    report["passed"] = passed
    report["total"] = total
    report["all_passed"] = (passed == total)
    try:
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        print("写 report.json 失败: %s" % exc)

    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
