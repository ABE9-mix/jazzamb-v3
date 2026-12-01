# -*- coding: utf-8 -*-
"""ContinuousPlayback —— 永不中断的版本化播放会话（Continuous Playback）。

问题背景（实测）
----------------
旧实现（serve.py 的 RackPlayer + StemRack）在参数变化时整体替换 rack.channels：

  1. 通道 pos 被按「当前小节 + 小节内比例」重算 → 听众听到跳回 / 中断；
  2. ``_bar_loop`` 用 ``pos >= dur - 0.25 → rewind`` 判断循环，重建后 BPM / 时长
     变化让 pos 与 dur 不匹配 → 提前 rewind（40 小节附近中断的直接嫌疑）；
  3. 新轨道未就绪时可能播空；
  4. 不同版本的 stem 混在同一条流里（旧参数的和声 + 新参数的节奏）。

本模块的答案：版本化播放会话
----------------------------
一个「版本」（:class:`PlaybackVersion`）= 一次生成产出的全部角色轨道 + 该版本
BPM 下的 bar_offsets + 不含尾音的净长度 nominal_samples。

  播放模式「真实乐队」：旧版一直演，乐手（生成线程）在后台换谱，
  换好了**等小节线**（``commit_at_next_bar``），到线才换；换谱期间听众听不到断裂。

``mix()`` 永远只从 ``_active`` 这一个版本取**所有**通道；新版先在 ``stage()``
里静置进 pending，到小节线才原子切换。切换瞬间旧版进入 5ms 等功率淡出（1.8s
尾音自然融进新版头部），新版从第 0 小节淡入。切换后 ``position()`` 的 bar 从 1
重新计，但 ``wall_clock_sec`` 只增不减，UI 据此判断「没断」。

不变量（invariants）
-------------------
I1 单一版本原子性
    任意采样上音频只由 ``_active`` 构成，外加「切换瞬间正在等功率淡出的旧版残余」
    （严格 ≤ crossfade_ms）。绝不存在「旧版和声 + 新版节奏」同时满幅混合。
    切换动作在同一把锁内：先 ``_active = new``，再重置 ``_pos = 0``。
I2 小节线切换
    ``commit_at_next_bar()`` 只置 ``_pending_commit``；``mix()`` 内部用 active
    版本的 ``bar_offsets`` 找当前游标之后的下一个小节边界，跨过才真正换版。
I3 永不断流
    有 active 版本时游标 ``pos % nominal`` 循环，不留空块；``mix()`` 内任何异常
    都被吞掉并返回同形状静音块，只累加 ``error_count``，不让音频回调崩。
I4 净长度回绕
    回绕判据是 ``nominal_samples``（不含 1.8s 尾音），不是数组长度 dur；尾音通过
    「上一圈 tail 叠加到本圈头部」自然重叠，回绕点不出现电平塌陷。
I5 时间单调
    ``wall_clock_sec = 已播放帧数 / sr``，只增不减，与换版无关。

依赖：只依赖 numpy。**不 import** stem_rack / serve / pretty_midi / sounddevice，
保证音频回调路径没有重依赖、可单独验证。
"""
from __future__ import annotations

import threading
import time
import traceback
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

DEFAULT_SR = 44100
DEFAULT_CHANNELS = 2
DEFAULT_TAIL_SEC = 1.8
BEATS_PER_BAR = 4
DEFAULT_CROSSFADE_MS = 5.0


# --------------------------------------------------------------------------- #
# 音频工具
# --------------------------------------------------------------------------- #
def bar_grid(bpm: float, total_bars: int, sr: int = DEFAULT_SR,
             beats_per_bar: int = BEATS_PER_BAR) -> List[int]:
    """按 bpm 生成每小节起始采样（逐小节取整，避免累计漂移）。"""
    try:
        bpm = float(bpm)
    except (TypeError, ValueError):
        return []
    if bpm <= 0 or int(total_bars) <= 0:
        return []
    step = beats_per_bar * 60.0 / bpm * float(sr)
    return [int(round(i * step)) for i in range(int(total_bars))]


