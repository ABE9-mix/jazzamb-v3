# -*- coding: utf-8 -*-
"""小节级样本索引（P4 · 真 RAG 检索）。

把 ``data/midi_library/raw/*.mid`` 按小节切开、抽 44 维特征向量，
存 ``data/midi_library/bar_index.npz``（向量矩阵）+ 同名 ``.json``（元数据），
供 ``lead.generate_lead`` 检索真实乐句当作动机种子。

设计要点（对应 OPTIMIZATION_BACKLOG.md 的 P4 小节）
-------------------------------------------------
1. **检索结果必须移调**：``transpose_sample()`` 把样本整体平移到目标根音
   （最小位移，落在 [-6, +5]），音程序列不变、音高集合整体平移；禁止原样照搬。
2. **和弦过滤**：``nearest(..., key_pcs=当前小节和弦的 pitch classes)`` 只返回
   与和弦音重叠度达标的样本（默认 0.34），避免风格/和声错配；重叠度同时作为
   轻量加权（0.15）参与排序。
3. **纯 numpy 检索**：44 维矩阵一次点积 + argpartition，实测 < 5 ms。
4. **可降级**：索引缺失 / 语料目录不存在时 ``load`` 不抛异常，``nearest`` 返回 []，
   lead 侧因此能完全退回原有模板库行为。

特征向量（44 维，L2 归一化）
---------------------------
====  =====  ==========================================================
区间    维度    含义
0-24   25     音程直方图 −12..12（相邻音程，截断到 ±12），按音符数归一化
25-40  16     节奏 occupancy：起音所在 16 分格（0..15，最近的格子）置 1
41      1     密度 = 本小节音符数 / 4，映射到 [0, 1]
42      1     音域中心 = 中位音高，映射 (center − 60) / 24 → [−1, 1]
43      1     声部数 = 本小节最大同时发声数，映射 (voices − 1) / 2
====  =====  ==========================================================

**块权重**（乘在各自块上，最后整体 L2 归一化；余弦相似度只受块间相对权重影响）:
音程 1.00 / 节奏 0.75 / 密度 0.60 / 音域 0.60 / 声部 0.40。
音程块占相似度约 0.73、节奏块约 0.15，与「民歌式轮廓优先」的直觉一致。

命令行入口见 ``scripts/build_bar_index.py``；验收见 ``scripts/verify_bar_index.py``。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #
STYLE_JP = "jp_club_jazz"
STYLE_US = "us_swing"
STYLE_BOSSA = "bossa"
STYLE_BLUES = "blues"
STYLE_UNKNOWN = "unknown"
KNOWN_STYLES: Tuple[str, ...] = (STYLE_JP, STYLE_US, STYLE_BOSSA, STYLE_BLUES, STYLE_UNKNOWN)

INTERVAL_LOW = -12
INTERVAL_HIGH = 12
N_INTERVAL = INTERVAL_HIGH - INTERVAL_LOW + 1          # 25
N_GRID = 16                                            # 16 分格 occupancy
VECTOR_DIM = N_INTERVAL + N_GRID + 3                   # 44

GRID_STEP = 4.0 / N_GRID                               # 0.25 拍
# 块权重：决定各特征块在全局余弦里的分量占比
W_INTERVAL = 1.00
W_RHYTHM = 0.75
W_DENSITY = 0.60
W_REGISTER = 0.60
W_VOICES = 0.40

# 小节切分 / 声部挑选参数
MIN_BAR_NOTES = 2            # 少于此数的小节不成样本（抽不出音程）
MIN_SOURCE_NOTES = 8         # 太少音符的轨道不做候选
ONSET_MERGE_BEATS = 0.15     # 同一 chord 起音合并窗口（拍）；16 分 = 0.25 拍，安全
MELODY_NAME_HINTS = (
    "melody", "lead", "solo", "theme", "voice", "sax", "tromp", "trump", "guit",
    "flute", "horn", "vocal",
)

DEFAULT_MIN_PC_OVERLAP = 0.34    # key_pcs 过滤：|样本 pc ∩ 和弦 pc| / |样本 pc|
PC_BONUS = 0.15                  # 和弦重叠度对排序的加权
INDEX_VERSION = 1
META_SUFFIX = ".json"
DEFAULT_INDEX_PATH = "data/midi_library/bar_index.npz"


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else (high if value > high else value)


def _fold_shift(shift: int) -> int:
    """把任意位移折到最小绝对值等价位（[-6, +5]），避免旋律冲进极端音区。"""
    s = int(shift) % 12
    return s - 12 if s > 6 else s


def _l2(vec: np.ndarray) -> Optional[np.ndarray]:
    norm = float(np.linalg.norm(vec))
    if norm < 1e-9:
        return None
    return (vec / norm).astype(np.float32)


def _median(values: Sequence[float]) -> float:
    seq = sorted(float(v) for v in values)
    n = len(seq)
    if n == 0:
        return 0.0
    mid = n // 2
    return seq[mid] if n % 2 else 0.5 * (seq[mid - 1] + seq[mid])


def style_from_name(filename: str) -> str:
    """从文件名前缀推断风格标签（语料命名约定：jp_* / us_* / bossa_* / blues_*）。"""
    low = Path(str(filename)).name.lower()
    if low.startswith("jp") or "jp_modal" in low:
        return STYLE_JP
    if low.startswith("bossa") or "bossa" in low:
        return STYLE_BOSSA
    if low.startswith("blues"):
        return STYLE_BLUES
    if low.startswith("us") or "swing" in low:
        return STYLE_US
    return STYLE_UNKNOWN


# --------------------------------------------------------------------------- #
# 特征
# --------------------------------------------------------------------------- #
def intervals_from_pitches(pitches: Sequence[int]) -> Tuple[int, ...]:
    """相邻音程，截断到 ±12（保证移调后重算仍完全一致）。"""
    ps = [int(p) for p in pitches]
    return tuple(
        max(INTERVAL_LOW, min(INTERVAL_HIGH, ps[i + 1] - ps[i]))
        for i in range(len(ps) - 1)
    )


def _histogram(intervals: Sequence[int]) -> np.ndarray:
    hist = np.zeros(N_INTERVAL, dtype=np.float32)
    for iv in intervals:
        iv = max(INTERVAL_LOW, min(INTERVAL_HIGH, int(iv)))
        hist[iv - INTERVAL_LOW] += 1.0
    total = float(hist.sum())
    if total > 0:
        hist /= total
    return hist


def _occupancy(rhythm: Sequence[float]) -> np.ndarray:
    occ = np.zeros(N_GRID, dtype=np.float32)
    for pos in rhythm:
        cell = int(round(float(pos) / GRID_STEP))
        if cell < 0:
            cell = 0
        elif cell > N_GRID - 1:
            cell = N_GRID - 1
        occ[cell] = 1.0
    return occ


def build_vector(
    intervals: Sequence[int] = (),
    rhythm: Sequence[float] = (),
    density: float = 0.0,
    register_center: float = 60.0,
    voices: int = 1,
) -> np.ndarray:
    """把原始特征拼成 44 维 L2 样本向量（建库与查询共用同一套变换）。"""
    vec = np.zeros(VECTOR_DIM, dtype=np.float32)
    vec[0:N_INTERVAL] = _histogram(intervals) * W_INTERVAL
    vec[N_INTERVAL:N_INTERVAL + N_GRID] = _occupancy(rhythm) * GRID_STEP * W_RHYTHM
    vec[41] = _clamp(float(density) / 2.0, 0.0, 1.0) * W_DENSITY
    vec[42] = _clamp((float(register_center) - 60.0) / 24.0, -1.0, 1.0) * W_REGISTER
    vec[43] = _clamp((float(voices) - 1.0) / 2.0, 0.0, 1.0) * W_VOICES
    normed = _l2(vec)
    return normed if normed is not None else vec


def estimate_root_pc(pitches: Sequence[int], rhythm: Sequence[float] = (),
                     durations: Sequence[float] = ()) -> int:
    """估计小节的「调中心」pitch class：时长 × 节拍重音加权投票。

    仅在 ``transpose_sample`` 里用来算最小位移；语料没有和声标注，
    所以这是启发式（长音 + 正拍更可能落在主音/属音上）。
    """
    weights = np.zeros(12, dtype=np.float64)
    ps = [int(p) for p in pitches]
    for i, pitch in enumerate(ps):
        pos = float(rhythm[i]) if i < len(rhythm) else 0.0
        dur = float(durations[i]) if i < len(durations) else 1.0
        if abs(pos - round(pos)) < 1e-6:
            metric = 1.0
        elif abs(pos * 2.0 - round(pos * 2.0)) < 1e-6:
            metric = 0.85
        else:
            metric = 0.70
        weights[pitch % 12] += max(dur, 0.25) * metric
    if weights.sum() <= 1e-9:
        return ps[0] % 12 if ps else 0
    best = int(np.argmax(weights))
    # 平票时偏向低音（旋律重心低的那一支），保证可复现
    tied = [pc for pc in range(12) if abs(weights[pc] - weights[best]) < 1e-9]
    if len(tied) > 1:
        low_pc = min(ps, key=lambda p: (p, p % 12)) % 12 if ps else best
        for pc in tied:
            if pc == low_pc:
                return pc
        return min(tied)
    return best


# --------------------------------------------------------------------------- #
# 样本
# --------------------------------------------------------------------------- #
@dataclass
class BarSample:
    """一个小节的真实乐句样本。"""

    source: str                       # 文件名
    bar_index: int                    # 在该文件中的小节号（0 起）
    style: str                        # jp_club_jazz | us_swing | bossa | blues | unknown
    intervals: Tuple[int, ...]        # 旋律相邻音程（−12..12 截断）
    rhythm: Tuple[float, ...]         # 起音相对小节的拍位置（0..4，已归一到 4 拍小节）
    density: float                    # 音符数 / 4
    register_center: float            # 中位音高
    pitch_classes: Tuple[int, ...]
    vector: np.ndarray                # 归一化特征向量（44 维）
    # ---- 扩展字段（带默认值，不影响按原签名构造） ----
    pitches: Tuple[int, ...] = ()      # 绝对音高序列（移调用）
    voices: int = 1                   # 本小节最大同时发声数
    root_pc: int = 0                  # 估计的调中心 pitch class
    duration: float = 0.0             # 小节实际拍长（3/4、12/8 等非 4 拍小节 ≠ 4）

    # -- 序列化 --
    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "bar_index": int(self.bar_index),
            "style": self.style,
            "intervals": [int(i) for i in self.intervals],
            "rhythm": [round(float(r), 4) for r in self.rhythm],
            "density": round(float(self.density), 4),
            "register_center": round(float(self.register_center), 3),
            "pitch_classes": [int(p) for p in self.pitch_classes],
            "pitches": [int(p) for p in self.pitches],
            "voices": int(self.voices),
            "root_pc": int(self.root_pc),
            "duration": round(float(self.duration), 4),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], vector: Optional[np.ndarray] = None) -> "BarSample":
        vec = vector
        if vec is None:
            vec = build_vector(
                data.get("intervals", ()), data.get("rhythm", ()),
                data.get("density", 0.0), data.get("register_center", 60.0),
                data.get("voices", 1),
            )
        return cls(
            source=str(data.get("source", "")),
            bar_index=int(data.get("bar_index", 0)),
            style=str(data.get("style", STYLE_UNKNOWN)),
            intervals=tuple(int(i) for i in data.get("intervals", ())),
            rhythm=tuple(float(r) for r in data.get("rhythm", ())),
            density=float(data.get("density", 0.0)),
            register_center=float(data.get("register_center", 60.0)),
            pitch_classes=tuple(int(p) for p in data.get("pitch_classes", ())),
            vector=np.asarray(vec, dtype=np.float32),
            pitches=tuple(int(p) for p in data.get("pitches", ())),
            voices=int(data.get("voices", 1)),
            root_pc=int(data.get("root_pc", 0)),
            duration=float(data.get("duration", 4.0)),
        )

    def __repr__(self) -> str:  # pragma: no cover - 仅调试用
        return (f"BarSample({self.source}#{self.bar_index}, {self.style}, "
                f"n={len(self.pitches)}, iv={self.intervals[:6]}...)")


# --------------------------------------------------------------------------- #
# MIDI 解析（懒加载依赖：只有 build 需要 pretty_midi / mido）
# --------------------------------------------------------------------------- #
def _read_bar_beats(path: Path) -> float:
    """读 MIDI 的拍号（取出现次数最多的那个），返回每小节拍数（四分音符计）。

    3/4 → 3.0；6/8 或 12/8 → 3.0 / 6.0；读不到时按 4/4。
    """
    try:
        import mido  # 懒加载：检索路径不需要这个依赖
    except Exception:
        return 4.0
    try:
        midi = mido.MidiFile(str(path))
    except Exception:
        return 4.0
    counter: Dict[Tuple[int, int], int] = {}
    for track in midi.tracks:
        for msg in track:
            if getattr(msg, "type", "") == "time_signature":
                key = (int(msg.numerator), int(msg.denominator))
                counter[key] = counter.get(key, 0) + 1
    if not counter:
        return 4.0
    (num, den), _ = max(counter.items(), key=lambda kv: kv[1])
    if num <= 0 or den <= 0:
        return 4.0
    beats = 4.0 * num / den
    return beats if 1.0 <= beats <= 12.0 else 4.0


def _skyline(notes: Sequence[Any]) -> List[Tuple[float, int, float]]:
    """单声部化：同一时刻只留最高音（旋律线抽取），返回 (start, pitch, dur)。

    ``notes`` 为 pretty_midi.Note 序列；时间单位是秒，这里只做去重，
    时间到拍数的换算交给调用方（它掌握 tempo map）。
    """
    rows = sorted(notes, key=lambda n: (n.start, -n.pitch))
    kept: List[Tuple[float, int, float]] = []
    last_start = -1e9
    for note in rows:
        if note.duration <= 0:
            continue
        if note.start >= last_start + 1e-3:      # 同一 onset 的其余音（和弦）被丢弃
            kept.append((float(note.start), int(note.pitch), float(note.end - note.start)))
            last_start = float(note.start)
    return kept


def _pick_melody_track(instruments: Sequence[Any]) -> Optional[Any]:
    """挑一条最像「旋律」的轨道：单声部化后音符数 × 名字权重 × 音区权重。"""
    best = None
    best_score = 0.0
    for ins in instruments:
        if getattr(ins, "is_drum", False):
            continue
        notes = list(getattr(ins, "notes", ()) or ())
        if len(notes) < MIN_SOURCE_NOTES:
            continue
        mono = _skyline(notes)
        if len(mono) < MIN_SOURCE_NOTES:
            continue
        center = _median([p for _, p, _ in mono])
        if not (36.0 <= center <= 100.0):
            continue
        name = str(getattr(ins, "name", "") or "").lower()
        name_f = 2.0 if any(h in name for h in MELODY_NAME_HINTS) else 1.0
        reg_f = 1.0 if 50.0 <= center <= 88.0 else 0.45
        score = (len(mono) ** 0.5) * name_f * reg_f
        if score > best_score:
            best_score = score
            best = ins
    return best


def _bar_polyphony(instruments_notes: Sequence[Tuple[float, float]], bar_beats: float) -> Dict[int, int]:
    """每个小节的「最大同时发声数」（用原始轨道，不是单声部化后的线）。"""
    by_bar: Dict[int, List[Tuple[float, float]]] = {}
    for start, end in instruments_notes:
        if end <= start:
            continue
        bar = int(math.floor(start / bar_beats))
        rel0 = start - bar * bar_beats
        rel1 = min(max(end - bar * bar_beats, rel0), bar_beats)
        by_bar.setdefault(bar, []).append((rel0, rel1))
    out: Dict[int, int] = {}
    for bar, spans in by_bar.items():
        events: List[Tuple[float, int]] = []
        for a, b in spans:
            events.append((a, 1))
            events.append((b, -1))
        events.sort(key=lambda e: (e[0], -e[1]))
        cur = peak = 0
        for _, delta in events:
            cur += delta
            if cur > peak:
                peak = cur
        out[bar] = peak
    return out


def extract_source(path: Path, style: Optional[str] = None,
                   verbose: bool = False) -> Tuple[List[BarSample], Optional[str]]:
    """解析一个 MIDI 文件 → 小节样本列表。

    返回 ``(samples, error)``；解析失败时 samples 为空、error 为原因文本。
    """
    try:
        import pretty_midi
    except Exception as exc:  # pragma: no cover - 依赖缺失
        return [], f"pretty_midi 不可用: {exc!r}"
    path = Path(path)
    try:
        pm = pretty_midi.PrettyMIDI(str(path))
    except Exception as exc:
        return [], f"解析失败: {exc!r}"

    style = style or style_from_name(path.name)
    bar_beats = _read_bar_beats(path)
    ins = _pick_melody_track(pm.instruments)
    if ins is None:
        return [], "没有可用的旋律轨道"

    mono_sec = _skyline(ins.notes)
    if len(mono_sec) < MIN_SOURCE_NOTES:
        return [], "单声部化后音符过少"

    # 秒 → 拍：一次性向量化换算（tempo map 由 pretty_midi 处理），失败则按 120 BPM 兜底
    resolution = float(getattr(pm, "resolution", 220) or 220)

    def _to_beats(times: np.ndarray) -> np.ndarray:
        times = np.asarray(times, dtype=np.float64)
        if times.size == 0:
            return times
        try:
            return np.asarray(pm.time_to_tick(times), dtype=np.float64) / resolution
        except Exception:
            return times * 2.0

    mono_start_sec = np.array([s for s, _, _ in mono_sec], dtype=np.float64)
    mono_dur_sec = np.array([d for _, _, d in mono_sec], dtype=np.float64)
    beats = _to_beats(mono_start_sec)
    end_beats = _to_beats(mono_start_sec + mono_dur_sec)
    mono_dur_beats = np.maximum(end_beats - beats, 0.05)

    # 轨道原始音符 → 每小节最大同时发声数
    raw_spans: List[Tuple[float, float]] = []
    try:
        raw_notes = list(ins.notes)
        raw_start = np.array([n.start for n in raw_notes], dtype=np.float64)
        raw_end = np.array([n.end for n in raw_notes], dtype=np.float64)
        sb = _to_beats(raw_start)
        eb = _to_beats(raw_end)
        raw_spans = [(float(a), float(max(b, a + 0.05))) for a, b in zip(sb, eb)]
    except Exception:
        raw_spans = [(float(b), float(b) + 0.5) for b in beats]
    polyphony = _bar_polyphony(raw_spans, bar_beats)

    buckets: Dict[int, List[Tuple[float, int, float]]] = {}
    for (start_sec, pitch, _dur), beat, dur_beats in zip(mono_sec, beats, mono_dur_beats):
        bar = int(math.floor(float(beat) / bar_beats))
        rel = float(beat) - bar * bar_beats
        rel4 = rel * (4.0 / bar_beats)
        if rel4 >= 4.0:                     # 数值边界（小节最后一拍）
            rel4 = 4.0 - 1e-4
        buckets.setdefault(bar, []).append(
            (max(rel4, 0.0), int(pitch), max(0.05, float(dur_beats)))
        )

    samples: List[BarSample] = []
    for bar in sorted(buckets):
        rows = buckets[bar]
        if len(rows) < MIN_BAR_NOTES:
            continue
        rows.sort(key=lambda r: (r[0], r[1]))
        pitches = tuple(int(p) for _, p, _ in rows)
        rhythm = tuple(float(round(r, 4)) for r, _, _ in rows)
        durs = tuple(float(d) for _, _, d in rows)
        intervals = intervals_from_pitches(pitches)
        pcs = tuple(sorted({p % 12 for p in pitches}))
        density = len(pitches) / 4.0
        center = float(_median(pitches))
        voices = max(1, min(4, int(polyphony.get(bar, 1))))
        root_pc = estimate_root_pc(pitches, rhythm, durs)
        vec = build_vector(intervals, rhythm, density, center, voices)
        samples.append(BarSample(
            source=path.name,
            bar_index=int(bar),
            style=style,
            intervals=intervals,
            rhythm=rhythm,
            density=density,
            register_center=center,
            pitch_classes=pcs,
            vector=vec,
            pitches=pitches,
            voices=voices,
            root_pc=int(root_pc),
            duration=float(bar_beats),
        ))
    if verbose:
        print(f"  {path.name:42s} style={style:12s} bar={bar_beats:.1f}拍 "
              f"轨={str(getattr(ins, 'name', '') or '?')[:18]:18s} 音符={len(mono_sec):5d} "
              f"小节样本={len(samples):4d}")
    return samples, None


# --------------------------------------------------------------------------- #
# 索引
# --------------------------------------------------------------------------- #
class BarIndex:
    """小节样本索引：建库 / 加载 / 余弦检索 / 移调。

    典型用法::

        idx = BarIndex()
        idx.load("data/midi_library/bar_index.npz")
        hits = idx.nearest({"density": 1.2, "register_center": 68.0},
                           k=8, style="jp_club_jazz", key_pcs=chord.pitch_classes())
        if hits:
            seed = idx.seed_intervals(hits[0], target_root_pc=chord.root)
    """

    def __init__(self, path: Optional[str] = None) -> None:
        self.path: Optional[Path] = None
        self.dim: int = VECTOR_DIM
        self.last_error: str = ""
        self._vectors = np.zeros((0, VECTOR_DIM), dtype=np.float32)
        self._pc_matrix = np.zeros((0, 12), dtype=np.float32)
        self._pc_overlap = np.zeros((0, 12), dtype=np.float32)
        self._pc_counts = np.zeros((0,), dtype=np.float32)
        self._style_ids = np.zeros((0,), dtype=np.int16)
        self._bar_ids = np.zeros((0,), dtype=np.int32)
        self._source_ids = np.zeros((0,), dtype=np.int16)
        self._density = np.zeros((0,), dtype=np.float32)
        self._register = np.zeros((0,), dtype=np.float32)
        self._max_leap = np.zeros((0,), dtype=np.float32)
        self._styles: List[str] = []
        self._sources: List[str] = []
        self._meta: List[Dict[str, Any]] = []
        self._style_id_map: Dict[str, int] = {}
        self._style_masks: Dict[str, np.ndarray] = {}
        self._generated_at: str = ""
        if path:
            self.load(path)

    # -- 基本属性 --
    @property
    def n_bars(self) -> int:
        return int(self._vectors.shape[0])

    def __len__(self) -> int:
        return self.n_bars

    def __repr__(self) -> str:  # pragma: no cover - 仅调试用
        return f"BarIndex(bars={self.n_bars}, dim={self.dim}, path={self.path})"

    # ------------------------------------------------------------------ #
    # 建库
    # ------------------------------------------------------------------ #
    def build(
        self,
        midi_dir: Any,
        out_path: Any,
        extra_dirs: Optional[Sequence[Any]] = None,
        max_files: Optional[int] = None,
        verbose: bool = False,
    ) -> Dict[str, Any]:
        """扫目录里的 ``*.mid`` / ``*.midi`` 建索引并落盘。

        ``midi_dir`` 可以是路径，也可以是路径列表；``extra_dirs`` 用于追加
        GiantMIDI / Lakh 之类的补充语料。返回统计字典（``bars``=0 表示没建出东西）。
        """
        dirs: List[Path] = []
        for item in ([midi_dir] if not isinstance(midi_dir, (list, tuple)) else list(midi_dir)):
            if item:
                dirs.append(Path(item))
        for item in (extra_dirs or []):
            if item:
                dirs.append(Path(item))

        files: List[Path] = []
        seen = set()
        for folder in dirs:
            if not folder.exists():
                if verbose:
                    print(f"  [跳过] 目录不存在: {folder}")
                continue
            for pattern in ("*.mid", "*.midi", "*.MID", "*.MIDI"):
                for path in sorted(folder.glob(pattern)):
                    key = str(path.resolve()).lower()
                    if key in seen or not path.is_file():
                        continue
                    seen.add(key)
                    files.append(path)
        if max_files is not None and max_files > 0:
            files = files[:int(max_files)]

        samples: List[BarSample] = []
        failed: List[str] = []
        used_files = 0
        for path in files:
            try:
                bars, err = extract_source(path, verbose=verbose)
            except Exception as exc:                        # 单个文件坏掉不影响整库
                bars, err = [], f"异常: {exc!r}"
            if err:
                failed.append(f"{path.name}: {err}")
                continue
            if bars:
                samples.extend(bars)
                used_files += 1

        if not samples:
            self._reset()
            self.last_error = f"没有可用样本（扫描 {len(files)} 个文件）"
            return {
                "bars": 0, "dim": VECTOR_DIM, "files_scanned": len(files),
                "files_used": 0, "sources": {}, "styles": {}, "failed": failed,
                "out": str(out_path), "error": self.last_error,
            }

        styles = sorted({s.style for s in samples}, key=lambda s: KNOWN_STYLES.index(s) if s in KNOWN_STYLES else 99)
        sources = sorted({s.source for s in samples})
        style_id = {name: i for i, name in enumerate(styles)}
        source_id = {name: i for i, name in enumerate(sources)}

        vectors = np.vstack([s.vector for s in samples]).astype(np.float32)
        pc_matrix = np.zeros((len(samples), 12), dtype=np.float32)
        for row, sample in enumerate(samples):
            for pc in sample.pitch_classes:
                pc_matrix[row, int(pc) % 12] = 1.0
        style_ids = np.array([style_id[s.style] for s in samples], dtype=np.int16)
        bar_ids = np.array([s.bar_index for s in samples], dtype=np.int32)
        source_ids = np.array([source_id[s.source] for s in samples], dtype=np.int16)
        density = np.array([s.density for s in samples], dtype=np.float32)
        register = np.array([s.register_center for s in samples], dtype=np.float32)
        # 每个小节的最大音程（±）：供 nearest(max_leap=...) 过滤「跳进过于夸张」的乐句
        max_leap = np.array(
            [max((abs(int(iv)) for iv in s.intervals), default=0) for s in samples],
            dtype=np.float32,
        )

        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            str(out_path),
            vectors=vectors, pc_matrix=pc_matrix, style_ids=style_ids,
            bar_ids=bar_ids, source_ids=source_ids, density=density,
            register=register, max_leap=max_leap,
            styles=np.array(styles), sources=np.array(sources),
            dim=np.array([VECTOR_DIM]), version=np.array([INDEX_VERSION]),
        )
        meta = {
            "version": INDEX_VERSION,
            "dim": VECTOR_DIM,
            "bars": len(samples),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "styles": styles,
            "sources": sources,
            "files_scanned": len(files),
            "files_used": used_files,
            "failed": failed,
            "meta_path": str(out_path.with_suffix(META_SUFFIX)),
            "bars_data": [s.to_dict() for s in samples],
        }
        meta_path = out_path.with_suffix(META_SUFFIX)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump(meta, handle, ensure_ascii=False)

        self.load(out_path)
        style_counts: Dict[str, int] = {}
        source_counts: Dict[str, int] = {}
        for sample in samples:
            style_counts[sample.style] = style_counts.get(sample.style, 0) + 1
            source_counts[sample.source] = source_counts.get(sample.source, 0) + 1
        return {
            "bars": len(samples),
            "dim": VECTOR_DIM,
            "files_scanned": len(files),
            "files_used": used_files,
            "sources": source_counts,
            "styles": style_counts,
            "failed": failed,
            "out": str(out_path),
            "meta_out": str(meta_path),
            "index_bytes": out_path.stat().st_size,
            "meta_bytes": meta_path.stat().st_size,
        }

    # ------------------------------------------------------------------ #
    # 加载
    # ------------------------------------------------------------------ #
    def _reset(self) -> None:
        self.path = None
        self._vectors = np.zeros((0, VECTOR_DIM), dtype=np.float32)
        self._pc_matrix = np.zeros((0, 12), dtype=np.float32)
        self._pc_overlap = np.zeros((0, 12), dtype=np.float32)
        self._pc_counts = np.zeros((0,), dtype=np.float32)
        self._style_ids = np.zeros((0,), dtype=np.int16)
        self._bar_ids = np.zeros((0,), dtype=np.int32)
        self._source_ids = np.zeros((0,), dtype=np.int16)
        self._density = np.zeros((0,), dtype=np.float32)
        self._register = np.zeros((0,), dtype=np.float32)
        self._max_leap = np.zeros((0,), dtype=np.float32)
        self._styles = []
        self._sources = []
        self._meta = []
        self._style_id_map = {}
        self._style_masks = {}
        self._generated_at = ""

    def load(self, path: Any) -> None:
        """加载 ``.npz``（同名 ``.json`` 提供元数据）。文件不存在时降级为空索引。"""
        self._reset()
        path = Path(path)
        self.path = path
        if not path.exists():
            self.last_error = f"索引不存在: {path}"
            return
        try:
            with np.load(str(path), allow_pickle=False) as data:
                vectors = np.asarray(data["vectors"], dtype=np.float32)
                pc_matrix = np.asarray(data["pc_matrix"], dtype=np.float32)
                style_ids = np.asarray(data["style_ids"], dtype=np.int16)
                bar_ids = np.asarray(data["bar_ids"], dtype=np.int32)
                source_ids = np.asarray(data["source_ids"], dtype=np.int16)
                density = np.asarray(data["density"], dtype=np.float32)
                register = np.asarray(data["register"], dtype=np.float32)
                max_leap = (np.asarray(data["max_leap"], dtype=np.float32)
                            if "max_leap" in data.files
                            else np.zeros((vectors.shape[0],), dtype=np.float32))
                styles = [str(s) for s in data["styles"].tolist()]
                sources = [str(s) for s in data["sources"].tolist()]
                dim = int(data["dim"][0]) if "dim" in data.files else VECTOR_DIM
        except Exception as exc:
            self._reset()
            self.last_error = f"索引损坏: {exc!r}"
            return

        if vectors.ndim != 2 or vectors.shape[0] != pc_matrix.shape[0]:
            self._reset()
            self.last_error = f"索引形状异常: vectors={vectors.shape} pc={pc_matrix.shape}"
            return

        self._vectors = vectors
        self.dim = int(vectors.shape[1])
        self._pc_matrix = pc_matrix
        self._pc_counts = np.maximum(pc_matrix.sum(axis=1), 1.0).astype(np.float32)
        self._pc_overlap = (pc_matrix / self._pc_counts[:, None]).astype(np.float32)
        self._style_ids = style_ids
        self._bar_ids = bar_ids
        self._source_ids = source_ids
        self._density = density
        self._register = register
        self._max_leap = max_leap
        self._styles = styles
        self._sources = sources
        self._style_id_map = {name: i for i, name in enumerate(styles)}
        self._style_masks = {
            name: (style_ids == sid) for name, sid in self._style_id_map.items()
        }

        meta_path = path.with_suffix(META_SUFFIX)
        if meta_path.exists():
            try:
                with open(meta_path, "r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                bars = payload.get("bars_data") or []
                if len(bars) == self.n_bars:
                    self._meta = bars
                    # 旧索引没有 max_leap 数组时，从元数据补出来
                    if not bool(self._max_leap.any()):
                        self._max_leap = np.array(
                            [max((abs(int(iv)) for iv in b.get("intervals", ())), default=0)
                             for b in bars], dtype=np.float32,
                        )
                self._generated_at = str(payload.get("generated_at", ""))
            except Exception as exc:
                self.last_error = f"元数据不可用（仅向量可用）: {exc!r}"
        else:
            self.last_error = f"缺少元数据: {meta_path}"

    # ------------------------------------------------------------------ #
    # 查询向量
    # ------------------------------------------------------------------ #
    def query_vector(self, query: Any) -> Optional[np.ndarray]:
        """把 query（dict / BarSample / 44 维 ndarray）变成 L2 归一化向量。"""
        if isinstance(query, np.ndarray):
            flat = np.asarray(query, dtype=np.float32).reshape(-1)
            if flat.size != VECTOR_DIM:
                return None
            return _l2(flat)
        if isinstance(query, BarSample):
            return _l2(np.asarray(query.vector, dtype=np.float32))
        if not isinstance(query, dict):
            return None
        if query.get("vector") is not None:
            return self.query_vector(np.asarray(query["vector"], dtype=np.float32))
        intervals = query.get("intervals")
        rhythm = query.get("rhythm")
        durations = query.get("durations")
        pitches = query.get("pitches")
        if pitches is not None:
            plist = [int(p) for p in pitches]
            if intervals is None:
                intervals = intervals_from_pitches(plist)
            if rhythm is None:
                rhythm = [float(i) * (4.0 / max(len(plist), 1)) for i in range(len(plist))]
            density = query.get("density", len(plist) / 4.0)
            center = query.get("register_center", _median(plist) if plist else 60.0)
        else:
            density = query.get("density", 0.0)
            center = query.get("register_center", 60.0)
        voices = int(query.get("voices", 1) or 1)
        vec = build_vector(
            intervals or (), rhythm or (),
            float(density), float(center), voices,
        )
        return _l2(vec) if np.linalg.norm(vec) > 1e-9 else None

    # ------------------------------------------------------------------ #
    # 检索
    # ------------------------------------------------------------------ #
    def nearest(
        self,
        query: Any,
        k: int = 8,
        style: Optional[str] = None,
        key_pcs: Optional[Sequence[int]] = None,
        min_pc_overlap: Optional[float] = None,
        max_leap: Optional[int] = None,
    ) -> List[BarSample]:
        """余弦检索 k 个小节样本。

        参数
        ----
        query : dict / BarSample / ndarray
            支持 ``intervals`` / ``rhythm`` / ``pitches`` / ``density`` /
            ``register_center`` / ``voices`` / ``vector``；缺失的块按 0 处理。
        style : str, optional
            风格硬过滤（未知风格 → 返回 []）。
        key_pcs : sequence of int, optional
            当前小节和弦的 pitch classes；只保留
            ``|样本 pc ∩ key_pcs| / |样本 pc| >= min_pc_overlap`` 的样本，
            并按其重叠度加权排序。
        min_pc_overlap : float, optional
            默认 0.34。
        max_leap : int, optional
            只保留「小节内最大音程绝对值 <= max_leap」的样本；
            想让动机可唱（不超过七度）时传 7。默认 None（不过滤）。
        """
        if self.n_bars <= 0 or int(k) <= 0:
            return []
        q = self.query_vector(query)
        if q is None:
            return []
        if q.shape[0] != self._vectors.shape[1]:      # 维度不匹配（旧索引）
            return []

        sims = self._vectors @ q                        # 向量已 L2 → 点积即余弦
        mask = np.ones(self.n_bars, dtype=bool)

        if style:
            style_mask = self._style_masks.get(str(style))
            if style_mask is None:
                return []
            mask &= style_mask
            if not bool(mask.any()):
                return []

        if max_leap is not None and self._max_leap.size == self.n_bars:
            mask &= (self._max_leap <= float(max_leap))
            if not bool(mask.any()):
                return []

        overlap = None
        if key_pcs:
            onehot = np.zeros(12, dtype=np.float32)
            for pc in key_pcs:
                onehot[int(pc) % 12] = 1.0
            if onehot.sum() <= 0:
                return []
            overlap = self._pc_overlap @ onehot
            threshold = DEFAULT_MIN_PC_OVERLAP if min_pc_overlap is None else float(min_pc_overlap)
            mask &= (overlap >= threshold - 1e-6)

        idx = np.nonzero(mask)[0]
        if idx.size == 0:
            return []
        score = sims[idx]
        if overlap is not None:
            score = score + PC_BONUS * overlap[idx]
        take = min(int(k), idx.size)
        if take < idx.size:
            part = np.argpartition(-score, take - 1)[:take]
        else:
            part = np.arange(idx.size)
        order = part[np.argsort(-score[part], kind="stable")]
        return [self._make_sample(int(idx[pos])) for pos in order]

    def _make_sample(self, row: int) -> BarSample:
        if row < len(self._meta):
            return BarSample.from_dict(self._meta[row], vector=self._vectors[row])
        # 元数据缺失时的降级：只用向量与 npz 里的标量
        style = self._styles[self._style_ids[row]] if self._styles else STYLE_UNKNOWN
        source = self._sources[self._source_ids[row]] if self._sources else ""
        pc_matrix = self._pc_matrix[row]
        pcs = tuple(int(pc) for pc in np.nonzero(pc_matrix > 0.5)[0])
        return BarSample(
            source=source,
            bar_index=int(self._bar_ids[row]),
            style=style,
            intervals=(),
            rhythm=(),
            density=float(self._density[row]),
            register_center=float(self._register[row]),
            pitch_classes=pcs,
            vector=self._vectors[row],
            pitches=(),
            voices=1,
            root_pc=0,
            duration=4.0,
        )

    # ------------------------------------------------------------------ #
    # 移调
    # ------------------------------------------------------------------ #
    def transpose_sample(self, sample: BarSample, target_root_pc: int) -> Tuple[int, ...]:
        """把样本整体平移到目标根音，返回移调后的绝对音高序列。

        位移取最小代表（[-6, +5]）；音程序列完全不变，音高集合整体平移。
        没有绝对音高时（降级样本），按音程从 ``60 + shift`` 重建。
        """
        if not isinstance(sample, BarSample):
            raise TypeError("transpose_sample 需要 BarSample")
        shift = _fold_shift(int(target_root_pc) - int(sample.root_pc or 0))
        if sample.pitches:
            return tuple(int(p) + shift for p in sample.pitches)
        base = 60 + shift
        out = [base]
        for iv in sample.intervals:
            out.append(out[-1] + int(iv))
        return tuple(out)

    @staticmethod
    def intervals_of(pitches: Sequence[int]) -> Tuple[int, ...]:
        """从绝对音高序列取音程（与 ``BarSample.intervals`` 同一套截断规则）。"""
        return intervals_from_pitches(pitches)

    def seed_intervals(self, sample: BarSample, target_root_pc: int,
                       max_notes: Optional[int] = None) -> Tuple[int, ...]:
        """移调后可直接喂 ``MotifTheme(intervals=...)`` 的音程序列。

        音程本身对移调不变（这正是「移调后轮廓不变」的数学保证），
        所以这里返回的是**经过移调流程重算**的序列，用于校验链路完整；
        真正的调性落点由移调后的音高（``transpose_sample``）决定。

        ``max_notes``：只取移调后前 N 个音（N 音动机 = N-1 个音程）。
        动机通常 4~5 音，传 5 可避免把 30 音的快速跑句整段当种子。
        """
        pitches = self.transpose_sample(sample, target_root_pc)
        if max_notes is not None and int(max_notes) >= 2:
            pitches = pitches[:int(max_notes)]
        return self.intervals_of(pitches)

    def scale_degrees(self, sample: BarSample, target_root_pc: int) -> Tuple[int, ...]:
        """移调后每个音相对目标根音的音级（0..11），验证和声色彩被整体搬移。"""
        target = int(target_root_pc) % 12
        return tuple((p - target) % 12 for p in self.transpose_sample(sample, target))

    # ------------------------------------------------------------------ #
    # 统计
    # ------------------------------------------------------------------ #
    def stats(self) -> Dict[str, Any]:
        """索引规模 / 风格分布 / 语料分布 / 均值指标。"""
        styles: Dict[str, int] = {}
        sources: Dict[str, int] = {}
        if self._styles:
            counts = np.bincount(self._style_ids) if self.n_bars else np.array([], dtype=np.int64)
            for sid, name in enumerate(self._styles):
                if sid < len(counts):
                    styles[name] = int(counts[sid])
        if self._sources:
            counts = np.bincount(self._source_ids) if self.n_bars else np.array([], dtype=np.int64)
            for sid, name in enumerate(self._sources):
                if sid < len(counts):
                    sources[name] = int(counts[sid])
        return {
            "bars": self.n_bars,
            "dim": self.dim,
            "styles": styles,
            "sources": sources,
            "sources_count": len(sources),
            "mean_density": float(self._density.mean()) if self.n_bars else 0.0,
            "mean_register": float(self._register.mean()) if self.n_bars else 0.0,
            "path": str(self.path) if self.path else "",
            "meta_available": bool(self._meta),
            "generated_at": self._generated_at,
            "last_error": self.last_error,
        }

    def interval_distribution(self, style: Optional[str] = None) -> np.ndarray:
        """整库（或某风格）的 25 格音程分布，供 KL 相似性验收用。"""
        hist = np.zeros(N_INTERVAL, dtype=np.float64)
        for row in range(self.n_bars):
            if style and self._styles:
                if self._styles[self._style_ids[row]] != style:
                    continue
            if row >= len(self._meta):
                continue
            for iv in self._meta[row].get("intervals", ()):
                iv = max(INTERVAL_LOW, min(INTERVAL_HIGH, int(iv)))
                hist[iv - INTERVAL_LOW] += 1.0
        return hist

    def all_samples(self, style: Optional[str] = None) -> List[BarSample]:
        """把索引里的样本全部物化成 ``BarSample``（分析 / 验收用）。"""
        rows = range(self.n_bars)
        if style:
            mask = self._style_masks.get(str(style))
            if mask is None:
                return []
            rows = np.nonzero(mask)[0]
        return [self._make_sample(int(row)) for row in rows]


__all__ = [
    "BarSample",
    "BarIndex",
    "VECTOR_DIM",
    "N_INTERVAL",
    "N_GRID",
    "KNOWN_STYLES",
    "STYLE_JP",
    "STYLE_US",
    "STYLE_BOSSA",
    "STYLE_BLUES",
    "STYLE_UNKNOWN",
    "DEFAULT_INDEX_PATH",
    "build_vector",
    "intervals_from_pitches",
    "estimate_root_pc",
    "extract_source",
    "style_from_name",
]