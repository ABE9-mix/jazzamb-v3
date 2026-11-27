# -*- coding: utf-8 -*-
"""NoteEvent[] → MIDI → WAV（FluidSynth），并做精确裁尾。

关键点：
- 以「最后一个音符结束拍」作为音乐上的最后拍点；
- 只保留到最后拍点 + 0.3s，随后做 30ms 余弦淡出；
- FluidSynth 默认会产生数秒 release/reverb 尾巴，这里全部裁掉，避免尾部静音。
"""
from __future__ import annotations

import math
import os
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pretty_midi

from jazzamb.contracts import MusicalParams, NoteEvent


# 用户给定的本机固定路径；也可用环境变量覆盖。
DEFAULT_FLUIDSYNTH = r"F:\Audio\jazz-prototype\tools\fluidsynth\bin\fluidsynth.exe"
DEFAULT_SOUNDFONT = r"F:\Audio\jazz-prototype\soundfonts\GeneralUser-GS.sf2"
FLUIDSYNTH_EXE = os.environ.get("FLUIDSYNTH_EXE", DEFAULT_FLUIDSYNTH)
SOUNDFONT_PATH = os.environ.get("JAZZAMB_SOUNDFONT", DEFAULT_SOUNDFONT)

DEFAULT_SR = 44100
TAIL_SECONDS = 0.30
FADE_SECONDS = 0.03
FADE_IN_SECONDS = 0.008

# 声部 → (MIDI 通道, program, 是否鼓, CC7 音量)
_VOICE_MAP = {
    "drums": (9, 0, True, 108),
    "bass": (0, 32, False, 96),
    "comp": (1, 4, False, 82),
    "pad": (2, 89, False, 64),
    "lead": (3, 65, False, 92),
}
_VOICE_FALLBACK = {
    "rhythm": "drums",
    "harmony": "comp",
    "lead": "lead",
    "drums": "drums",
    "bass": "bass",
    "comp": "comp",
    "pad": "pad",
}


@dataclass
class RenderResult:
    path: str
    total_seconds: float
    last_beat: float
    last_beat_seconds: float
    tail_silence_seconds: float
    start_silence_seconds: float
    longest_silent_seconds: float
    rms_before_last_beat: float
    peak: float
    sample_rate: int
    source: str
    event_count: int
    original_seconds: float = 0.0
    engine_error: str = ""


