# -*- coding: utf-8 -*-
"""整曲重建策略：结构签名 / 表情签名 / 冷却 + 去抖闸门。

问题背景（实测日志）
--------------------
::

    重建总数=12  动机触发=5  参数触发=7
    [...] 参数变化 -> 重建整曲: style=jp_club_jazz bpm=108   ← 连续 3 次同 style/bpm！

旧签名把 ``style, bpm, airiness, warmth, tension, density`` 压成一个元组，于是
**任何**一个表情字段动了 0.01 都会触发一次整曲重建（3-4 分钟），播放被重置，
曲目在 40 小节附近中断重来。而 density/airiness/warmth/tension 恰恰会被
手机运动特征(motion)、姿态传感器和 UI 滑块持续微调。

解决思路：把签名拆成两层
------------------------
1. ``STRUCTURAL_FIELDS = ("style", "bpm")``
   —— 只有「结构」变了才值得整曲重建（编曲、段落、BPM 网格全变）。
2. ``EXPRESSIVE_FIELDS = ("density", "airiness", "warmth", "tension")``
   —— 只影响下一段生成的表情参数：**不重建**，标记 pending_expressive，
   在下一次自然生成段落时生效（见 ``expressive_delta``）。

例外：表情变化幅度大（用户一次性拉到底，> 0.25）才允许重建，且仍受冷却限制。

``RebuildGate`` 负责：
- 冷却（默认 150s 内最多重建一次）；
- 去抖（触发条件需持续 debounce_sec 才算数，拖滑块的中途不算）；
- 重建期间的新请求不叠加，合并成一个 pending，冷却结束后补跑一次；
- 记录 ``last_reason`` / ``last_rebuild_at`` / ``pending``，供日志与 /api/synthesis/status 用。

本模块纯逻辑、无 I/O、不依赖 Flask / sounddevice / numpy，便于直接单测。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

# --------------------------------------------------------------------------- #
# 签名分层
# --------------------------------------------------------------------------- #
#: 结构字段：变了才值得整曲重建（编曲 / 段落 / BPM 网格都会变）
STRUCTURAL_FIELDS = ("style", "bpm")
#: 表情字段：只影响下一段生成，不触发重建
EXPRESSIVE_FIELDS = ("density", "airiness", "warmth", "tension")

#: BPM 容差：±2 BPM 视为同一结构。
#: 映射层的 bpm 由 energy 派生，而 energy 会被 occupancy / lux / time_of_day 修正，
#: 环境遥测的微小扰动不应改写「结构」，否则又变成一次 3 分钟重建。
BPM_TOLERANCE = 2

DEFAULT_COOLDOWN_SEC = 150.0
DEFAULT_DEBOUNCE_SEC = 3.0
DEFAULT_EXPRESSIVE_DELTA = 0.25

#: 触发原因字符串（日志 / 状态 API 共用，别在别处硬编码）
REASON_MOTIF = "motif_changed"
REASON_STRUCTURAL = "structural_changed"
REASON_EXPRESSIVE_JUMP = "expressive_jump"
REASON_EXPRESSIVE_ONLY = "expressive_only"


# --------------------------------------------------------------------------- #
# 取值工具：兼容 MusicalParams 对象与 dict
# --------------------------------------------------------------------------- #
def _get(params: Any, name: str, default: Any) -> Any:
    if params is None:
        return default
    if isinstance(params, dict):
        value = params.get(name, default)
    else:
        value = getattr(params, name, default)
    return default if value is None else value


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp01(value: Any) -> float:
    return max(0.0, min(1.0, _as_float(value, 0.0)))


# --------------------------------------------------------------------------- #
# 签名
# --------------------------------------------------------------------------- #
def structural_signature(params: Any) -> Tuple[str, int]:
    """结构签名：``(style, bpm)``。bpm 取整，避免 108.0000001 这类噪声。"""
    style = str(_get(params, "style", "") or "")
    bpm = int(round(_as_float(_get(params, "bpm", 0), 0.0)))
    return (style, bpm)


def expressive_signature(params: Any) -> Tuple[float, ...]:
    """表情签名：四个 0..1 连续量，round 到 2 位（1% 精度足够描述表情）。"""
    return tuple(round(_clamp01(_get(params, name, 0.0)), 2) for name in EXPRESSIVE_FIELDS)


def split_signature(params: Any) -> Tuple[Tuple[str, int], Tuple[float, ...]]:
    """把参数拆成 ``(结构签名, 表情签名)`` 两层。

    >>> s, e = split_signature(MusicalParams(style="jp_club_jazz", bpm=108, density=0.55))
    >>> s
    ('jp_club_jazz', 108)
    >>> e
    (0.55, 0.55, 0.6, 0.3)
    """
    return structural_signature(params), expressive_signature(params)


def _as_expressive_vector(value: Any) -> Tuple[float, ...]:
    """接受 MusicalParams / dict / 已算好的表情元组，统一成 4 元组。"""
    if isinstance(value, (tuple, list)):
        items = [round(_clamp01(v), 2) for v in value][: len(EXPRESSIVE_FIELDS)]
        while len(items) < len(EXPRESSIVE_FIELDS):
            items.append(0.0)
        return tuple(items)
    # MusicalParams 对象或 dict：缺字段按 0.0 处理
    return expressive_signature(value)


def expressive_deltas(old: Any, new: Any) -> Dict[str, float]:
    """逐字段的表情差（绝对值），便于日志指出到底是哪个滑块在动。"""
    a = _as_expressive_vector(old)
    b = _as_expressive_vector(new)
    return {name: round(abs(b[i] - a[i]), 4) for i, name in enumerate(EXPRESSIVE_FIELDS)}


def expressive_delta(old: Any, new: Any) -> float:
    """表情变化的幅度：取四个字段里最大的绝对差（0..1）。"""
    deltas = expressive_deltas(old, new)
    return max(deltas.values()) if deltas else 0.0


def structural_diff(old: Any, new: Any, bpm_tolerance: int = BPM_TOLERANCE) -> str:
    """结构差异的人类可读描述；没有结构变化返回空串。

    bpm 差值 <= ``bpm_tolerance`` 视为同结构（环境遥测造成的抖动），只报 style 变化。
    """
    old_style, old_bpm = structural_signature(old) if not _is_struct_tuple(old) else old
    new_style, new_bpm = structural_signature(new) if not _is_struct_tuple(new) else new
    if old_style != new_style:
        return f"style {old_style or '-'}->{new_style or '-'}"
    if abs(int(new_bpm) - int(old_bpm)) > int(bpm_tolerance):
        return f"bpm {old_bpm}->{new_bpm}"
    return ""


def _is_struct_tuple(value: Any) -> bool:
    """判断传入的是不是已经算好的 ``(style, bpm)`` 结构签名。"""
    return (
        isinstance(value, (tuple, list))
        and len(value) == 2
        and isinstance(value[0], str)
    )


def structural_changed(old: Any, new: Any, bpm_tolerance: int = BPM_TOLERANCE) -> bool:
    """结构签名是否真的变了（含 bpm 容差）。"""
    return bool(structural_diff(old, new, bpm_tolerance=bpm_tolerance))


# --------------------------------------------------------------------------- #
# 冷却 + 去抖闸门
# --------------------------------------------------------------------------- #
class RebuildGate:
    """整曲重建闸门：决定「这次参数变化要不要重建整曲」。

    参数
    ----
    cooldown_sec:
        两次重建的最小间隔（默认 150s）。冷却期内的请求不丢弃，记为 pending。
    debounce_sec:
        触发条件需要持续这么久才算数（默认 3s），拖滑块的中途不重建。
        用户主动确认动机（motif_changed）视为明确意图，不走去抖。
    expressive_delta:
        表情变化超过该幅度才允许重建（默认 0.25，即「一次性拉到底」）。
    clock:
        时钟函数，默认 ``time.monotonic``；测试可注入假时钟。
    logger:
        日志函数，默认 ``print``。
    """

    def __init__(
        self,
        cooldown_sec: float = DEFAULT_COOLDOWN_SEC,
        debounce_sec: float = DEFAULT_DEBOUNCE_SEC,
        expressive_delta: float = DEFAULT_EXPRESSIVE_DELTA,
        clock: Optional[Callable[[], float]] = None,
        logger: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.cooldown_sec = max(0.0, float(cooldown_sec))
        self.debounce_sec = max(0.0, float(debounce_sec))
        self.expressive_threshold = max(0.0, float(expressive_delta))
        self._clock = clock or time.monotonic
        self.logger = logger or print

        self._lock = threading.RLock()
        # ---- 对外可读的状态（任务要求：last_reason / last_rebuild_at / pending）----
        self.last_reason: str = ""
        self.last_rebuild_at: float = 0.0          # clock 时间轴
        self.last_ready_at: float = 0.0
        self.last_skip_reason: str = ""
        self.pending: bool = False
        self.pending_reason: str = ""
        self.pending_kind: str = ""                # motif | structural | expressive
        self.pending_at: float = 0.0
        self.busy: bool = False
        self.rebuild_count: int = 0
        self.skip_count: int = 0
        # ---- 去抖内部状态 ----
        self._watch_key: str = ""
        self._watch_since: float = 0.0

    # ------------------------------------------------------------------ #
    def now(self) -> float:
        return float(self._clock())

    def cooldown_remaining(self, now: Optional[float] = None) -> float:
        """距冷却结束还剩多少秒（0 表示可以重建）。"""
        now = self.now() if now is None else float(now)
        with self._lock:
            if self.last_rebuild_at <= 0.0:
                return 0.0
            return max(0.0, self.cooldown_sec - (now - self.last_rebuild_at))

    # ------------------------------------------------------------------ #
    def _classify(
        self,
        structural_changed: Any,
        expressive_delta: float,
        motif_changed: Any,
    ) -> Tuple[str, str, bool]:
        """把三类输入归一成 (触发键, 触发原因, 是否受去抖约束)。"""
        if motif_changed:
            detail = motif_changed if isinstance(motif_changed, str) else ""
            if detail.startswith(REASON_MOTIF):
                reason = detail          # 调用方已经带上原因前缀，别重复拼
            elif detail:
                reason = f"{REASON_MOTIF}: {detail}"
            else:
                reason = REASON_MOTIF
            return ("motif", reason, False)

        if structural_changed:
            detail = structural_changed if isinstance(structural_changed, str) else ""
            if detail.startswith(REASON_STRUCTURAL):
                reason = detail
            elif detail:
                reason = f"{REASON_STRUCTURAL}: {detail}"
            else:
                reason = REASON_STRUCTURAL
            return ("structural", reason, True)

        delta = _as_float(expressive_delta, 0.0)
        if delta > self.expressive_threshold + 1e-9:
            return ("expressive", f"{REASON_EXPRESSIVE_JUMP} delta={delta:.2f}", True)

        return ("", "", False)

    # ------------------------------------------------------------------ #
    def should_rebuild(
        self,
        structural_changed: Any,
        expressive_delta: float = 0.0,
        motif_changed: Any = False,
        now: Optional[float] = None,
        reserve: bool = True,
    ) -> Tuple[bool, str]:
        """判断这次变化是否放行整曲重建。

        参数
        ----
        structural_changed:
            ``True`` 或人类可读的差异描述（如 ``"style jp_club_jazz->us_swing"``）。
        expressive_delta:
            本次表情变化幅度（``expressive_delta(old, new)`` 的结果，0..1）。
        motif_changed:
            ``True`` 或描述串；用户在手机端按 ✓ 确认动机。
        now:
            当前时刻（默认取 ``clock()``）。

        返回
        ----
        ``(是否重建, 原因字符串)``。原因用于日志：
        ``motif_changed (冷却已过)`` / ``structural_changed: bpm 108->118 (冷却已过)`` /
        ``expressive_only delta=0.03`` / ``structural_changed 冷却中，已排队 (剩余 88s)``。

        ``reserve=True``（默认）时，返回 True 的同时就把闸门置为 busy 并记下
        ``last_rebuild_at``：这样「回调线程 + 补评估线程」同时放行也不会叠加重建。
        调用方真正开跑后应调用 :meth:`mark_begin`（幂等）与 :meth:`mark_end`。
        """
        now = self.now() if now is None else float(now)
        with self._lock:
            key, reason, debounced = self._classify(
                structural_changed, expressive_delta, motif_changed
            )

            # ---- 1) 纯表情小幅变化：不重建，只记 pending_expressive ----
            if not key:
                delta = _as_float(expressive_delta, 0.0)
                self._watch_key = ""
                # 触发条件已经消失：结构/表情类的排队请求作废；
                # 「用户确认动机」是明确意图，没有可比对的结构差异，必须留着。
                if self.pending and self.pending_kind in ("structural", "expressive"):
                    self.pending = False
                    self.pending_reason = ""
                    self.pending_kind = ""
                self.last_skip_reason = f"{REASON_EXPRESSIVE_ONLY} delta={delta:.2f}"
                self.skip_count += 1
                return (False, self.last_skip_reason)

            # ---- 2) 记录触发条件首次出现的时刻（key 只用粗类别，
            #         不含 detail，否则 bpm 108->130->128 抖动会永远重新计时）----
            if key != self._watch_key:
                self._watch_key = key
                self._watch_since = now
            held = now - self._watch_since

            # ---- 3) 重建进行中：不叠加，只合并成一个 pending ----
            if self.busy:
                self.pending = True
                self.pending_reason = reason
                self.pending_kind = key
                self.pending_at = now
                self.last_skip_reason = f"{reason} 重建进行中，已合并为 pending"
                self.skip_count += 1
                return (False, self.last_skip_reason)

            # ---- 4) 冷却：不丢弃，排队，冷却结束后补跑一次 ----
            remain = self.cooldown_sec - (now - self.last_rebuild_at) if self.last_rebuild_at > 0 else 0.0
            if remain > 0.0:
                self.pending = True
                self.pending_reason = reason
                self.pending_kind = key
                self.pending_at = now
                self.last_skip_reason = f"{reason} 冷却中，已排队 (剩余 {remain:.0f}s)"
                self.skip_count += 1
                return (False, self.last_skip_reason)

            # ---- 5) 去抖：触发条件要站住 debounce_sec（拖滑块的中途不重建）----
            if debounced and self.debounce_sec > 0.0 and held + 1e-9 < self.debounce_sec:
                self.last_skip_reason = f"{reason} 去抖中 {held:.1f}/{self.debounce_sec:.1f}s"
                self.skip_count += 1
                return (False, self.last_skip_reason)

            # ---- 6) 放行 ----
            self.pending = False
            self.pending_reason = ""
            self.pending_kind = ""
            self.last_reason = reason
            self._watch_key = ""
            suffix = "(首次重建)" if self.rebuild_count == 0 else "(冷却已过)"
            if reserve:
                # 立刻占位：另一个线程（回调 vs 补评估）再来问时会撞上 busy
                self.busy = True
                self.last_rebuild_at = now
                self.rebuild_count += 1
            return (True, f"{reason} {suffix}".strip())

    @property
    def needs_attention(self) -> bool:
        """是否还有未结清的触发（去抖计时中 / 冷却排队中）。

        供 serve.py 的补评估线程使用：参数不再变化时，靠它把「去抖到期」
        和「冷却结束」的请求真正落地，否则等待中的重建永远不会发生。
        """
        with self._lock:
            return bool(self._watch_key) or bool(self.pending)

    # ------------------------------------------------------------------ #
    def mark_begin(self, reason: str = "", now: Optional[float] = None) -> None:
        """重建真正开始：记时间戳、置 busy、清掉旧的 pending。

        幂等：``should_rebuild`` 已用 ``reserve`` 占位时不会重复计数。
        """
        now = self.now() if now is None else float(now)
        with self._lock:
            self.last_reason = reason or self.last_reason
            if self.busy:
                return
            self.busy = True
            self.last_rebuild_at = now
            self.rebuild_count += 1
            self.pending = False
            self.pending_reason = ""
            self.pending_kind = ""
            self._watch_key = ""
            self._watch_since = now

    def mark_end(self, ok: bool = True, now: Optional[float] = None) -> None:
        """重建结束：置 ready 时间戳、清 busy。

        失败也保留 ``last_rebuild_at``（冷却照算），避免失败后立刻无限重试。
        """
        now = self.now() if now is None else float(now)
        with self._lock:
            self.busy = False
            if ok:
                self.last_ready_at = now

    def clear_pending(self) -> None:
        with self._lock:
            self.pending = False
            self.pending_reason = ""
            self.pending_kind = ""

    def take_pending(self, now: Optional[float] = None) -> Optional[str]:
        """冷却结束后取出排队的重建原因（取一次即清空）；没有则返回 None。"""
        now = self.now() if now is None else float(now)
        with self._lock:
            if not self.pending or self.busy:
                return None
            if self.cooldown_remaining(now) > 0.0:
                return None
            reason = self.pending_reason or self.last_reason
            self.pending = False
            self.pending_reason = ""
            self.pending_kind = ""
            return reason

    # ------------------------------------------------------------------ #
    def status(self, now: Optional[float] = None) -> Dict[str, Any]:
        """闸门状态快照（给 /api/synthesis/status 与调试日志用）。"""
        now = self.now() if now is None else float(now)
        with self._lock:
            return dict(
                busy=self.busy,
                last_reason=self.last_reason,
                last_rebuild_at=self.last_rebuild_at,
                last_ready_at=self.last_ready_at,
                last_skip_reason=self.last_skip_reason,
                pending=self.pending,
                pending_reason=self.pending_reason,
                pending_kind=self.pending_kind,
                cooldown_remaining_sec=round(self.cooldown_remaining(now), 1),
                cooldown_sec=self.cooldown_sec,
                debounce_sec=self.debounce_sec,
                expressive_delta_threshold=self.expressive_threshold,
                rebuild_count=self.rebuild_count,
                skip_count=self.skip_count,
            )


__all__ = [
    "STRUCTURAL_FIELDS",
    "EXPRESSIVE_FIELDS",
    "BPM_TOLERANCE",
    "DEFAULT_COOLDOWN_SEC",
    "DEFAULT_DEBOUNCE_SEC",
    "DEFAULT_EXPRESSIVE_DELTA",
    "REASON_MOTIF",
    "REASON_STRUCTURAL",
    "REASON_EXPRESSIVE_JUMP",
    "REASON_EXPRESSIVE_ONLY",
    "structural_signature",
    "expressive_signature",
    "split_signature",
    "expressive_deltas",
    "expressive_delta",
    "structural_diff",
    "structural_changed",
    "RebuildGate",
]