def normalize_track(audio: Any, channels: int = DEFAULT_CHANNELS) -> np.ndarray:
    """把任意形状/类型的轨道规整成 (N, channels) float32 C 连续数组。"""
    a = np.asarray(audio)
    if a.ndim == 0:
        a = a.reshape(1, 1)
    if a.ndim == 1:
        a = a[:, None]
    if a.ndim != 2:
        raise ValueError(f"轨道必须是 1D/2D，实际 {a.ndim}D")
    if a.shape[1] == 0:
        return np.zeros((a.shape[0], channels), dtype=np.float32)
    if a.shape[1] == 1 and channels > 1:
        a = np.repeat(a, channels, axis=1)
    elif a.shape[1] < channels:
        pad = np.zeros((a.shape[0], channels - a.shape[1]), dtype=np.float32)
        a = np.hstack([a.astype(np.float32, copy=False), pad])
    elif a.shape[1] > channels:
        a = a[:, :channels]
    return np.ascontiguousarray(a, dtype=np.float32)


# --------------------------------------------------------------------------- #
# 版本
# --------------------------------------------------------------------------- #
@dataclass
class PlaybackVersion:
    """一次生成产物的完整快照：同一版本内所有角色来自**同一次**生成。

    字段（契约）
    ------------
    version_id    : 递增版本号
    params        : 该版本的参数快照（style / bpm / ...）
    tracks        : role -> audio，形状 (N, 2)，**必须**含 1.8s 尾音（N ≈ nominal+tail）
    bar_offsets   : 每小节起始采样（按该版本 bpm 计算，offsets[0] == 0）
    total_bars    : 小节数
    created_at    : 构建完成时间戳

    派生字段
    --------
    sr / tail_sec  : 采样率与尾音长度（构造时可覆盖）
    nominal_samples: **不含尾音**的净长度，循环回绕的判据（I4）
    bpm / gains / mutes：便于二期直接映射 StemRack 的通道增益
    """

    version_id: int
    params: Dict[str, Any] = field(default_factory=dict)
    tracks: Dict[str, np.ndarray] = field(default_factory=dict)
    bar_offsets: List[int] = field(default_factory=list)
    total_bars: int = 0
    created_at: float = field(default_factory=time.time)
    # ---- 可选 / 派生 ----
    sr: int = DEFAULT_SR
    tail_sec: float = DEFAULT_TAIL_SEC
    nominal_samples: int = 0
    bpm: float = 0.0
    gains: Dict[str, float] = field(default_factory=dict)
    mutes: Dict[str, bool] = field(default_factory=dict)
    label: str = ""
    # ---- 由 __post_init__ 计算，不是构造参数 ----
    length: int = field(default=0, init=False, repr=False)
    usable: bool = field(default=True, init=False, repr=False)
    reason: str = field(default="", init=False, repr=False)

    # ------------------------------------------------------------------ #
    def __post_init__(self):
        self.params = dict(self.params or {})
        self.version_id = int(self.version_id)
        try:
            self.sr = int(self.sr or DEFAULT_SR)
        except (TypeError, ValueError):
            self.sr = DEFAULT_SR
        try:
            self.tail_sec = float(self.tail_sec if self.tail_sec is not None else DEFAULT_TAIL_SEC)
        except (TypeError, ValueError):
            self.tail_sec = DEFAULT_TAIL_SEC

        if not self.bpm:
            try:
                self.bpm = float(self.params.get("bpm") or 0.0)
            except (TypeError, ValueError):
                self.bpm = 0.0

        # 轨道规整（保留角色顺序 = 字典插入顺序，渲染确定）
        clean: Dict[str, np.ndarray] = {}
        for role, aud in (self.tracks or {}).items():
            if aud is None:
                continue
            clean[str(role)] = normalize_track(aud, DEFAULT_CHANNELS)
        self.tracks = clean
        self.length = max((len(a) for a in clean.values()), default=0)

        try:
            self.total_bars = int(self.total_bars or 0)
        except (TypeError, ValueError):
            self.total_bars = 0
        if self.total_bars <= 0:
            self.total_bars = int(len(self.bar_offsets) or self.params.get("total_bars") or 0)

        try:
            self.bar_offsets = sorted(int(b) for b in (self.bar_offsets or []))
        except (TypeError, ValueError):
            self.bar_offsets = []
        if not self.bar_offsets and self.bpm > 0 and self.total_bars > 0:
            self.bar_offsets = bar_grid(self.bpm, self.total_bars, self.sr)

        # 净长度（不含尾音）：优先按小节网格推，其次按「数组长 - 尾音」
        try:
            self.nominal_samples = int(self.nominal_samples or 0)
        except (TypeError, ValueError):
            self.nominal_samples = 0
        if self.nominal_samples <= 0:
            if len(self.bar_offsets) >= 2:
                bar_len = self.bar_offsets[1] - self.bar_offsets[0]
                self.nominal_samples = self.bar_offsets[-1] + bar_len
            elif len(self.bar_offsets) == 1:
                self.nominal_samples = 0
        if self.nominal_samples <= 0 and self.length > 0:
            self.nominal_samples = max(1, self.length - self.tail_samples)
        if self.length > 0:
            # 绝不让游标跑出数组：nominal 不得超过实际音频长度
            self.nominal_samples = min(max(1, self.nominal_samples), self.length)

        # 可用性判定（空 tracks / 全零 / 太短 → 不可用，commit 时拒收，旧版继续播）
        if not self.tracks:
            self.usable, self.reason = False, "tracks 为空"
        elif self.length <= 16:
            self.usable, self.reason = False, f"轨道太短 length={self.length}"
        elif self.nominal_samples <= 16:
            self.usable, self.reason = False, f"nominal_samples={self.nominal_samples}"
        else:
            peak = max(float(np.max(np.abs(a))) if a.size else 0.0 for a in self.tracks.values())
            if peak <= 1e-7:
                self.usable, self.reason = False, "全部轨道静音（peak≈0）"
            else:
                self.usable, self.reason = True, ""

    # ------------------------------------------------------------------ #
    @property
    def tail_samples(self) -> int:
        return int(round(max(0.0, self.tail_sec) * self.sr))

    @property
    def nominal_sec(self) -> float:
        return self.nominal_samples / float(self.sr) if self.sr else 0.0

    @property
    def length_sec(self) -> float:
        return self.length / float(self.sr) if self.sr else 0.0

    def gain_of(self, role: str) -> float:
        if self.mutes.get(role):
            return 0.0
        try:
            return max(0.0, float(self.gains.get(role, 1.0)))
        except (TypeError, ValueError):
            return 1.0

    def summary(self) -> dict:
        return dict(version_id=self.version_id, bpm=round(self.bpm, 2),
                    style=str(self.params.get("style", "")), total_bars=self.total_bars,
                    nominal_sec=round(self.nominal_sec, 3), length_sec=round(self.length_sec, 3),
                    tail_sec=round(self.tail_sec, 3), roles=sorted(self.tracks),
                    usable=self.usable, reason=self.reason, label=self.label)

    # ------------------------------------------------------------------ #
    @classmethod
    def from_tracks(cls, version_id: int, tracks: Dict[str, np.ndarray], bpm: float,
                    total_bars: int, params: Optional[dict] = None, sr: int = DEFAULT_SR,
                    tail_sec: float = DEFAULT_TAIL_SEC,
                    nominal_samples: int = 0, label: str = "") -> "PlaybackVersion":
        """便捷构造：按 bpm 自动生成 bar_offsets，nominal 自动从轨道长度推。"""
        p = dict(params or {})
        p.setdefault("bpm", float(bpm))
        return cls(version_id=version_id, params=p, tracks=dict(tracks),
                   bar_offsets=bar_grid(bpm, total_bars, sr), total_bars=int(total_bars),
                   sr=int(sr), tail_sec=float(tail_sec), bpm=float(bpm),
                   nominal_samples=int(nominal_samples or 0), label=str(label or ""))


