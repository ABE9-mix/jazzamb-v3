# -*- coding: utf-8 -*-
"""音频 → 动机：Spotify basic-pitch 转写音频，再压成单声部主旋律。

三层管线：

1. ``transcribe_notes`` —— basic-pitch 多音模型输出 note_events
   （start/end 秒、MIDI pitch、amplitude），统一成 dict 并按 start 排序；
2. ``melody_from_notes`` —— 多音事件 → 「主旋律线」→ 与 motif_server
   ``current.json`` 的 ``melody`` 同构的 dict：

   * 音域收紧到 MIDI 48–88（越界的丢）；
   * 按 start 聚簇（簇首跨度 ≤ 0.08s 算同一组），每组取**最高音**（top voice）；
   * 在顶线候选里按 amplitude 做相对门限（0.60×峰值，且 ≥0.10），筛掉很弱的泛音/鬼影；
   * 按时间排序、最多取 ``max_notes`` 个；
   * 秒 → 拍：``beat = (start - first_start) * bpm / 60``，量化到 0.25 拍（1/16），
     第一个音 start_beat 恒为 0；duration_beats ≥ 0.25；
   * velocity = 40 + 80 * amplitude，clamp 到 30..120；
   * 派生字段（pitch_sequence / intervals / rhythm / contour / bars / range /
     velocity_mean）的算法与 ``motif_server.MotifStore._rebuild`` 保持一致；
3. ``audio_to_melody`` —— 一步到位；失败也不抛异常，返回
   ``{"ok": False, "error": ...}``，Flask 路由可以直接 jsonify。

**懒导入**：本模块顶层只用 stdlib。``basic_pitch`` 只在真正转写时才 import
（首次 import ~1s、warning 多，别在 serve 启动时付这个钱）。
模型只加载一次：``_MODEL`` 缓存 ``basic_pitch.inference.Model``（ONNX Runtime
session），第二次 predict 只花几十毫秒。

CLI::

    python -m jazzamb.engine.audio_motif path\\to\\audio.wav --bpm 112 --max-notes 16
"""
from __future__ import annotations

import importlib.util
import math
import os
import threading
import time
from typing import Any, Dict, List, Optional, Sequence

__all__ = [
    "AudioMotifError",
    "basic_pitch_available",
    "transcribe_notes",
    "melody_from_notes",
    "audio_to_melody",
    "classify_contour",
    "quantize_beat",
    "ALLOWED_AUDIO_EXTS",
    "PITCH_MIN",
    "PITCH_MAX",
    "BEAT_QUANT",
    "SOURCE",
    "MODEL_LABEL",
]


class AudioMotifError(Exception):
    """音频转动机失败（缺文件 / 不支持的格式 / 依赖缺失 / 推理异常）。"""


# 支持的音频后缀（basic-pitch 的 librosa.load 能吃的基本都列上）
ALLOWED_AUDIO_EXTS = frozenset({
    ".wav", ".wave", ".mp3", ".flac", ".ogg", ".oga", ".m4a", ".aac",
    ".aiff", ".aif", ".opus", ".wma", ".mp4",
})

PITCH_MIN = 48              # 主旋律合理音域下限（C3）
PITCH_MAX = 88              # 主旋律合理音域上限（E6）
BEAT_QUANT = 0.25           # 1/16 拍
CLUSTER_EPS_SEC = 0.08      # start 聚簇容差（秒）：差 ≤0.08s 视同一起
AMP_REL_FLOOR = 0.60        # 顶线音幅度门限：相对最强顶线音的比例
AMP_ABS_FLOOR = 0.10        # 顶线音幅度门限：绝对下限
GAP_MERGE_SEC = 0.05        # 小于这个值的缝隙视为连奏，并起来
SOURCE = "basic-pitch"
MODEL_LABEL = "icassp_2022/nmp.onnx"

