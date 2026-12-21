# -*- coding: utf-8 -*-
"""动机库（Motif Bank）——手机演奏输入与生成引擎之间的适配层。

职责
----
1. 读取 ``data/motifs/current.json``（由 ``motif_server.py`` 写入）；
2. 把「旋律动机」转换成 :class:`jazzamb.engine.lead.MotifTheme`，
   供 ``lead.generate_lead()`` 作为主题 A 使用；
3. 把「律动动机」转换成 :class:`RhythmPattern`，并提供
   :func:`render_drum_events` / :func:`render_bass_events`，
   让 ``rhythm.generate_rhythm_harmony()`` 可以用用户的鼓型与贝斯线；
4. 提供 :func:`motif_prompt`，把动机转成可读 prompt（Transformer lead 可用）。

设计原则
--------
- **只读**：本模块绝不写 ``current.json``，写入只发生在 ``motif_server.py``。
- **零侵入**：文件不存在 / JSON 损坏 / 无有效音符时，所有 API 返回 None / []，
  引擎保持原有行为。
- **可独立测试**：不依赖 Flask、不依赖 sounddevice，可单独 import。

消费语义（P5 · 素材消费修正）
------------------------------
1. **按内容存在性消费，不看 `input_mode`**：
   melody 有音符 → lead 用旋律动机；rhythm 有鼓点 → drums/bass 用律动；
   两者可同时生效（作用于不同声部，本就不冲突）。
   `input_mode` 只作为 UI 状态（``active_input_mode()``），不再参与引擎消费决策。
   —— 旧实现让模式互斥，用户「先录旋律、再切律动加鼓、按 ✓」时旋律被整段丢弃。
2. **已确认快照优先**：``motif_server`` 在 commit 时把当时的 melody / rhythm
   完整副本写进顶层 ``committed`` 块；引擎一律优先读它（ⓘ ``motion`` 不进快照，
   它本来就是实时的）。没有 ``committed`` 块时回退读 live 字段（向后兼容旧文件）。
   这样「✓ 才生效」成立：确认后继续弹的音不会在下次重建里被顺带采用。
3. 来源判定统一走 :func:`motif_consumption()`：``committed`` / ``live`` / ``none``，
   并给出 ``empty``（已确认但没有任何可消费素材）。

数据 schema 见 ``docs/MOTIF_INPUT_PLAN.md`` 第 5 节。
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from jazzamb.contracts import MusicalParams, NoteEvent

# ---------------------------------------------------------------------------
# 路径与常量
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = PROJECT_ROOT / "data" / "motifs" / "current.json"
SCHEMA_VERSION = 2

#: 已确认快照块（由 motif_server 在 commit 时写入；本模块只读）
COMMITTED_KEY = "committed"
#: 消费来源：已确认快照 / 实时内容（旧文件回退）/ 无可用文件
SOURCE_COMMITTED = "committed"
SOURCE_LIVE = "live"
SOURCE_NONE = "none"

# General MIDI 鼓音色 → 轨道名
DRUM_TRACK_MAP: Dict[int, str] = {
    35: "kick", 36: "kick",
    37: "rim", 38: "snare", 39: "clap", 40: "snare",
    41: "tom", 42: "hat", 43: "tom", 44: "hat", 45: "tom",
    46: "open_hat", 47: "tom", 48: "tom", 49: "crash", 50: "tom",
    51: "ride", 52: "crash", 53: "ride", 54: "perc", 55: "crash",
    56: "perc", 57: "crash", 58: "perc", 59: "perc",
}

TRACK_LABELS: Dict[str, str] = {
    "kick": "Kick", "snare": "Snare", "hat": "Hat", "open_hat": "Open Hat",
    "clap": "Clap", "rim": "Rim", "tom": "Tom", "crash": "Crash",
    "ride": "Ride", "perc": "Perc",
}


# ---------------------------------------------------------------------------
# 数据类
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RhythmHit:
    """一个鼓点：第 step 个 16 分步、音高 note、力度 velocity。"""
    step: int
    note: int
    velocity: int = 100
    track: str = "perc"


@dataclass
class RhythmPattern:
    """用户律动动机（1–2 小节循环）。"""
    bpm: int = 112
    bars: int = 1
    steps_per_bar: int = 16
    events: Tuple[RhythmHit, ...] = ()
    tracks: Dict[str, Tuple[int, ...]] = field(default_factory=dict)
    updated_at: str = ""

    @property
    def total_steps(self) -> int:
        return max(1, int(self.bars) * int(self.steps_per_bar))

    @property
    def hit_count(self) -> int:
        return len(self.events)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bpm": self.bpm,
            "bars": self.bars,
            "steps_per_bar": self.steps_per_bar,
            "events": [
                {"step": h.step, "note": h.note, "velocity": h.velocity, "track": h.track}
                for h in self.events
            ],
            "tracks": {k: list(v) for k, v in self.tracks.items()},
            "note_count": len(self.events),
            "updated_at": self.updated_at,
        }


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _file_path(path: Optional[Path] = None) -> Path:
    if path is not None:
        return Path(path)
    env = os.environ.get("JAZZAMB_MOTIF_FILE")
    return Path(env) if env else DEFAULT_PATH


def _is_expired(data: Dict[str, Any]) -> bool:
    """根据 updated_at 判断是否过期（默认 0 = 不过期）。"""
    ttl = _safe_float(os.environ.get("JAZZAMB_MOTIF_TTL", "0"), 0.0)
    if ttl <= 0:
        return False
    updated = str(data.get("updated_at") or "")
    if not updated:
        return False
    try:
        dt = datetime.fromisoformat(updated)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds()
        return age > ttl
    except Exception:
        return False


def _classify_contour(pitches: Sequence[int]) -> str:
    """按首尾差与峰值位置粗分轮廓：asc / desc / arch / wave。"""
    if len(pitches) < 3:
        return "wave"
    first, last = int(pitches[0]), int(pitches[-1])
    peak_idx = max(range(len(pitches)), key=lambda i: pitches[i])
    valley_idx = min(range(len(pitches)), key=lambda i: pitches[i])
    if last - first >= 3 and peak_idx >= len(pitches) - 2:
        return "asc"
    if first - last >= 3 and valley_idx >= len(pitches) - 2:
        return "desc"
    if 0 < peak_idx < len(pitches) - 1 and pitches[peak_idx] - min(first, last) >= 2:
        return "arch"
    return "wave"


def _fmt_num(value: float) -> str:
    text = f"{float(value):.3f}".rstrip("0").rstrip(".")
    return text or "0"


# ---------------------------------------------------------------------------
# 素材来源解析（committed 快照 > live 回退）
# ---------------------------------------------------------------------------
def _block_of(data: Any) -> Tuple[str, Dict[str, Any]]:
    """在一份 ``current.json`` 里挑出「引擎该消费」的那一块素材。

    优先级：已确认快照 ``committed`` → 实时内容（顶层 ``melody`` / ``rhythm``）。

    - ``committed`` 是**非空 dict** → 认定存在快照，**即使里面 melody/rhythm 都是空的**
      也照样用它（快照为空 = 用户确认时就是空的，绝不回退去看 live，否则「✓ 才生效」
      又被打穿）。
    - ``committed`` 缺失 / 不是 dict / 是空 dict → 回退 live（向后兼容旧文件：
      现有 current.json 没有该块）。

    Returns:
        (来源, 素材块)。来源为 ``SOURCE_COMMITTED`` 或 ``SOURCE_LIVE``。
    """
    if not isinstance(data, dict):
        return SOURCE_LIVE, {}
    block = data.get(COMMITTED_KEY)
    if isinstance(block, dict) and block:
        return SOURCE_COMMITTED, block
    return SOURCE_LIVE, data


def _melody_of(block: Dict[str, Any]) -> Dict[str, Any]:
    melody = block.get("melody") if isinstance(block, dict) else None
    return melody if isinstance(melody, dict) else {}


def _rhythm_of(block: Dict[str, Any]) -> Dict[str, Any]:
    rhythm = block.get("rhythm") if isinstance(block, dict) else None
    return rhythm if isinstance(rhythm, dict) else {}


def _melody_note_count(melody: Dict[str, Any]) -> int:
    """旋律音符数：取 note_count / pitch_sequence / notes 三者里最可信的那个最大值。

    motif_server 一般三者一致；手写或半截文件可能只有其中一个，
    这里取 max 以免「有素材却被判成空」。
    """
    if not isinstance(melody, dict):
        return 0
    counts = [max(0, _safe_int(melody.get("note_count"), 0))]
    pitches = melody.get("pitch_sequence")
    if isinstance(pitches, (list, tuple)):
        counts.append(len(pitches))
    notes = melody.get("notes")
    if isinstance(notes, (list, tuple)):
        counts.append(len(notes))
    return max(counts)


def _rhythm_hit_count(rhythm: Dict[str, Any]) -> int:
    """鼓点数：取 note_count / events / tracks 步数之和的最大值（同上）。"""
    if not isinstance(rhythm, dict):
        return 0
    counts = [max(0, _safe_int(rhythm.get("note_count"), 0))]
    events = rhythm.get("events")
    if isinstance(events, (list, tuple)):
        counts.append(len(events))
    tracks = rhythm.get("tracks")
    if isinstance(tracks, dict):
        counts.append(sum(len(v) for v in tracks.values() if isinstance(v, (list, tuple))))
    return max(counts)


def motif_source(path: Optional[Path] = None) -> str:
    """当前会消费哪份素材：``"committed"`` / ``"live"`` / ``"none"``。"""
    data = load_current(path)
    if not data:
        return SOURCE_NONE
    return _block_of(data)[0]


def motif_consumption(path: Optional[Path] = None) -> Dict[str, Any]:
    """给 serve 用的消费摘要：来源 / 是否有快照 / 素材数量 / 是否为空。

    Returns:
        ``{"source", "has_committed", "committed_at", "melody_notes",
        "rhythm_hits", "empty", "melody_usable", "rhythm_usable"}``。

        - ``source``: committed / live / none
        - ``empty``: 消费的素材里既没有旋律也没有鼓点（→ 引擎静默回退默认编曲）
        - ``melody_usable``: 旋律 ≥2 个音（``get_motif_theme`` 的最低要求）
        - ``rhythm_usable``: 律动 ≥1 个鼓点（``get_rhythm_pattern`` 的最低要求）
    """
    data = load_current(path)
    if not data:
        return dict(source=SOURCE_NONE, has_committed=False, committed_at="",
                    melody_notes=0, rhythm_hits=0, empty=True,
                    melody_usable=False, rhythm_usable=False)
    source, block = _block_of(data)
    melody = _melody_of(block)
    rhythm = _rhythm_of(block)
    notes = _melody_note_count(melody)
    hits = _rhythm_hit_count(rhythm)
    # 快照块的 committed_at 可能与顶层不同（顶层会被后续实时消息刷新），快照内优先
    committed_at = str(block.get("committed_at") or data.get("committed_at") or "")
    return dict(
        source=source,
        has_committed=(source == SOURCE_COMMITTED),
        committed_at=committed_at,
        melody_notes=int(notes),
        rhythm_hits=int(hits),
        empty=bool(notes <= 0 and hits <= 0),
        melody_usable=bool(notes >= 2),
        rhythm_usable=bool(hits >= 1),
    )


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------
def load_current(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """读取并校验 ``current.json``。

    Returns:
        合法 dict 或 None（文件缺失、JSON 损坏、schema 不兼容、已过期）。
    """
    target = _file_path(path)
    try:
        raw = target.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    schema = _safe_int(data.get("schema", 0), 0)
    if schema and schema > SCHEMA_VERSION:
        return None
    live_ok = isinstance(data.get("melody"), dict) or isinstance(data.get("rhythm"), dict)
    # 只有 committed 快照（顶层 live 字段缺失）也算合法文件
    block = data.get(COMMITTED_KEY)
    committed_ok = isinstance(block, dict) and bool(block)
    if not live_ok and not committed_ok:
        return None
    if _is_expired(data):
        return None
    return data


def motif_digest(path: Optional[Path] = None) -> str:
    """返回「已确认动机」的短摘要。

    只有用户在手机端按「确认」(commit) 写入 committed_at 时才变化；
    实时弹奏（note_on/note_off）不会改变它，避免每弹一个音就触发整曲重建。
    语义保持不变（只看 ``committed_at``）：它是「消费的内容变没变」的代理键，
    因为 committed 快照/回退素材都只在 commit 那一刻改变。
    """
    target = _file_path(path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        key = str(data.get("committed_at") or "none")
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
    except Exception:
        return ""


def is_active(path: Optional[Path] = None) -> bool:
    """当前是否存在可用动机。"""
    return load_current(path) is not None


def melody_snapshot(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """返回**将要被消费的**旋律动机摘要（已确认快照优先，否则 live）。

    供调试 / UI 使用；和 :func:`get_motif_theme` 共用同一套来源判定，
    避免「UI 看到 live、引擎吃快照」这种两套账。
    """
    data = load_current(path)
    if not data:
        return None
    _source, block = _block_of(data)
    melody = _melody_of(block)
    if not melody:
        return None
    pitches = melody.get("pitch_sequence") or [
        _safe_int(n.get("pitch"), 0) for n in (melody.get("notes") or []) if isinstance(n, dict)
    ]
    if len(pitches) < 1:
        return None
    return {
        "pitch_sequence": [int(p) for p in pitches],
        "intervals": list(melody.get("intervals") or []),
        "rhythm": list(melody.get("rhythm") or []),
        "contour": str(melody.get("contour") or _classify_contour(pitches)),
        "note_count": len(pitches),
        "bars": _safe_int(melody.get("bars"), 1),
        "range": list(melody.get("range") or [min(pitches), max(pitches)]),
        "velocity_mean": _safe_float(melody.get("velocity_mean"), 90.0),
        "source": _source,
    }


# ---------------------------------------------------------------------------
# 旋律动机 → lead.MotifTheme
# ---------------------------------------------------------------------------
def get_motif_theme(style: Optional[str] = None,
                    path: Optional[Path] = None):
    """把当前旋律动机转成 :class:`jazzamb.engine.lead.MotifTheme`。

    **按内容存在性消费**：只要旋律有 ≥2 个音就给主题，与 ``input_mode`` 无关，
    也不受律动素材影响（两者作用于不同声部）。

    Args:
        style: 预留（当前不按风格过滤；不同风格共用同一动机）。
        path: 可选的自定义 current.json 路径。

    Returns:
        ``MotifTheme``；不足 2 个音、快照为空或文件不可用时返回 None。
    """
    snapshot = melody_snapshot(path)
    if not snapshot or len(snapshot["pitch_sequence"]) < 2:
        return None

    pitches: List[int] = snapshot["pitch_sequence"]
    intervals = tuple(int(pitches[i + 1] - pitches[i]) for i in range(len(pitches) - 1))
    if not intervals:
        return None
    # 主题库的动机通常 4 个音程；用户弹得长时截取前 7 个，避免无限扩展。
    intervals = intervals[:7]
    # 去掉连续 0（同音反复对 _render_cell 没有轮廓意义）
    cleaned = tuple(iv for iv in intervals if iv != 0)
    intervals = cleaned if len(cleaned) >= 2 else intervals

    rhythm_src = snapshot.get("rhythm") or []
    if not isinstance(rhythm_src, (list, tuple)) or len(rhythm_src) < 2:
        rhythm_src = list(range(len(pitches)))
    try:
        rhythm = tuple(round(float(x), 4) for x in rhythm_src[:8])
    except (TypeError, ValueError):
        rhythm = tuple(float(i) for i in range(len(pitches)))
    # 保证首项为 0（相对第一个音的起点）
    if rhythm:
        base = rhythm[0]
        rhythm = tuple(round(x - base, 4) for x in rhythm)
        # 归一化到 1 小节（4 拍）内：用户按键的绝对时间间隔可能很大
        span = max(rhythm) if rhythm else 0.0
        if span > 4.0:
            rhythm = tuple(round(x * 4.0 / span, 4) for x in rhythm)
        # 量化到 16 分音符网格
        rhythm = tuple(round(round(x * 4.0) / 4.0, 4) for x in rhythm)
    # 至少 3 个起音才作为节奏 cell 使用
    if len(rhythm) < 3:
        rhythm = ()

    try:
        from jazzamb.engine.lead import MotifTheme  # 延迟导入，避免循环
    except Exception:
        return None

    name = f"用户动机·{len(pitches)}音"
    return MotifTheme(
        intervals=intervals,
        name=name,
        contour=snapshot.get("contour") or "arch",
        rhythm=rhythm,
    )


# ---------------------------------------------------------------------------
# 律动动机
# ---------------------------------------------------------------------------
def get_rhythm_pattern(path: Optional[Path] = None) -> Optional[RhythmPattern]:
    """读取当前律动动机；无鼓点或文件不可用时返回 None。

    **按内容存在性消费**：只要律动有鼓点就给 pattern，与 ``input_mode`` 无关，
    也不受旋律素材影响（drums/bass 用律动、lead 用旋律，两者可同时生效）。

    素材来源：已确认快照 ``committed`` 优先，没有则回退 live（旧文件兼容）。
    """
    data = load_current(path)
    if not data:
        return None
    _source, block = _block_of(data)
    rhythm = _rhythm_of(block)
    if not rhythm:
        return None

    events_raw = rhythm.get("events") or []
    hits: List[RhythmHit] = []
    if isinstance(events_raw, list):
        for item in events_raw:
            if not isinstance(item, dict):
                continue
            try:
                step = int(item.get("step"))
                note = int(item.get("note"))
            except (TypeError, ValueError):
                continue
            velocity = max(1, min(127, _safe_int(item.get("velocity"), 100)))
            track = str(item.get("track") or DRUM_TRACK_MAP.get(note, "perc"))
            if step < 0 or note < 0 or note > 127:
                continue
            hits.append(RhythmHit(step=step, note=note, velocity=velocity, track=track))

    tracks_raw = rhythm.get("tracks") or {}
    tracks: Dict[str, Tuple[int, ...]] = {}
    if isinstance(tracks_raw, dict):
        for name, steps in tracks_raw.items():
            if not isinstance(steps, (list, tuple)):
                continue
            clean: List[int] = []
            for s in steps:
                try:
                    v = int(s)
                except (TypeError, ValueError):
                    continue
                if v >= 0 and v not in clean:
                    clean.append(v)
            tracks[str(name)] = tuple(sorted(clean))

    # 若只有 tracks 没有 events，则从 tracks 反推 events（轨道名 → 默认 GM 音高）
    if not hits and tracks:
        note_for_track = {"kick": 36, "snare": 38, "hat": 42, "open_hat": 46,
                          "clap": 39, "rim": 37, "crash": 49, "ride": 51}
        for name, steps in tracks.items():
            note = note_for_track.get(name)
            if note is None:
                continue
            for step in steps:
                hits.append(RhythmHit(step=int(step), note=int(note), velocity=100, track=name))

    if not hits:
        return None

    bars = max(1, min(4, _safe_int(rhythm.get("bars"), 1)))
    steps_per_bar = max(4, _safe_int(rhythm.get("steps_per_bar"), 16))
    # BPM：律动块自带 → 快照块 → 文件顶层 → 默认 112
    bpm_src = rhythm.get("bpm")
    if bpm_src is None:
        bpm_src = block.get("bpm")
    if bpm_src is None:
        bpm_src = data.get("bpm")
    bpm = max(40, min(220, _safe_int(bpm_src, 112)))
    hits.sort(key=lambda h: (h.step, h.note))
    # updated_at：快照来源用快照自己的时间戳（用户按 ✓ 的时刻），live 沿用文件时间
    if _source == SOURCE_COMMITTED:
        updated_at = str(block.get("committed_at") or block.get("updated_at")
                         or data.get("updated_at") or "")
    else:
        updated_at = str(block.get("updated_at") or data.get("updated_at") or "")
    return RhythmPattern(bpm=bpm, bars=bars, steps_per_bar=steps_per_bar,
                         events=tuple(hits), tracks=tracks, updated_at=updated_at)


def _hit_beat(hit: RhythmHit, bar: int, pattern: RhythmPattern) -> Optional[float]:
    """把 pattern 中的 hit 映射到第 bar 小节的拍位置；不在本小节返回 None。"""
    spb = max(1, int(pattern.steps_per_bar))
    step = int(hit.step)
    if pattern.bars >= 2:
        hit_bar = step // spb
        if bar % pattern.bars != hit_bar:
            return None
        step = step % spb
    else:
        step = step % spb
    return bar * 4.0 + step * (4.0 / spb)


def render_drum_events(params: MusicalParams, bars: int,
                       pattern: Optional[RhythmPattern] = None) -> List[NoteEvent]:
    """把用户律动 pattern 渲染成 drums 事件。

    - 1 小节 pattern 每小节循环；2 小节 pattern 每 2 小节循环。
    - 力度按 params.density 做 ±15% 缩放，并叠加确定性的 ±2 微扰。
    - 时值：hat 0.12 拍，open hat 0.45 拍，其余 0.25 拍。
    """
    if bars <= 0:
        return []
    pattern = pattern or get_rhythm_pattern()
    if pattern is None:
        return []

    total_beats = bars * 4.0
    density = _clamp(_safe_float(getattr(params, "density", 0.5), 0.5), 0.0, 1.0)
    vel_scale = 0.85 + 0.30 * density
    jitter = (-2, 1, 0, 2, -1, 1, 0, -2, 2, 0, -1, 1, 0, 2, -1, -2)

    events: List[NoteEvent] = []
    for bar in range(bars):
        for idx, hit in enumerate(pattern.events):
            beat = _hit_beat(hit, bar, pattern)
            if beat is None or beat < 0 or beat >= total_beats:
                continue
            if hit.note == 46:
                dur = 0.45
            elif hit.note in (42, 44):
                dur = 0.12
            else:
                dur = 0.25
            vel = int(round(hit.velocity * vel_scale + jitter[(bar * 5 + idx) % len(jitter)]))
            events.append(NoteEvent(
                beat=round(beat, 4),
                pitch=int(hit.note),
                duration=round(dur, 4),
                velocity=max(1, min(127, vel)),
                bus="rhythm",
                voice="drums",
            ))

    # 同一拍同一音高只保留力度最大的一个，避免叠加爆音
    dedup: Dict[Tuple[float, int], NoteEvent] = {}
    for ev in events:
        key = (round(ev.beat, 4), int(ev.pitch))
        old = dedup.get(key)
        if old is None or ev.velocity > old.velocity:
            dedup[key] = ev
    return sorted(dedup.values(), key=lambda e: (e.beat, e.pitch))


def render_bass_events(params: MusicalParams, bars: int,
                       pattern: Optional[RhythmPattern] = None) -> List[NoteEvent]:
    """按用户 kick 步点 + 和弦根音生成贝斯线。

    规则：
    - 每个 kick 步点放一个根音（每小节最多取 4 个，避免过密）；
    - 若该小节 kick 少于 2 个，在 0 / 2.5 拍补根音与五度；
    - 每小节最后一拍（3.5）放一个到下一和弦根音的接近音。
    """
    if bars <= 0:
        return []
    pattern = pattern or get_rhythm_pattern()
    if pattern is None:
        return []

    from jazzamb.engine.harmony import bass_pitch, progression_for

    # 和声方向：按 params.progression_id 选池（缺省 core，旧行为不变）
    chords = progression_for(params.style, bars, getattr(params, "progression_id", "core") or "core")
    total_beats = bars * 4.0
    density = _clamp(_safe_float(getattr(params, "density", 0.5), 0.5), 0.0, 1.0)
    vel = int(76 + 18 * density)

    def nearest_pitch(pitch_class: int, center: int, low: int = 33, high: int = 55) -> int:
        candidates = [p for p in range(low, high + 1) if p % 12 == pitch_class % 12]
        return min(candidates, key=lambda p: (abs(p - center), p)) if candidates else center

    kicks_by_bar: Dict[int, List[float]] = {}
    for bar in range(bars):
        points: List[float] = []
        for hit in pattern.events:
            if hit.note not in (35, 36):
                continue
            beat = _hit_beat(hit, bar, pattern)
            if beat is not None and 0 <= beat - bar * 4.0 < 4.0:
                points.append(round(beat - bar * 4.0, 4))
        points = sorted(set(points))[:4]
        kicks_by_bar[bar] = points

    events: List[NoteEvent] = []
    for bar, chord in enumerate(chords):
        start = bar * 4.0
        root = bass_pitch(chord, 2)
        fifth = nearest_pitch((chord.root + 7) % 12, root + 7)
        points = kicks_by_bar.get(bar) or [0.0, 2.5]
        if len(points) == 1:
            points = [points[0], 2.5]
        line: List[Tuple[float, int, float, int]] = []
        for i, off in enumerate(points):
            pitch = root if i == 0 else (fifth if i == 1 else root)
            line.append((off, pitch, 0.6, vel))
        next_chord = chords[(bar + 1) % len(chords)]
        next_root = bass_pitch(next_chord, 2)
        approach = next_root + (1 if next_root >= root else -1)
        while approach < 33:
            approach += 12
        while approach > 55:
            approach -= 12
        if 3.5 not in [x[0] for x in line]:
            line.append((3.5, approach, 0.4, max(1, vel - 12)))
        for off, pitch, dur, velocity in line:
            beat = start + off
            if beat >= total_beats:
                continue
            events.append(NoteEvent(
                beat=round(beat, 4),
                pitch=int(pitch),
                duration=round(dur, 4),
                velocity=int(max(1, min(127, velocity))),
                bus="rhythm",
                voice="bass",
            ))
    return sorted(events, key=lambda e: (e.beat, e.pitch))


# ---------------------------------------------------------------------------
# Motion features
# ---------------------------------------------------------------------------
def active_input_mode(path: Optional[Path] = None) -> str:
    """手机端当前选中的输入模式：melody / rhythm / sensor（缺省 melody）。

    **仅 UI 状态**：给手机页面高亮、给 /api/motif/status 展示用。
    引擎消费素材**不再看它** —— 消费决策一律按内容存在性（见 :func:`mode_allows`）。
    """
    data = load_current(path)
    if not data:
        return "melody"
    mode = str(data.get("input_mode") or "melody").strip().lower()
    return mode if mode in ("melody", "rhythm", "sensor") else "melody"


def mode_allows(role: str, path: Optional[Path] = None) -> bool:
    """该角色能不能用上「用户素材」——**只按内容存在性判断，与 input_mode 无关**。

    旧语义（已删除）：melody 模式只放行 lead、rhythm 模式只放行 drums/bass、
    sensor 模式全挡。那会让「旋律录完 → 切律动加鼓 → 按 ✓」把旋律整段丢掉，
    与「动机和律动都要」冲突。

    新语义：
    - ``role="melody"`` → 旋律素材足够给 lead 用（≥2 个音）
    - ``role="rhythm"`` → 律动素材足够给 drums/bass 用（≥1 个鼓点）
    - 两者可以同时为 True（作用于不同声部，本就不冲突）
    - ``role="motion"`` → motion 是否实时（同一套 ``motion_is_live`` 判定）

    素材来源仍是「committed 快照优先，否则 live」。
    """
    role = str(role or "").strip().lower()
    if role == "motion":
        return motion_is_live(path=path)
    info = motif_consumption(path)
    if role == "melody":
        return bool(info["melody_usable"])
    if role == "rhythm":
        return bool(info["rhythm_usable"])
    return False


def motion_is_live(max_age_sec: float = 15.0,
                   path: Optional[Path] = None) -> bool:
    """motion 数据是否「正在使用中」：需要同时满足

    1. ``input_mode == "sensor"``（用户当前选的是姿态输入，不是旋律/律动）；
    2. ``motion.updated_at`` 在 ``max_age_sec`` 秒内（否则是离线残留值）。

    只有为真时才允许运动特征调制生成参数，避免旧数据污染。

    注意：**motion 不进已确认快照** —— 它本来就是实时素材，继续走这条 15s 新鲜度
    判定；`committed` 块只冻结 melody / rhythm。
    """
    data = load_current(path)
    if not data:
        return False
    if str(data.get("input_mode") or "").strip().lower() != "sensor":
        return False
    motion = data.get("motion")
    if not isinstance(motion, dict) or not motion:
        return False
    stamp = motion.get("updated_at") or data.get("updated_at")
    if not stamp:
        return False
    try:
        from datetime import datetime, timezone
        raw = str(stamp).replace("Z", "+00:00")
        ts = datetime.fromisoformat(raw)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds()
        return 0.0 <= age <= float(max_age_sec)
    except Exception:
        return False


def get_motion_features(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """读取手机运动轨迹分析出的 ``motion`` 字段。

    Returns:
        motion dict（含 vigor/frequency/regularity/jerk/coverage 与 params），
        没有运动数据时返回 ``None``。
    """
    data = load_current(path)
    if not data:
        return None
    motion = data.get("motion")
    if not isinstance(motion, dict) or not motion:
        return None
    out = dict(motion)
    params = motion.get("params")
    out["params"] = dict(params) if isinstance(params, dict) else {}
    return out


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------
def get_sensor_modulation(path: Optional[Path] = None) -> Dict[str, float]:
    """读取手机姿态映射出的连续表情（密度 / 张力）。

    Returns:
        ``{"density": 0..1, "tension": 0..1}``；无 sensor 数据时返回空 dict。
        调用方可把它叠加到 ``MusicalParams`` 的对应字段上（POC 中仅暴露给
        上层，不自动改写已有生成参数）。
    """
    data = load_current(path)
    if not data:
        return {}
    sensor = data.get("sensor") or {}
    if not isinstance(sensor, dict):
        return {}
    out: Dict[str, float] = {}
    for key in ("density", "tension"):
        if key in sensor:
            try:
                out[key] = round(_clamp(_safe_float(sensor[key], 0.5), 0.0, 1.0), 3)
            except (TypeError, ValueError):
                continue
    return out


def motif_prompt(style: Optional[str] = None,
                 path: Optional[Path] = None) -> str:
    """把当前动机转成可读 prompt 文本。无动机时返回空串。"""
    snapshot = melody_snapshot(path)
    if not snapshot:
        return ""
    pitches = snapshot["pitch_sequence"]
    intervals = snapshot["intervals"]
    rhythm = snapshot["rhythm"]
    contour = snapshot.get("contour", "arch")
    note_names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

    def name_of(p: int) -> str:
        return f"{note_names[int(p) % 12]}{int(p) // 12 - 1}"

    parts = [
        f"用户动机：从 {name_of(pitches[0])} 起，",
        f"音程 {' '.join(('+' if iv > 0 else '') + str(iv) for iv in intervals)}，",
        f"节奏 {'/'.join(_fmt_num(x) for x in rhythm)} 拍，",
        f"轮廓 {contour}，平均力度 {int(round(snapshot.get('velocity_mean', 90)))}。",
    ]
    pattern = get_rhythm_pattern(path)
    if pattern is not None:
        kicks = pattern.tracks.get("kick", ())
        snares = pattern.tracks.get("snare", ())
        parts.append(
            f"律动：{pattern.bars} 小节，BPM {pattern.bpm}，"
            f"Kick 步点 {list(kicks)}，Snare 步点 {list(snares)}，共 {pattern.hit_count} 个鼓点。"
        )
    return " ".join(parts)


__all__ = [
    "DEFAULT_PATH",
    "COMMITTED_KEY",
    "SOURCE_COMMITTED",
    "SOURCE_LIVE",
    "SOURCE_NONE",
    "RhythmHit",
    "RhythmPattern",
    "load_current",
    "melody_snapshot",
    "get_motif_theme",
    "get_rhythm_pattern",
    "render_drum_events",
    "render_bass_events",
    "get_motion_features",
    "get_sensor_modulation",
    "motion_is_live",
    "active_input_mode",
    "mode_allows",
    "motif_source",
    "motif_consumption",
    "motif_prompt",
    "motif_digest",
    "is_active",
]