# ======================================================================
# 本地兜底素材：契约引擎未就绪时也能独立验证音频链路
# ======================================================================
def _stub_events(params: MusicalParams, bars: int, seed: int = 0) -> List[NoteEvent]:
    """生成一段可听的爵士氛围事件流（鼓/贝斯/电钢/垫/稀疏主奏）。

    这不是音乐引擎的替代品，只用于 AudioDeck 模块独立验证。每小节都有
    持续 pad，最后一个小节的 pad 正好在第 bars*4 拍结束。
    """
    bars = max(1, int(bars))
    style = (params.style or "jp_club_jazz").lower()
    swing = float(params.swing or (0.66 if "swing" in style else 0.0))
    events: List[NoteEvent] = []

    # 和声：根音 + 上声部音簇（MIDI 音高）
    if "swing" in style or "us_" in style:
        progression = [
            ("C7", 36, [48, 52, 55, 58, 62]),
            ("F7", 41, [53, 57, 60, 63, 67]),
            ("G7", 43, [55, 59, 62, 65, 69]),
            ("C7", 36, [48, 52, 55, 58, 62]),
        ]
        lead_pool = [67, 69, 70, 72, 74, 76, 79]
    else:
        progression = [
            ("Dm9", 38, [50, 53, 57, 60, 64]),
            ("G13", 43, [53, 57, 59, 64, 69]),
            ("Cmaj9", 36, [48, 52, 55, 59, 62]),
            ("Am11", 45, [55, 59, 60, 64, 67]),
        ]
        lead_pool = [62, 64, 65, 67, 69, 72, 74, 76]

    rng = np.random.default_rng(20261126 + int(seed))
    for bar in range(bars):
        base = bar * 4.0
        name, root, voicing = progression[bar % len(progression)]

        # 1) Pad：整小节长音，保证每个采样时刻都有底层空气感
        for pitch in voicing[:4]:
            events.append(NoteEvent(beat=base, pitch=int(pitch - 12 if pitch > 60 else pitch),
                                    duration=4.0, velocity=42, bus="harmony", voice="pad"))

        # 2) 电钢 comp：第 1 拍与第 3 拍的和弦短句
        for beat_off, dur, vel in ((0.0, 1.7, 74), (2.0, 1.4, 66)):
            for i, pitch in enumerate(voicing[1:5]):
                events.append(NoteEvent(beat=base + beat_off, pitch=int(pitch),
                                        duration=dur, velocity=max(30, vel - i * 4),
                                        bus="harmony", voice="comp"))

        # 3) Bass：根音—五度—根音八度—导音，四分音符骨架
        bass_pattern = [(0.0, root, 1.0, 92), (1.0, root + 7, 0.9, 78),
                        (2.0, root + 12, 1.0, 86), (3.0, root + (7 if bar % 2 else 10), 0.8, 74)]
        for beat_off, pitch, dur, vel in bass_pattern:
            events.append(NoteEvent(beat=base + beat_off, pitch=int(pitch),
                                    duration=dur, velocity=vel, bus="rhythm", voice="bass"))

        # 4) 鼓：提供连续脉冲，最后拍点之前不会出现空白
        if "swing" in style or "us_" in style:
            ride_offsets = [0.0, 1.0, 2.0, 3.0, 0.66, 1.66, 2.66, 3.66]
            for off in ride_offsets:
                events.append(NoteEvent(beat=base + off, pitch=51, duration=0.22,
                                        velocity=62 if abs(off - round(off)) < 1e-6 else 48,
                                        bus="rhythm", voice="drums"))
            for beat_off in (0.0, 2.0):
                events.append(NoteEvent(beat=base + beat_off, pitch=36, duration=0.18,
                                        velocity=96, bus="rhythm", voice="drums"))
            for beat_off in (1.0, 3.0):
                events.append(NoteEvent(beat=base + beat_off, pitch=38, duration=0.18,
                                        velocity=82, bus="rhythm", voice="drums"))
        else:
            for beat_off in (0.0, 1.0, 2.0, 3.0):
                events.append(NoteEvent(beat=base + beat_off, pitch=36, duration=0.20,
                                        velocity=94, bus="rhythm", voice="drums"))
            for beat_off in (1.0, 3.0):
                events.append(NoteEvent(beat=base + beat_off, pitch=38, duration=0.18,
                                        velocity=78, bus="rhythm", voice="drums"))
            for half in [i * 0.5 for i in range(8)]:
                events.append(NoteEvent(beat=base + half, pitch=42 if half % 1 else 44,
                                        duration=0.08, velocity=42, bus="rhythm", voice="drums"))

        # 5) 主奏：隔小节出现短动机，句尾落在第 4 拍附近
        if bar % 2 == 1 and float(params.airiness) < 0.95:
            motif = [
                (2.5, rng.choice(lead_pool), 0.45, 70),
                (2.95, rng.choice(lead_pool), 0.35, 64),
                (3.45, rng.choice(lead_pool), 0.45, 72),
            ]
            for off, pitch, dur, vel in motif:
                events.append(NoteEvent(beat=base + off, pitch=int(pitch),
                                        duration=dur, velocity=int(vel), bus="lead", voice="lead"))

    # 统一保证最后拍点正好等于 bars*4：补一个轻 pad 长音
    last_beat = bars * 4.0
    if not any(abs((e.beat + e.duration) - last_beat) < 1e-6 for e in events):
        events.append(NoteEvent(beat=last_beat - 0.5, pitch=60, duration=0.5,
                                velocity=32, bus="harmony", voice="pad"))
    events.sort(key=lambda e: (e.beat, e.pitch, e.voice))
    return events


def _normalise_events(events: Iterable[NoteEvent]) -> List[NoteEvent]:
    out: List[NoteEvent] = []
    for event in events:
        try:
            beat = float(event.beat)
            pitch = int(event.pitch)
            duration = float(event.duration)
            velocity = int(event.velocity)
            bus = str(event.bus)
            voice = str(event.voice)
        except Exception:
            continue
        if not math.isfinite(beat) or not math.isfinite(duration):
            continue
        if duration <= 0 or beat < 0:
            continue
        out.append(NoteEvent(beat=beat, pitch=max(0, min(127, pitch)),
                             duration=max(0.01, duration),
                             velocity=max(1, min(127, velocity)), bus=bus, voice=voice))
    return out