# 模块级模型缓存：首次真正转写时才加载；_MODEL_LOCK 防止并发重复加载。
_MODEL: Any = None
_MODEL_LOCK = threading.Lock()
_MODEL_LOAD_SEC: Optional[float] = None


# ---------------------------------------------------------------------------
# 依赖探测 + 模型缓存
# ---------------------------------------------------------------------------
def basic_pitch_available() -> bool:
    """basic-pitch 是否可用：只用 find_spec 探测，不 import（避免付 0.9s 的导入）。"""
    try:
        if importlib.util.find_spec("basic_pitch") is None:
            return False
        # Windows 默认走 ONNX 模型（ICASSP_2022_MODEL_PATH → nmp.onnx），onnxruntime 也必须有
        return importlib.util.find_spec("onnxruntime") is not None
    except Exception:
        return False


def _get_model() -> Any:
    """返回缓存的 basic_pitch.inference.Model（首次加载，之后复用）。

    ONNX 路线的 Model.__init__ 就是 ort.InferenceSession(...)，很轻（~0.05s）；
    真正贵的是 basic_pitch 的首次 import 和第一次 predict 的预热。
    """
    global _MODEL, _MODEL_LOAD_SEC
    if _MODEL is not None:
        return _MODEL
    with _MODEL_LOCK:
        if _MODEL is not None:          # double-checked locking
            return _MODEL
        try:
            from basic_pitch import ICASSP_2022_MODEL_PATH
            from basic_pitch.inference import Model
        except Exception as exc:        # ImportError / import 期其它异常
            raise AudioMotifError("basic_pitch 不可用：%s" % (exc,)) from exc
        t0 = time.perf_counter()
        try:
            model = Model(ICASSP_2022_MODEL_PATH)
        except Exception as exc:
            raise AudioMotifError("basic_pitch 模型加载失败：%s" % (exc,)) from exc
        _MODEL_LOAD_SEC = time.perf_counter() - t0
        _MODEL = model
        return model


# ---------------------------------------------------------------------------
# 路径校验 / 时长
# ---------------------------------------------------------------------------
def _validate_audio_path(audio_path: Any) -> str:
    """检查路径存在 / 是文件 / 后缀受支持，返回绝对路径；否则 AudioMotifError。"""
    try:
        raw = os.fspath(audio_path)
    except TypeError as exc:
        raise AudioMotifError("audio_path 无效：%r" % (audio_path,)) from exc
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    path = os.path.abspath(os.path.expanduser(str(raw)))
    if not os.path.exists(path):
        raise AudioMotifError("音频文件不存在：%s" % path)
    if not os.path.isfile(path):
        raise AudioMotifError("audio_path 不是文件：%s" % path)
    ext = os.path.splitext(path)[1].lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        raise AudioMotifError("不支持的音频格式：%s（支持 wav / mp3 / flac / ogg / m4a 等）"
                              % (ext or "<无后缀>"))
    try:
        if os.path.getsize(path) <= 0:
            raise AudioMotifError("音频文件是空的：%s" % path)
    except OSError:
        pass
    return path