# --------------------------------------------------------------------------- #
# 播放会话
# --------------------------------------------------------------------------- #
class ContinuousPlayback:
    """永不中断的版本化播放：旧版继续，新版就绪后在小节线原子切换。

    线程模型
    --------
    ``mix()`` 由音频回调线程调用；``stage()`` / ``commit_at_next_bar()`` 由生成线程
    或 HTTP 线程调用。所有状态变更在同一把 RLock 内完成，``mix()`` 整个块持锁
    （1024 帧的 numpy 运算，亚毫秒级），因此换版不会与回调交错。
    """

    def __init__(self, sr: int = DEFAULT_SR, channels: int = DEFAULT_CHANNELS,
                 crossfade_ms: float = DEFAULT_CROSSFADE_MS, master_gain: float = 1.0,
                 loop_tail_overlap: bool = True, verbose: bool = True):
        self.sr = int(sr)
        self.channels = int(channels)
        self._xfade = max(1, int(round(float(crossfade_ms) * self.sr / 1000.0)))
        self._master_gain = float(master_gain)
        self._loop_tail_overlap = bool(loop_tail_overlap)
        # 接 sounddevice 回调时用 verbose=False：换版日志在回调线程里 print 会阻塞
        # 音频线程（Windows 控制台尤其），调试/验证时再打开。
        self._verbose = bool(verbose)

        self._lock = threading.RLock()
        self._active: Optional[PlaybackVersion] = None
        self._pending: Optional[PlaybackVersion] = None
        self._pending_commit = False

        # 播放游标（均在 active 版本的本地采样坐标）
        self._pos = 0
        self._loops = 0

        # 切换瞬间旧版的等功率淡出残余（严格 ≤ xfade 采样）
        self._fade_ver: Optional[PlaybackVersion] = None
        self._fade_pos = 0
        self._fade_loops = 0
        self._fade_idx = 0
        self._fade_rem = 0

        # 混音台状态（role -> gain/mute）：由 Conductor / 用户 API 写入，
        # 跨版本保持 —— 换版不该把「lead 被静音」这种推子位置重置。
        self._channel_gains: Dict[str, float] = {}
        self._channel_mutes: Dict[str, bool] = {}

        # 统计
        self._wall_frames = 0          # 已送出的帧数（真实播放时长，只增不减）
        self._created_at = time.time()
        self._error_count = 0
        self._last_error = ""
        self._refused_commits = 0
        self._staged_count = 0
        self._switch_count = 0
        self._switches: List[dict] = []
        self._last_switch: dict = {}
        self._started_at_sample = 0
        self._silent_blocks = 0
        self._last_rms = 0.0
        self._peak = 0.0

    # ------------------------------------------------------------------ #
    # 构建侧 API
    # ------------------------------------------------------------------ #
    def stage(self, version: PlaybackVersion) -> bool:
        """后台构建好的版本放进 pending（不打断当前播放）。

        最新一版覆盖旧 pending（生成线程可能连续提交多版）。永不抛异常。
        """
        if not isinstance(version, PlaybackVersion):
            self._note_error(f"stage: 需要 PlaybackVersion，收到 {type(version).__name__}")
            return False
        try:
            # 通道数对齐（回调里不做重采样/重排，避免落进热路径）
            if self.channels != DEFAULT_CHANNELS:
                fixed = {}
                for role, aud in version.tracks.items():
                    fixed[role] = normalize_track(aud, self.channels)
                version.tracks = fixed
                version.length = max((len(a) for a in fixed.values()), default=0)
        except Exception:  # noqa: BLE001 - 只降级，不打断播放
            self._note_error(f"stage: 轨道通道对齐失败\n{traceback.format_exc(limit=2)}")
            return False
        with self._lock:
            self._pending = version
            self._staged_count += 1
            # 当前混音台状态先带给新版本，避免换版瞬间推子「回 1.0」
            version.gains.update(self._channel_gains)
            version.mutes.update(self._channel_mutes)
            ok = version.usable
        if not ok and self._verbose:
            print(f"[continuous] stage v{version.version_id} 不可用（{version.reason}），"
                  f"commit 会被拒收", flush=True)
        return True

    def set_channel_state(self, gains: Optional[Dict[str, float]] = None,
                          mutes: Optional[Dict[str, bool]] = None) -> None:
        """写入「混音台」状态（Conductor 逐小节调度 / 用户推子），立刻作用于当前版本。

        这是 ContinuousPlayback 与 Conductor 的唯一接缝：
        ContinuousPlayback 管「播哪一版」，Conductor 管「这一版里各通道多大声」。
        状态本身跨版本保持，换版时自动带到新版本上。
        """
        with self._lock:
            for role, g in (gains or {}).items():
                try:
                    self._channel_gains[str(role)] = max(0.0, float(g))
                except (TypeError, ValueError):
                    continue
            for role, m in (mutes or {}).items():
                self._channel_mutes[str(role)] = bool(m)
            self._apply_channel_state_locked()

    def _apply_channel_state_locked(self) -> None:
        v = self._active
        if v is None:
            return
        v.gains.update(self._channel_gains)
        v.mutes.update(self._channel_mutes)

    def commit_at_next_bar(self) -> bool:
        """只置「下一小节线换版」的意图；真正切换在 mix() 内部发生。

        返回 False 的情形（不抛异常、不影响当前播放）：
          * 没有 pending 版本；
          * pending 版本不可用（空 tracks / 全静音 / 太短）。
        """
        with self._lock:
            p = self._pending
            if p is None:
                return False
            if not p.usable:
                self._refused_commits += 1
                if self._verbose:
                    print(f"[continuous] 拒收 commit v{p.version_id}：{p.reason}（旧版继续播放）",
                          flush=True)
                return False
            self._pending_commit = True
            return True

    # ------------------------------------------------------------------ #
    # 音频回调 API
    # ------------------------------------------------------------------ #
    def mix(self, frames: int) -> np.ndarray:
        """取一个音频块。永不抛异常、永不返回空、永不返回 None。"""
        try:
            frames = int(frames)
        except (TypeError, ValueError):
            frames = 0
        if frames <= 0:
            return np.zeros((0, self.channels), dtype=np.float32)

        try:
            with self._lock:
                out = self._mix_locked(frames)
        except Exception:  # noqa: BLE001 - I3：异常吞掉，返回静音块
            self._error_count += 1
            self._last_error = traceback.format_exc(limit=3)
            out = np.zeros((frames, self.channels), dtype=np.float32)

        # 兜底整形：形状 / NaN / inf 一律修正，回调侧不需要防御
        if out is None or getattr(out, "shape", None) != (frames, self.channels):
            out = np.zeros((frames, self.channels), dtype=np.float32)
        elif not np.all(np.isfinite(out)):
            out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
            self._error_count += 1
            self._last_error = "输出含 NaN/Inf，已清零"
            out = np.ascontiguousarray(out, dtype=np.float32)

        # wall clock 只增不减（哪怕本块是静音/异常）
        with self._lock:
            self._wall_frames += frames
        return out

    def _mix_locked(self, frames: int) -> np.ndarray:
        out = np.zeros((frames, self.channels), dtype=np.float32)
        i = 0
        guard = 0

        while i < frames and guard < 128:
            guard += 1

            # ---------- 1) 切换残余：旧版等功率淡出 + 新版等功率淡入（同一段采样） ----------
            if self._fade_rem > 0 and self._fade_ver is not None and self._active is not None:
                take = min(frames - i, self._fade_rem)
                w_out, w_in = self._xfade_weights(self._fade_idx, take)
                # 旧版：在边界处继续往前读（若边界正好在末小节，读到的就是它的尾音）
                seg_old, self._fade_pos, self._fade_loops = self._render_span(
                    self._fade_ver, self._fade_pos, take, self._fade_loops)
                # 新版：从 0 开始，与旧版**同时**渲染，这才是等功率交叉（和方恒为 1）
                seg_new, self._pos, self._loops = self._render_span(
                    self._active, self._pos, take, self._loops)
                out[i:i + take] += seg_old * w_out[:, None] + seg_new * w_in[:, None]
                self._fade_idx += take
                self._fade_rem -= take
                if self._fade_rem <= 0:
                    self._fade_ver = None
                i += take
                continue

            # ---------- 2) 尚无 active：只有 commit 过才起播 ----------
            if self._active is None:
                if self._pending_commit and self._pending is not None and self._pending.usable:
                    self._do_switch(old_pos=0, block_index=i, first=True)
                    continue
                break  # 无可播版本 → 本块余下静音（未 start 的冷启动）

            act = self._active
            if not act.usable:
                break

            # ---------- 3) 计算本块内的切换点（小节线） ----------
            end = frames
            do_switch = False
            if self._pending_commit and self._pending is not None and self._pending.usable:
                boundary = self._next_boundary(act, self._pos)
                delta = boundary - self._pos
                if delta <= 0:
                    do_switch = True          # 正踩在小节线上：立即换
                    end = i
                elif i + delta < frames:
                    end = i + delta           # 本块内跨过该边界
                    do_switch = True
                # else: 边界在块后 → 本块不换

            # ---------- 4) 正常渲染 active（单版本，I1） ----------
            take = end - i
            if take > 0:
                p0 = self._pos
                seg, self._pos, self._loops = self._render_span(act, p0, take, self._loops)
                seg = self._apply_fade_in(seg, p0)     # 换版/起播后 5ms 等功率淡入
                out[i:i + take] += seg
                i += take

            if do_switch:
                self._do_switch(old_pos=self._pos, block_index=i, first=False)
                continue
            break

        # ---------- 5) 总增益 + 软限幅（只在过载时介入，避免谐波） ----------
        if self._master_gain != 1.0:
            out *= self._master_gain
        peak = float(np.max(np.abs(out))) if out.size else 0.0
        if peak > 1.0:
            out = np.tanh(out).astype(np.float32, copy=False)
            peak = float(np.max(np.abs(out))) if out.size else 0.0
        self._peak = peak
        self._last_rms = float(np.sqrt(np.mean(np.square(out)))) if out.size else 0.0
        if self._active is not None and self._last_rms <= 1e-7:
            self._silent_blocks += 1
        return np.ascontiguousarray(out, dtype=np.float32)

    # ------------------------------------------------------------------ #
    # 内部：渲染
    # ------------------------------------------------------------------ #
    def _render_span(self, ver: PlaybackVersion, pos: int, n: int,
                     loops: int) -> Tuple[np.ndarray, int, int]:
        """从 ver 的 pos 起读 n 帧（按 nominal 循环 + 尾音重叠），返回 (out, new_pos, loops)。"""
        out = np.zeros((n, self.channels), dtype=np.float32)
        nominal = int(ver.nominal_samples)
        if nominal <= 0 or n <= 0:
            return out, pos, loops

        cur = int(pos) % nominal       # I4：回绕判据 = 净长度，不是数组长度
        tail = ver.tail_samples if self._loop_tail_overlap else 0
        written = 0
        remaining = n
        guard = 0

        while remaining > 0 and guard < 4096:
            guard += 1
            take = min(remaining, nominal - cur)

            # 本圈头部（正片）
            for role, aud in ver.tracks.items():
                g = ver.gain_of(role)
                if g <= 0.0:
                    continue
                seg = aud[cur:cur + take]
                m = len(seg)
                if m:
                    if g == 1.0:
                        out[written:written + m] += seg
                    else:
                        out[written:written + m] += seg * g

            # 尾音重叠：第 2 圈起，把**上一圈**的 tail 段叠到本圈头部
            # （上一圈的绝对时刻 = 本圈时刻，所以取 nominal+cur 处的自然衰减尾音）
            if tail > 0 and loops >= 1 and cur < tail:
                ttake = min(take, tail - cur)
                for role, aud in ver.tracks.items():
                    g = ver.gain_of(role)
                    if g <= 0.0:
                        continue
                    s0 = nominal + cur
                    seg = aud[s0:s0 + ttake]
                    m = len(seg)
                    if m:
                        if g == 1.0:
                            out[written:written + m] += seg
                        else:
                            out[written:written + m] += seg * g

            cur += take
            written += take
            remaining -= take
            if cur >= nominal:
                cur = 0
                loops += 1

        return out, cur, loops

    def _apply_fade_in(self, seg: np.ndarray, p0: int) -> np.ndarray:
        """active 游标位于 [0, xfade) 时做等功率淡入（起播与每次换版各一次）。"""
        X = self._xfade
        if X <= 1 or p0 >= X or seg.size == 0:
            return seg
        m = min(len(seg), X - p0)
        if m <= 0:
            return seg
        j = np.arange(p0, p0 + m, dtype=np.float32)
        w = np.sin(0.5 * np.pi * j / float(X))
        seg[:m] *= w[:, None]
        return seg

    def _xfade_weights(self, start: int, n: int) -> Tuple[np.ndarray, np.ndarray]:
        """等功率交叉权重：旧版 cos(π/2·t)、新版 sin(π/2·t)，和方恒为 1（电平不塌）。

        两者作用在**同一段采样**上，所以切换点两侧电平连续，不会出现
        「先淡出到 0、再淡入」的 V 形空档。
        """
        t = np.clip((np.arange(start, start + n, dtype=np.float32)) / float(self._xfade),
                    0.0, 1.0)
        half = 0.5 * np.pi * t
        return np.cos(half), np.sin(half)

    def _next_boundary(self, ver: PlaybackVersion, pos: int) -> int:
        """active 版本中，游标之后的下一个小节边界（本地采样坐标）。"""
        nominal = int(ver.nominal_samples)
        if nominal <= 0:
            return pos
        offs = [b for b in ver.bar_offsets if 0 <= b < nominal]
        if not offs:
            return nominal
        j = bisect_left(offs, int(pos))
        if j < len(offs):
            return offs[j]
        return nominal               # 末小节之后 → 下一个边界就是回绕点

    def _do_switch(self, old_pos: int, block_index: int, first: bool = False) -> None:
        """原子换版：先设 _active，再重置所有游标（同一把锁内，I1）。"""
        old = self._active
        new = self._pending
        if new is None:
            self._pending_commit = False
            return
        old_loops = self._loops
        old_nominal = max(1, int(old.nominal_samples)) if old is not None else 1

        # ---- 原子段 ----
        self._active = new
        self._pos = 0
        self._loops = 0
        self._pending = None
        self._pending_commit = False
        # 混音台状态跟着新版走（Conductor 下一个小节会再按 section 覆盖）
        new.gains.update(self._channel_gains)
        new.mutes.update(self._channel_mutes)

        # 旧版进入等功率淡出（1.8s 尾音在此自然融入；不硬切）
        if (not first) and old is not None and old.usable and self._xfade > 1:
            self._fade_ver = old
            self._fade_pos = int(old_pos) % old_nominal
            self._fade_loops = old_loops
            self._fade_idx = 0
            self._fade_rem = self._xfade
        else:
            self._fade_ver = None
            self._fade_pos = 0
            self._fade_idx = 0
            self._fade_rem = 0

        if first:
            # 起播不算一次「换版」：没有旧版可淡出，只记录起点
            self._started_at_sample = int(self._wall_frames) + int(block_index)
            if self._verbose:
                print(f"[continuous] 起播 v{new.version_id}（bpm={float(new.bpm):.1f}，"
                      f"nominal={new.nominal_sec:.2f}s，"
                      f"{self._xfade * 1000.0 / self.sr:.1f}ms 淡入）", flush=True)
            return

        self._switch_count += 1
        rec = dict(seq=self._switch_count,
                   global_sample=int(self._wall_frames) + int(block_index),
                   old_version=(old.version_id if old is not None else 0),
                   new_version=new.version_id,
                   old_pos=int(old_pos),
                   old_bar=(self._bar_of(old, old_pos) if old is not None else 0),
                   new_bpm=round(float(new.bpm), 2),
                   new_total_bars=int(new.total_bars),
                   crossfade_ms=round(self._xfade * 1000.0 / self.sr, 2),
                   at=round(time.time() - self._created_at, 4))
        self._last_switch = rec
        self._switches.append(rec)
        if len(self._switches) > 64:
            del self._switches[:len(self._switches) - 64]
        if self._verbose:
            print(f"[continuous] 小节线换版 v{rec['old_version']} -> v{rec['new_version']} "
                  f"@采样 {rec['global_sample']}（旧版第 {rec['old_bar']} 小节线，"
                  f"新版 bpm={rec['new_bpm']}，crossfade={rec['crossfade_ms']}ms）", flush=True)

    def _bar_of(self, ver: Optional[PlaybackVersion], pos: int) -> int:
        if ver is None or not ver.bar_offsets:
            return 1
        return max(1, bisect_right(ver.bar_offsets, int(pos)))

    def _note_error(self, msg: str) -> None:
        self._error_count += 1
        self._last_error = msg

    # ------------------------------------------------------------------ #
    # 观测 API
    # ------------------------------------------------------------------ #
    def position(self) -> dict:
        """当前播放位置。bar 从 1 计（换版后从 1 重新开始），wall_clock_sec 只增不减。"""
        with self._lock:
            wall = self._wall_frames / float(self.sr) if self.sr else 0.0
            v = self._active
            if v is None:
                return dict(bar=0, beat=0.0, pos_sec=0.0, pos_samples=0, version_id=0,
                            total_bars=0, bpm=0.0, loop=0, nominal_sec=0.0,
                            wall_clock_sec=round(wall, 4), playing=False, pending=False)
            pos = int(self._pos)
            bar, beat = 1, 1.0
            offs = v.bar_offsets
            if offs:
                j = max(0, bisect_right(offs, pos) - 1)
                base = offs[j]
                nxt = offs[j + 1] if j + 1 < len(offs) else int(v.nominal_samples)
                bar_len = max(1, nxt - base)
                bar = j + 1
                beat = 1.0 + BEATS_PER_BAR * (pos - base) / float(bar_len)
            else:
                bar_len = max(1, int(v.nominal_samples))
                beat = 1.0 + BEATS_PER_BAR * (pos % bar_len) / float(bar_len)
            return dict(bar=int(bar), beat=round(float(beat), 3),
                        pos_sec=round(pos / float(self.sr), 4), pos_samples=pos,
                        version_id=int(v.version_id), total_bars=int(v.total_bars),
                        bpm=round(float(v.bpm), 2), loop=int(self._loops),
                        nominal_sec=round(v.nominal_sec, 3),
                        wall_clock_sec=round(wall, 4), playing=True,
                        pending=bool(self._pending is not None),
                        pending_commit=bool(self._pending_commit),
                        in_crossfade=bool(self._fade_rem > 0))

    def status(self) -> dict:
        with self._lock:
            a, p = self._active, self._pending
            pos = self.position()          # RLock 可重入
            return dict(
                mode="continuous_playback",
                sr=self.sr, channels=self.channels,
                crossfade_ms=round(self._xfade * 1000.0 / self.sr, 2),
                playing=bool(a is not None and a.usable),
                active_version=(a.version_id if a is not None else 0),
                active_params=(dict(a.params) if a is not None else {}),
                active_roles=(sorted(a.tracks) if a is not None else []),
                pending_version=(p.version_id if p is not None else 0),
                pending_usable=bool(p.usable) if p is not None else None,
                pending_reason=(p.reason if p is not None else ""),
                pending_commit=bool(self._pending_commit),
                in_crossfade=bool(self._fade_rem > 0),
                fade_out_remaining=round(self._fade_rem / float(self.sr), 5),
                bar=pos["bar"], beat=pos["beat"], pos_sec=pos["pos_sec"],
                version_id=pos["version_id"], wall_clock_sec=pos["wall_clock_sec"],
                loop=pos["loop"],
                switch_count=self._switch_count,
                last_switch=dict(self._last_switch),
                started_at_sample=self._started_at_sample,
                staged_count=self._staged_count,
                refused_commits=self._refused_commits,
                error_count=self._error_count,
                last_error=self._last_error.strip().splitlines()[-1] if self._last_error else "",
                silent_blocks=self._silent_blocks,
                peak=round(self._peak, 4), rms=round(self._last_rms, 4),
                loop_tail_overlap=self._loop_tail_overlap,
                channel_gains={r: round(g, 3) for r, g in self._channel_gains.items()},
                channel_mutes=dict(self._channel_mutes),
                session_age_sec=round(time.time() - self._created_at, 3),
            )

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        p = self.position()
        return (f"<ContinuousPlayback v{p['version_id']} bar={p['bar']} pos={p['pos_sec']:.2f}s "
                f"wall={p['wall_clock_sec']:.2f}s switches={self._switch_count} "
                f"errors={self._error_count}>")