def generate_segment(params: MusicalParams, bars: Optional[int] = None,
                     seed: Optional[int] = None, force_stub: bool = False,
                     verbose: bool = False) -> Tuple[List[NoteEvent], str, str]:
    """调用契约引擎；不可用时回退 _stub_events。

    返回 (events, source, engine_error)。source ∈ {"engine", "stub"}。
    """
    bars = int(bars or params.bars_per_segment or 8)
    if not force_stub:
        try:
            from jazzamb.engine.rhythm import generate_rhythm_harmony
            from jazzamb.engine.lead import generate_lead
            rhythm = list(generate_rhythm_harmony(params, bars))
            lead = list(generate_lead(params, bars, seed=seed))
            events = _normalise_events(rhythm + lead)
            if events:
                return events, "engine", ""
            raise RuntimeError("契约引擎返回空事件流")
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            if verbose:
                print(f"[render] 契约引擎不可用，使用本地 _stub_events(): {error}")
        else:
            error = ""
    else:
        error = "force_stub=True"
    events = _stub_events(params, bars, seed=0 if seed is None else int(seed))
    return events, "stub", error


# ======================================================================
# MIDI 写出
# ======================================================================
def _voice_of(event: NoteEvent) -> str:
    voice = (event.voice or "").strip().lower()
    if voice in _VOICE_MAP:
        return voice
    return _VOICE_FALLBACK.get((event.bus or "").strip().lower(), "comp")


def events_to_midi(events: Sequence[NoteEvent], bpm: float, midi_path: str,
                   bars: Optional[int] = None) -> float:
    """把 NoteEvent 写成多通道 MIDI，返回最后拍点（拍）。"""
    bpm = float(bpm)
    if bpm <= 0:
        raise ValueError("bpm 必须大于 0")
    events = _normalise_events(events)
    if not events:
        raise ValueError("事件流为空，未执行渲染")
    pm = pretty_midi.PrettyMIDI(initial_tempo=bpm, resolution=960)
    seconds_per_beat = 60.0 / bpm
    grouped: dict[str, list[NoteEvent]] = {}
    for event in events:
        grouped.setdefault(_voice_of(event), []).append(event)

    last_beat = max(e.beat + e.duration for e in events)
    if bars:
        last_beat = max(last_beat, float(bars) * 4.0)
    for voice, voice_events in grouped.items():
        channel, program, is_drum, volume = _VOICE_MAP[voice]
        inst = pretty_midi.Instrument(program=program, is_drum=is_drum, name=voice)
        inst.channel = channel
        # CC7 音量与 CC10 声像：让 pad 退后、lead 居中、鼓稍偏右
        inst.control_changes.append(pretty_midi.ControlChange(number=7, value=volume, time=0.0))
        pan = {"drums": 70, "bass": 58, "comp": 48, "pad": 56, "lead": 64}.get(voice, 64)
        inst.control_changes.append(pretty_midi.ControlChange(number=10, value=pan, time=0.0))
        for event in voice_events:
            start = max(0.0, float(event.beat) * seconds_per_beat)
            end = max(start + 0.02, (float(event.beat) + float(event.duration)) * seconds_per_beat)
            inst.notes.append(pretty_midi.Note(
                velocity=int(max(1, min(127, event.velocity))),
                pitch=int(max(0, min(127, event.pitch))),
                start=start,
                end=end,
            ))
        pm.instruments.append(inst)

    os.makedirs(os.path.dirname(os.path.abspath(midi_path)) or ".", exist_ok=True)
    pm.write(midi_path)
    return float(last_beat)


# ======================================================================
# WAV 读写 / 分析
# ======================================================================
def read_wav(path: str) -> Tuple[np.ndarray, int]:
    """读取 WAV 为 float32 [N, 2]。支持 16/24/32-bit PCM。"""
    with wave.open(path, "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    if sampwidth == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sampwidth == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        ints = (b[:, 0].astype(np.int32) |
                (b[:, 1].astype(np.int32) << 8) |
                (b[:, 2].astype(np.int32) << 16))
        ints = np.where(ints & 0x800000, ints - 0x1000000, ints)
        data = ints.astype(np.float32) / 8388608.0
    elif sampwidth == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"不支持的 WAV 位深: {sampwidth * 8} bit")
    if n_channels == 1:
        data = np.stack([data, data], axis=1)
    else:
        data = data.reshape(-1, n_channels)[:, :2]
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
    return np.ascontiguousarray(data, dtype=np.float32), int(sr)


def write_wav(path: str, audio: np.ndarray, sr: int) -> None:
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim == 1:
        audio = np.stack([audio, audio], axis=1)
    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    audio = np.clip(audio[:, :2], -1.0, 1.0)
    pcm = (audio * 32767.0).astype("<i2")
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())