def _audio_duration_sec(path: str) -> float:
    """尽量读音频时长（秒）；读不到返回 0.0（不抛异常）。"""
    try:
        import soundfile as sf
        info = sf.info(path)
        if info.samplerate:
            return float(info.frames) / float(info.samplerate)
    except Exception:
        pass
    try:
        import librosa
        return float(librosa.get_duration(path=path))
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# 1) basic-pitch 转写
# ---------------------------------------------------------------------------
def transcribe_notes(audio_path: Any, *, onset_threshold: float = 0.5,
                     frame_threshold: float = 0.3,
                     minimum_note_length_ms: float = 100.0,
                     minimum_frequency: Optional[float] = None,
                     maximum_frequency: Optional[float] = None) -> List[Dict[str, Any]]:
    """basic-pitch 转写 → [{"start","end","pitch","amplitude"}, ...]，按 start 排序。

    失败（文件不存在 / 后缀不支持 / 依赖缺失 / 推理异常）统一 raise AudioMotifError。
    没检测到音符时返回 []（audio_to_melody 会把它转成 ok=False + error）。
    """
    path = _validate_audio_path(audio_path)
    try:
        from basic_pitch.inference import predict
    except Exception as exc:
        raise AudioMotifError("basic_pitch 不可用：%s" % (exc,)) from exc

    model = _get_model()
    try:
        _model_output, _midi_data, note_events = predict(
            path,
            model_or_model_path=model,
            onset_threshold=float(onset_threshold),
            frame_threshold=float(frame_threshold),
            minimum_note_length=float(minimum_note_length_ms),
            minimum_frequency=minimum_frequency,
            maximum_frequency=maximum_frequency,
        )
    except AudioMotifError:
        raise
    except Exception as exc:
        raise AudioMotifError("basic-pitch 推理失败：%s" % (exc,)) from exc

    notes: List[Dict[str, Any]] = []
    for ev in note_events or []:
        try:
            start = float(ev[0])
            end = float(ev[1])
            pitch = int(round(float(ev[2])))
            amplitude = float(ev[3])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if not (math.isfinite(start) and math.isfinite(end) and math.isfinite(amplitude)):
            continue
        if end < start:
            start, end = end, start
        notes.append({
            "start": round(start, 4),
            "end": round(end, 4),
            "pitch": pitch,
            "amplitude": round(max(0.0, min(1.0, amplitude)), 4),
        })
    notes.sort(key=lambda n: (n["start"], n["pitch"]))
    return notes


# ---------------------------------------------------------------------------
# 2) 多音事件 → 单声部主旋律 → melody dict
# ---------------------------------------------------------------------------
def classify_contour(pitches: Sequence[int]) -> str:
    """与 motif_server.classify_contour 同款：按首尾差与峰值位置粗分轮廓。"""
    p = [int(x) for x in pitches]
    if len(p) < 3:
        return "wave"
    first, last = p[0], p[-1]
    peak_idx = max(range(len(p)), key=lambda i: p[i])
    valley_idx = min(range(len(p)), key=lambda i: p[i])
    if last - first >= 3 and peak_idx >= len(p) - 2:
        return "asc"
    if first - last >= 3 and valley_idx >= len(p) - 2:
        return "desc"
    if 0 < peak_idx < len(p) - 1 and p[peak_idx] - min(first, last) >= 2:
        return "arch"
    return "wave"


def quantize_beat(value: float, step: float = BEAT_QUANT) -> float:
    """把拍值量化到最近 step（默认 0.25 拍 = 1/16），去掉浮点尾巴。"""
    try:
        step = float(step)
    except (TypeError, ValueError):
        step = BEAT_QUANT
    if step <= 0:
        step = BEAT_QUANT
    return round(round(float(value) / step) * step, 4)


def _coerce_note_events(note_events: Any) -> List[Dict[str, Any]]:
    """容错解析 note_events：接受 transcribe_notes 的 dict，也接受原始 tuple。"""
    out: List[Dict[str, Any]] = []
    if not note_events:
        return out
    for ev in note_events:
        try:
            if isinstance(ev, dict):
                start = float(ev.get("start"))
                end = float(ev.get("end", start))
                pitch = int(round(float(ev.get("pitch"))))
                amplitude = float(ev.get("amplitude", 1.0))
            else:
                start = float(ev[0])
                end = float(ev[1])
                pitch = int(round(float(ev[2])))
                amplitude = float(ev[3]) if len(ev) > 3 and ev[3] is not None else 1.0
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if not (math.isfinite(start) and math.isfinite(end) and math.isfinite(amplitude)):
            continue
        if end < start:
            start, end = end, start
        out.append({
            "start": max(0.0, start),
            "end": max(0.0, end),
            "pitch": pitch,
            "amplitude": max(0.0, min(1.0, amplitude)),
        })
    return out


