# -*- coding: utf-8 -*-
"""多通道机架（Stem Rack）—— 替代单一 A/B 双轨硬切。

每个角色（lead / comp / bass / drums / pad）一条独立通道：
  - 独立 audio buffer / pos / gain / mute / reverb send
  - 独立 tail padding（1.8s，通道停用时自然衰减，不硬切）
  - 按小节边界整段切换，通道可独立延迟引入（intro_bars）

混音回调直接 sum 所有通道，指挥器（Conductor）负责启停与高光。
"""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE, "src"))

import numpy as np
import pretty_midi

from jazzamb.contracts import NoteEvent
from jazzamb.output.render import FLUIDSYNTH_EXE, SOUNDFONT_PATH, read_wav, write_wav
from jazzamb.output.timbre_orchestrator import Timbre, PALETTES

ROLES = ("lead", "comp", "bass", "drums", "pad")
TAIL_SEC = 1.8


@dataclass
class StemChannel:
    role: str
    audio: Optional[np.ndarray] = None
    pos: int = 0
    gain: float = 1.0
    mute: bool = False
    send: float = 0.0          # 混响发送量（简化：混入 5% 延迟）
    tail_sec: float = TAIL_SEC

    @property
    def loaded(self) -> bool:
        return self.audio is not None and len(self.audio) > 0

    def read(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, 2), dtype=np.float32)
        if not self.loaded or self.mute:
            self.pos += frames
            return out
        remaining = len(self.audio) - self.pos
        take = min(frames, max(0, remaining))
        if take > 0:
            out[:take] = self.audio[self.pos:self.pos + take]
        self.pos += frames
        return out

    def reset(self):
        self.audio = None
        self.pos = 0


class StemRack:
    """多通道机架：混音 + 通道状态。"""

    def __init__(self, sr: int = 44100, tail_sec: float = TAIL_SEC):
        self.sr = int(sr)
        self.tail_sec = float(tail_sec)
        self.channels: Dict[str, StemChannel] = {r: StemChannel(r, tail_sec=tail_sec) for r in ROLES}
        self._reverb_buffer = None

    # ---------------- 通道 ----------------
    def load(self, role: str, audio: np.ndarray, gain: float = 1.0, mute: bool = False):
        if role not in self.channels:
            raise KeyError(f"未知角色 {role}，可用: {ROLES}")
        ch = self.channels[role]
        ch.audio = audio
        ch.pos = 0
        ch.gain = float(gain)
        ch.mute = bool(mute)

    def set_gain(self, role: str, gain: float):
        self.channels[role].gain = max(0.0, min(1.0, float(gain)))

    def set_mute(self, role: str, mute: bool):
        self.channels[role].mute = bool(mute)

    def reset(self):
        for ch in self.channels.values():
            ch.reset()

    def rewind(self):
        """回到开头（保留已加载 audio，只归零播放位置）。"""
        for ch in self.channels.values():
            ch.pos = 0

    # ---------------- 混音 ----------------
    def mix(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, 2), dtype=np.float32)
        for ch in self.channels.values():
            seg = ch.read(frames)
            if ch.gain > 0 and not ch.mute:
                out += seg * ch.gain
        out = np.tanh(out * 1.05) * 0.95
        return np.ascontiguousarray(out, dtype=np.float32)

    def render(self, seconds: float, block: int = 1024) -> np.ndarray:
        blocks = []
        total = int(round(seconds * self.sr))
        done = 0
        while done < total:
            n = min(block, total - done)
            blocks.append(self.mix(n))
            done += n
        return np.concatenate(blocks, axis=0) if blocks else np.zeros((0, 2), dtype=np.float32)

    def status(self) -> dict:
        return {r: dict(loaded=ch.loaded, gain=round(ch.gain, 2), mute=ch.mute,
                        pos_sec=round(ch.pos / self.sr, 2),
                        duration=round(len(ch.audio) / self.sr, 2) if ch.loaded else 0.0)
                for r, ch in self.channels.items()}

    # ---------------- 导出 ----------------
    def export(self, path: str, seconds: float):
        audio = self.render(seconds)
        write_wav(path, audio, self.sr)
        return dict(path=path, seconds=round(len(audio) / self.sr, 2))


# --------------------------------------------------------------------------- #
# Stem 渲染（单角色 → WAV，带 1.8s 尾音）
# --------------------------------------------------------------------------- #
_PROG = {"lead": 66, "comp": 0, "bass": 32, "drums": 0, "pad": 89}


def render_stem(role: str, events: List[NoteEvent], bars: int, bpm: float,
                out_path: str, timbre: Optional[Timbre] = None, tail_sec: float = TAIL_SEC) -> dict:
    """把一个角色的 NoteEvent 渲染成独立 WAV（nominal + tail）。"""
    if not events:
        return dict(role=role, path=None, events=0, seconds=0.0)
    pm = pretty_midi.PrettyMIDI(initial_tempo=bpm, resolution=480)
    spb = 60.0 / bpm
    program = timbre.program if timbre else _PROG.get(role, 0)
    gain = timbre.gain if timbre else 1.0
    inst = pretty_midi.Instrument(program=program, is_drum=(role == "drums"), name=role)
    for e in events:
        s = max(0.0, e.beat * spb)
        en = max(s + 0.05, (e.beat + e.duration) * spb)
        inst.notes.append(pretty_midi.Note(velocity=int(max(1, min(127, e.velocity))),
                                           pitch=int(e.pitch), start=float(s), end=float(en)))
    pm.instruments.append(inst)
    mid = out_path[:-4] + ".mid"
    pm.write(mid)
    raw = out_path[:-4] + "_raw.wav"
    subprocess.run([FLUIDSYNTH_EXE, "-i", "-F", raw, "-r", "44100", "-g", "0.8",
                    SOUNDFONT_PATH, mid], capture_output=True, text=True, timeout=120)
    audio, sr = read_wav(raw)
    nominal = bars * 4.0 * 60.0 / bpm
    target = int(round((nominal + tail_sec) * sr))
    if len(audio) < target:
        audio = np.vstack([audio, np.zeros((target - len(audio), audio.shape[1]), dtype=audio.dtype)])
    else:
        audio = audio[:target]
    fade = min(int(0.08 * sr), len(audio))
    if fade > 0:
        audio[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
    write_wav(out_path, audio, sr)
    return dict(role=role, path=out_path, events=len(events),
                seconds=round(len(audio) / sr, 2), nominal=round(nominal, 2),
                tail=round(tail_sec, 2), program=program, gain=gain,
                timbre_name=timbre.name if timbre else "")