def rms_envelope(audio: np.ndarray, sr: int, window_ms: float = 10.0) -> np.ndarray:
    mono = np.mean(np.asarray(audio, dtype=np.float32), axis=1) if np.asarray(audio).ndim == 2 else np.asarray(audio, dtype=np.float32)
    win = max(1, int(round(sr * float(window_ms) / 1000.0)))
    n = len(mono) // win
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    frames = mono[:n * win].reshape(n, win)
    return np.sqrt(np.mean(frames * frames, axis=1)).astype(np.float32)


def analyze_audio(audio: np.ndarray, sr: int, last_beat_seconds: float,
                  threshold: float = 0.005, window_ms: float = 10.0) -> Dict[str, float]:
    """计算起止静音、最后拍点附近的 RMS，供 Gate1 客观判定。"""
    total = len(audio) / float(sr) if len(audio) else 0.0
    env = rms_envelope(audio, sr, window_ms=window_ms)
    win = max(1, int(round(sr * float(window_ms) / 1000.0)))
    active = np.flatnonzero(env >= threshold)
    if len(active) == 0:
        first_active_sec = total
        tail_sec = total
    else:
        first_active_sec = float(active[0] * window_ms / 1000.0)
        tail_sec = max(0.0, total - float((active[-1] + 1) * win) / sr)
    # 最后拍点前 30ms 的平均 RMS（证明拍点处不是提前收干净了）
    idx = int(round(last_beat_seconds * sr))
    pre_start = max(0, idx - int(0.03 * sr))
    pre_end = max(pre_start + 1, min(len(audio), idx))
    mono = np.mean(audio[pre_start:pre_end], axis=1) if len(audio) else np.zeros(1)
    rms_last = float(np.sqrt(np.mean(mono * mono))) if len(mono) else 0.0
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    # 连续低于阈值的最长片段（全局），用于证明片段内部没有长段空白
    silent = env < threshold
    longest_run = 0
    current_run = 0
    for value in silent:
        if value:
            current_run += 1
            longest_run = max(longest_run, current_run)
        else:
            current_run = 0
    return {
        "total_seconds": round(total, 6),
        "start_silence_seconds": round(first_active_sec, 6),
        "tail_silence_seconds": round(tail_sec, 6),
        "longest_silent_seconds": round(longest_run * window_ms / 1000.0, 6),
        "rms_before_last_beat": round(rms_last, 6),
        "peak": round(peak, 6),
        "threshold": threshold,
        "window_ms": window_ms,
    }