def _top_voice_by_start(notes: List[Dict[str, Any]],
                        eps: float = CLUSTER_EPS_SEC) -> List[Dict[str, Any]]:
    """按 start 聚簇（以簇首为锚，跨度 ≤eps），每簇取最高 pitch 的那个音。"""
    if not notes:
        return []
    ordered = sorted(notes, key=lambda n: (n["start"], -n["pitch"], -n["amplitude"]))
    clusters: List[List[Dict[str, Any]]] = []
    cur: List[Dict[str, Any]] = []
    anchor = 0.0
    for n in ordered:
        if cur and (n["start"] - anchor) > eps:
            clusters.append(cur)
            cur = []
        if not cur:
            anchor = n["start"]
        cur.append(n)
    if cur:
        clusters.append(cur)

    top: List[Dict[str, Any]] = []
    for c in clusters:
        hi = max(x["pitch"] for x in c)
        cand = [x for x in c if x["pitch"] == hi]
        top.append(max(cand, key=lambda x: x["amplitude"]))
    return top


def _filter_weak_top_voice(top: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """在顶线候选里按 amplitude 相对门限筛掉很弱的泛音/鬼影。

    门限 = max(0.10, 0.60 * 峰值)；全被筛掉时回退原列表（至少留音）。
    """
    if not top:
        return []
    peak = max(n["amplitude"] for n in top)
    gate = max(AMP_ABS_FLOOR, AMP_REL_FLOOR * peak) if peak > 0 else 0.0
    kept = [n for n in top if n["amplitude"] >= gate]
    return kept or list(top)


def _empty_melody() -> Dict[str, Any]:
    """空 melody（字段齐全，和 motif_server 的 melody 同构）。"""
    return {
        "notes": [],
        "pitch_sequence": [],
        "intervals": [],
        "rhythm": [],
        "contour": "wave",
        "note_count": 0,
        "bars": 1,
        "range": [0, 0],
        "velocity_mean": 0.0,
    }


def _melody_dict(notes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """由已量化的 notes 计算派生字段（与 motif_server._rebuild 的算法一致）。"""
    notes = sorted(notes, key=lambda n: (n["start_beat"], n["pitch"]))
    if not notes:
        return _empty_melody()
    pitches = [int(n["pitch"]) for n in notes]
    intervals = [pitches[i + 1] - pitches[i] for i in range(len(pitches) - 1)]
    base = float(notes[0]["start_beat"])
    rhythm = [round(float(n["start_beat"]) - base, 4) for n in notes]
    max_end = max(float(n["start_beat"]) + float(n["duration_beats"]) for n in notes)
    bars = int(math.ceil(max_end / 4.0 - 1e-9))
    bars = max(1, bars)
    velocity_mean = round(sum(int(n["velocity"]) for n in notes) / float(len(notes)), 1)
    return {
        "notes": notes,
        "pitch_sequence": pitches,
        "intervals": intervals,
        "rhythm": rhythm,
        "contour": classify_contour(pitches),
        "note_count": len(pitches),
        "bars": bars,
        "range": [min(pitches), max(pitches)],
        "velocity_mean": velocity_mean,
    }


def melody_from_notes(note_events: List[Dict[str, Any]], *, bpm: float = 112,
                      max_notes: int = 16) -> Dict[str, Any]:
    """polyphonic note events → 单声部主旋律 → motif_server 同构 melody dict。

    note_events: [{"start": 秒, "end": 秒, "pitch": MIDI, "amplitude": 0..1}, ...]
    （也容错接受 basic-pitch 原始 tuple）。不改输入。
    """
    try:
        bpm_f = float(bpm)
    except (TypeError, ValueError):
        bpm_f = 112.0
    if not math.isfinite(bpm_f) or bpm_f <= 0:
        bpm_f = 112.0
    try:
        max_notes = int(max_notes)
    except (TypeError, ValueError):
        max_notes = 16
    max_notes = max(1, max_notes)

    notes = _coerce_note_events(note_events)
    notes = [n for n in notes if PITCH_MIN <= n["pitch"] <= PITCH_MAX]
    if not notes:
        return _empty_melody()

    top = _top_voice_by_start(notes)            # 每个 start 簇取最高音
    top = _filter_weak_top_voice(top)           # 相对 amplitude 门限筛弱音
    top.sort(key=lambda n: (n["start"], n["pitch"]))
    top = top[:max_notes]                       # 按时间顺序最多取 max_notes 个
    if not top:
        return _empty_melody()

    # 相邻音：重叠 → 截到下一个音起点（保持单声部）；极小的缝隙 → 并起来（连奏）
    spans: List[List[float]] = [[n["start"], n["end"]] for n in top]
    for i in range(len(spans) - 1):
        nxt = spans[i + 1][0]
        if spans[i][1] > nxt:
            spans[i][1] = nxt
        elif nxt - spans[i][1] <= GAP_MERGE_SEC:
            spans[i][1] = nxt

    first = top[0]["start"]
    out_notes: List[Dict[str, Any]] = []
    for i, n in enumerate(top):
        start_beat = quantize_beat((n["start"] - first) * bpm_f / 60.0)
        dur_beat = quantize_beat((spans[i][1] - n["start"]) * bpm_f / 60.0)
        if dur_beat < BEAT_QUANT:
            dur_beat = BEAT_QUANT
        velocity = int(round(40.0 + 80.0 * float(n["amplitude"])))
        velocity = max(30, min(120, velocity))
        out_notes.append({
            "pitch": int(n["pitch"]),
            "velocity": velocity,
            "start_beat": float(start_beat),
            "duration_beats": float(dur_beat),
            "channel": 1,
            "source": SOURCE,
        })

    return _melody_dict(out_notes)


# ---------------------------------------------------------------------------
# 3) 一步到位
# ---------------------------------------------------------------------------
def _bpm_out(bpm: float) -> Any:
    """meta.bpm：整数值用 int 输出（112 而不是 112.0）。"""
    try:
        f = float(bpm)
    except (TypeError, ValueError):
        return 112
    if not math.isfinite(f) or f <= 0:
        return 112
    return int(f) if f.is_integer() else round(f, 3)


def _make_meta(*, raw_note_count: int, duration_sec: float, elapsed_sec: float,
               bpm: float) -> Dict[str, Any]:
    return {
        "engine": "basic_pitch",
        "model": MODEL_LABEL,
        "raw_note_count": int(raw_note_count),
        "duration_sec": round(float(duration_sec), 3),
        "elapsed_sec": round(float(elapsed_sec), 3),
        "bpm": _bpm_out(bpm),
        "quantize": "1/16",
        "model_load_sec": round(float(_MODEL_LOAD_SEC or 0.0), 3),
    }


def audio_to_melody(audio_path: Any, *, bpm: float = 112, max_notes: int = 16,
                    **kw: Any) -> Dict[str, Any]:
    """一步到位：音频路径 → {"ok","note_count","melody","meta","error"}。

    不向调用方抛异常：文件不存在 / 后缀不支持 / 没检测到音符 / 推理失败，
    都返回 ok=False + 可读的 error 字符串。``**kw`` 转给 transcribe_notes
    （onset_threshold / frame_threshold / minimum_note_length_ms /
    minimum_frequency / maximum_frequency）。
    """
    t0 = time.perf_counter()
    try:
        notes = transcribe_notes(audio_path, **kw)
    except AudioMotifError as exc:
        elapsed = time.perf_counter() - t0
        return {
            "ok": False,
            "note_count": 0,
            "melody": _empty_melody(),
            "meta": _make_meta(raw_note_count=0, duration_sec=0.0,
                               elapsed_sec=elapsed, bpm=bpm),
            "error": str(exc),
        }
    except Exception as exc:                       # 兜底：任何意外都不炸 Flask
        elapsed = time.perf_counter() - t0
        return {
            "ok": False,
            "note_count": 0,
            "melody": _empty_melody(),
            "meta": _make_meta(raw_note_count=0, duration_sec=0.0,
                               elapsed_sec=elapsed, bpm=bpm),
            "error": "音频转动机意外失败：%s: %s" % (type(exc).__name__, exc),
        }

    if not notes:
        elapsed = time.perf_counter() - t0
        try:
            dur = _audio_duration_sec(os.fspath(audio_path))
        except Exception:
            dur = 0.0
        return {
            "ok": False,
            "note_count": 0,
            "melody": _empty_melody(),
            "meta": _make_meta(raw_note_count=0, duration_sec=dur,
                               elapsed_sec=elapsed, bpm=bpm),
            "error": "没有检测到音符（静音或音量过低）",
        }

    try:
        melody = melody_from_notes(notes, bpm=bpm, max_notes=max_notes)
    except Exception as exc:                       # 兜底
        elapsed = time.perf_counter() - t0
        return {
            "ok": False,
            "note_count": 0,
            "melody": _empty_melody(),
            "meta": _make_meta(raw_note_count=len(notes), duration_sec=0.0,
                               elapsed_sec=elapsed, bpm=bpm),
            "error": "主旋律提取失败：%s: %s" % (type(exc).__name__, exc),
        }

    if melody.get("note_count", 0) <= 0:
        elapsed = time.perf_counter() - t0
        return {
            "ok": False,
            "note_count": 0,
            "melody": melody,
            "meta": _make_meta(raw_note_count=len(notes), duration_sec=0.0,
                               elapsed_sec=elapsed, bpm=bpm),
            "error": "没有检测到有效音符（都在音域 48–88 之外）",
        }

    try:
        dur = _audio_duration_sec(os.fspath(audio_path))
    except Exception:
        dur = 0.0
    if dur <= 0:
        dur = max((float(n["end"]) for n in notes), default=0.0)
    elapsed = time.perf_counter() - t0
    return {
        "ok": True,
        "note_count": int(melody["note_count"]),
        "melody": melody,
        "meta": _make_meta(raw_note_count=len(notes), duration_sec=dur,
                           elapsed_sec=elapsed, bpm=bpm),
        "error": None,
    }


# ---------------------------------------------------------------------------
# CLI（可选）：python -m jazzamb.engine.audio_motif <path>
# ---------------------------------------------------------------------------
def _cli(argv: Optional[Sequence[str]] = None) -> int:
    import argparse
    import json

    ap = argparse.ArgumentParser(description="basic-pitch 音频 → motif_server 同构 melody")
    ap.add_argument("audio_path", help="wav / mp3 / flac / ogg / m4a ...")
    ap.add_argument("--bpm", type=float, default=112)
    ap.add_argument("--max-notes", type=int, default=16)
    ap.add_argument("--onset-threshold", type=float, default=0.5)
    ap.add_argument("--frame-threshold", type=float, default=0.3)
    ap.add_argument("--minimum-note-length-ms", type=float, default=100.0)
    args = ap.parse_args(argv)

    result = audio_to_melody(
        args.audio_path, bpm=args.bpm, max_notes=args.max_notes,
        onset_threshold=args.onset_threshold,
        frame_threshold=args.frame_threshold,
        minimum_note_length_ms=args.minimum_note_length_ms,
    )
    if result["ok"]:
        m = result["melody"]
        print("ok=True note_count=%d bars=%d contour=%s range=%s velocity_mean=%s"
              % (m["note_count"], m["bars"], m["contour"], m["range"], m["velocity_mean"]))
        print("pitch_sequence:", m["pitch_sequence"])
        print("intervals:", m["intervals"])
        print("elapsed_sec: %s (model_load_sec %s)"
              % (result["meta"]["elapsed_sec"], result["meta"]["model_load_sec"]))
        print(json.dumps(result["melody"]["notes"], ensure_ascii=False, indent=2))
    else:
        print("ok=False error=%s" % result["error"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_cli())