# ======================================================================
# FluidSynth 渲染 + 精确裁尾
# ======================================================================
def _render_midi_with_fluidsynth(midi_path: str, wav_path: str,
                                 samplerate: int = DEFAULT_SR, gain: float = 0.65) -> float:
    if not os.path.exists(FLUIDSYNTH_EXE):
        raise FileNotFoundError(f"FluidSynth 不存在: {FLUIDSYNTH_EXE}")
    if not os.path.exists(SOUNDFONT_PATH):
        raise FileNotFoundError(f"SoundFont 不存在: {SOUNDFONT_PATH}")
    cmd = [
        FLUIDSYNTH_EXE, "-i",
        "-F", wav_path,
        "-r", str(int(samplerate)),
        "-g", str(float(gain)),
        "-T", "wav",
        SOUNDFONT_PATH, midi_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0 or not os.path.exists(wav_path) or os.path.getsize(wav_path) < 2000:
        raise RuntimeError(
            "FluidSynth 渲染失败: "
            f"rc={proc.returncode}, stdout={proc.stdout[-500:]!r}, stderr={proc.stderr[-500:]!r}"
        )
    with wave.open(wav_path, "rb") as wf:
        return wf.getnframes() / float(wf.getframerate())


def _trim_and_fade(audio: np.ndarray, sr: int, last_beat_seconds: float,
                   tail_seconds: float = TAIL_SECONDS,
                   fade_seconds: float = FADE_SECONDS,
                   fade_in_seconds: float = FADE_IN_SECONDS) -> np.ndarray:
    target_n = int(round((last_beat_seconds + tail_seconds) * sr))
    if len(audio) >= target_n:
        out = audio[:target_n].copy()
    else:
        out = np.pad(audio, ((0, target_n - len(audio)), (0, 0)), mode="constant")
    # 去直流，避免淡出后残留偏移
    if len(out):
        out -= np.mean(out, axis=0, keepdims=True)
    peak = float(np.max(np.abs(out))) if len(out) else 0.0
    if peak > 0:
        out = out / peak * 0.88
    # 极短淡入，避免起音爆音
    n_in = min(len(out), max(1, int(round(fade_in_seconds * sr))))
    if n_in > 1:
        out[:n_in] *= np.linspace(0.0, 1.0, n_in, dtype=np.float32)[:, None]
    # 短余弦淡出：尾部没有硬切，也不会留下长段零
    n_fade = min(len(out), max(1, int(round(fade_seconds * sr))))
    if n_fade > 1:
        curve = np.cos(np.linspace(0.0, math.pi / 2.0, n_fade, dtype=np.float32)) ** 2
        out[-n_fade:] *= curve[:, None]
    return np.ascontiguousarray(out, dtype=np.float32)


def render_note_events(events: Sequence[NoteEvent], params: MusicalParams,
                       out_path: str, bars: Optional[int] = None,
                       samplerate: int = DEFAULT_SR,
                       tail_seconds: float = TAIL_SECONDS,
                       fade_seconds: float = FADE_SECONDS,
                       source: str = "stub", engine_error: str = "") -> RenderResult:
    """NoteEvent[] → MIDI → FluidSynth WAV，精确裁到「最后拍点 + 0.3s」。"""
    events = _normalise_events(events)
    if not events:
        raise ValueError("事件流为空，未执行渲染")
    bars = int(bars or params.bars_per_segment or 8)
    bpm = float(params.bpm)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="jazzamb_render_") as tmp:
        mid_path = os.path.join(tmp, "segment.mid")
        raw_wav = os.path.join(tmp, "segment_raw.wav")
        last_beat = events_to_midi(events, bpm, mid_path, bars=bars)
        # 片段的小节长度是音乐上的硬边界：即使最后一个音提前 0.05 拍收尾，
        # 也保留到第 bars 小节末的「最后拍点」，再附加 0.3s release 窗口。
        if bars:
            last_beat = max(last_beat, float(bars) * 4.0)
        last_beat_sec = last_beat * 60.0 / bpm
        original_seconds = _render_midi_with_fluidsynth(
            mid_path, raw_wav, samplerate=samplerate, gain=0.65
        )
        raw_audio, raw_sr = read_wav(raw_wav)
        if raw_sr != samplerate:
            raise RuntimeError(f"FluidSynth 输出采样率 {raw_sr} != 请求 {samplerate}")
        audio = _trim_and_fade(raw_audio, samplerate, last_beat_sec,
                               tail_seconds=tail_seconds, fade_seconds=fade_seconds)
        write_wav(out_path, audio, samplerate)
    metrics = analyze_audio(audio, samplerate, last_beat_sec)
    return RenderResult(
        path=os.path.abspath(out_path),
        total_seconds=metrics["total_seconds"],
        last_beat=float(last_beat),
        last_beat_seconds=round(last_beat_sec, 6),
        tail_silence_seconds=metrics["tail_silence_seconds"],
        start_silence_seconds=metrics["start_silence_seconds"],
        longest_silent_seconds=metrics["longest_silent_seconds"],
        rms_before_last_beat=metrics["rms_before_last_beat"],
        peak=metrics["peak"],
        sample_rate=samplerate,
        source=source,
        event_count=len(events),
        original_seconds=round(original_seconds, 6),
        engine_error=engine_error,
    )


# 便于其他模块引用的别名
render_events_to_wav = render_note_events


def render_segment(params: MusicalParams, bars: Optional[int] = None,
                   out_path: Optional[str] = None, seed: Optional[int] = None,
                   force_stub: bool = False, verbose: bool = False) -> RenderResult:
    """生成 + 渲染一步到位，返回 RenderResult（含客观指标）。"""
    bars = int(bars or params.bars_per_segment or 8)
    events, source, error = generate_segment(params, bars=bars, seed=seed,
                                             force_stub=force_stub, verbose=verbose)
    if out_path is None:
        out_path = os.path.join("data", "segments", f"segment_{params.style}_{bars}bars.wav")
    return render_note_events(events, params, out_path, bars=bars, source=source, engine_error=error)


__all__ = [
    "RenderResult", "generate_segment", "events_to_midi", "read_wav", "write_wav",
    "rms_envelope", "analyze_audio", "render_note_events", "render_events_to_wav",
    "render_segment", "_stub_events", "FLUIDSYNTH_EXE", "SOUNDFONT_PATH",
]
