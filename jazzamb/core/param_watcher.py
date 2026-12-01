# -*- coding: utf-8 -*-
"""WebUI 参数监听器（ParamWatcher）——整曲重建的「采样 + 变化分类」层。

背景
----
serve.py 的整曲（ArrangementPlan / stems / StemRack）只在进程启动时构建一次；
WebUI 的 /api/mood 只修改 web.app.state.mood。没有监听器时，UI 上切换
style / mood 后，实际播放的 plan、rack 音色与段落不会跟着变化。

v7.1 起签名拆成两层（见 :mod:`jazzamb.core.rebuild_policy`）：

* **结构签名** ``(style, bpm)``——变了才值得整曲重建；
* **表情签名** ``(density, airiness, warmth, tension)``——只影响下一段生成。

旧实现把六个字段压成一个元组，于是手机运动特征(motion)、姿态传感器、UI 滑块
的每一次 0.01 微调都会触发 3-4 分钟的整曲重建，播放被反复重置，曲目在 40 小节
附近中断重来。现在 ParamWatcher 只负责「采样 + 分类」，**是否放行由
``RebuildGate`` 决定**（冷却 150s / 去抖 3s / 表情大跳 0.25）。

回调签名兼容两种：
``on_change(params, old_signature, new_signature, change)``（推荐，change 为 ParamChange）
``on_change(params, old_signature, new_signature)``（旧写法，自动降级）。

本模块只负责检测与调度，不依赖 Flask / sounddevice，便于单测。
"""
from __future__ import annotations

import inspect
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Tuple

from jazzamb.core.rebuild_policy import (
    EXPRESSIVE_FIELDS,
    STRUCTURAL_FIELDS,
    expressive_delta,
    expressive_deltas,
    expressive_signature,
    split_signature,
    structural_diff,
    structural_signature,
)

#: 兼容旧调用：完整签名（仅用于日志/对比，不再作为重建判据）
SIGNATURE_FIELDS = ("style", "bpm", "airiness", "warmth", "tension", "density")

#: 小于此幅度的表情抖动不打扰回调（与 mapper 的 min_delta 一致）
DEFAULT_NOTIFY_DELTA = 0.02


def params_signature(params: Any) -> Tuple[Any, ...]:
    """把 MusicalParams（或同字段对象）压成用于日志的完整签名。"""
    def _get(name: str, default: Any) -> Any:
        value = getattr(params, name, default)
        if value is None:
            return default
        return value

    return (
        str(_get("style", "")),
        int(round(float(_get("bpm", 0)))),
        round(float(_get("airiness", 0.0)), 2),
        round(float(_get("warmth", 0.0)), 2),
        round(float(_get("tension", 0.0)), 2),
        round(float(_get("density", 0.0)), 2),
    )


@dataclass
class ParamChange:
    """一次参数变化的结构化描述（分层 + 变化幅度）。"""

    old_params: Any
    new_params: Any
    old_signature: Tuple[Any, ...]
    new_signature: Tuple[Any, ...]
    old_structural: Tuple[str, int] = ("", 0)
    new_structural: Tuple[str, int] = ("", 0)
    old_expressive: Tuple[float, ...] = ()
    new_expressive: Tuple[float, ...] = ()
    structural_detail: str = ""          # 空串表示结构没变（style/bpm 都在容差内）
    expressive_delta: float = 0.0        # 相对「上次通知过的表情」的最大绝对差
    expressive_detail: Dict[str, float] = field(default_factory=dict)
    changed_fields: Tuple[str, ...] = ()

    # -- 派生视图 --------------------------------------------------------- #
    @property
    def structural_changed(self) -> bool:
        return bool(self.structural_detail)

    @property
    def expressive_only(self) -> bool:
        return not self.structural_detail

    def to_dict(self) -> Dict[str, Any]:
        return dict(
            structural=list(self.new_structural),
            expressive=[round(float(v), 3) for v in self.new_expressive],
            structural_detail=self.structural_detail,
            expressive_delta=round(float(self.expressive_delta), 3),
            expressive_detail=dict(self.expressive_detail),
            changed_fields=list(self.changed_fields),
        )

    def __bool__(self) -> bool:
        # 旧代码可能写 if watcher.poll_once(): ...，保持真值语义
        return True


class ParamWatcher:
    """后台线程：每 interval 秒采样一次参数，分类后交给 on_change 决定是否重建。

    参数
    ----
    params_provider:
        无参可调用，返回当前 MusicalParams。调用方需自行保证线程安全
        （例如在 serve.py 里用 ``with state.lock`` 读取）。
    on_change:
        ``on_change(params, old_signature, new_signature, change)``，在监听线程里同步执行。
        返回值约定：``True`` 表示确实开始重建（计数 rebuild_count），
        ``False`` 表示被闸门跳过（计数 skip_count）。
    interval:
        采样间隔（秒），默认 0.5。
    logger:
        日志函数，默认 print；测试可注入 list.append。
    notify_delta:
        表情变化小于此幅度且结构未变时静默（只更新内部基线），默认 0.02。
    """

    def __init__(
        self,
        params_provider: Callable[[], Any],
        on_change: Optional[Callable[..., Any]] = None,
        interval: float = 0.5,
        logger: Optional[Callable[[str], None]] = None,
        name: str = "jazzamb-param-watcher",
        notify_delta: float = DEFAULT_NOTIFY_DELTA,
    ) -> None:
        self.params_provider = params_provider
        self.on_change = on_change
        self.interval = max(0.05, float(interval))
        self.logger = logger or print
        self.name = name
        self.notify_delta = max(0.0, float(notify_delta))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

        # ---- 基线（结构 / 表情 / 上次通知过的表情分开存）----
        self.last_signature: Optional[Tuple[Any, ...]] = None
        self.last_params: Any = None
        self.last_structural: Optional[Tuple[str, int]] = None
        self.last_expressive: Optional[Tuple[float, ...]] = None
        self._notified_expressive: Optional[Tuple[float, ...]] = None

        # ---- 统计 ----
        self.change_count = 0
        self.rebuild_count = 0
        self.skip_count = 0
        self.last_error: Optional[str] = None
        self.last_change: Optional[ParamChange] = None
        self.history: list = []          # 最近 50 条 ParamChange.to_dict()
        self._wants_change_arg = True
        if on_change is not None:
            self._wants_change_arg = self._accepts_four_args(on_change)

    # ------------------------------------------------------------------ #
    @staticmethod
    def _accepts_four_args(fn: Callable[..., Any]) -> bool:
        """回调是否接受第 4 个位置参数（change）。"""
        try:
            params = list(inspect.signature(fn).parameters.values())
        except (TypeError, ValueError):
            return True
        if any(p.kind == p.VAR_POSITIONAL for p in params):
            return True
        positional = [
            p for p in params
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
        return len(positional) >= 4

    def _read(self) -> Any:
        return self.params_provider()

    def _reset_baseline(self, params: Any) -> None:
        with self._lock:
            self.last_signature = params_signature(params)
            self.last_params = params
            self.last_structural = structural_signature(params)
            self.last_expressive = expressive_signature(params)
            self._notified_expressive = expressive_signature(params)

    def start(self) -> "ParamWatcher":
        if self._thread is not None and self._thread.is_alive():
            return self
        initial = self._read()
        self._reset_baseline(initial)
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name=self.name, daemon=True)
        self._thread.start()
        self.logger(
            f"[serve] ParamWatcher 启动: interval={self.interval:.1f}s "
            f"structural={self.last_structural} expressive={self.last_expressive} "
            f"(表情变化不再触发整曲重建)"
        )
        return self

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------------------------------------------ #
    def classify(self, old_params: Any, new_params: Any) -> ParamChange:
        """把「旧参数 → 新参数」分类成结构变化 / 表情变化。"""
        old_struct = structural_signature(old_params)
        new_struct = structural_signature(new_params)
        old_expr = expressive_signature(old_params)
        new_expr = expressive_signature(new_params)
        notified = self._notified_expressive or old_expr
        changed = tuple(
            name for name in STRUCTURAL_FIELDS + EXPRESSIVE_FIELDS
            if getattr(old_params, name, None) != getattr(new_params, name, None)
        )
        return ParamChange(
            old_params=old_params,
            new_params=new_params,
            old_signature=params_signature(old_params),
            new_signature=params_signature(new_params),
            old_structural=old_struct,
            new_structural=new_struct,
            old_expressive=old_expr,
            new_expressive=new_expr,
            structural_detail=structural_diff(old_struct, new_struct),
            expressive_delta=expressive_delta(notified, new_expr),
            expressive_detail=expressive_deltas(old_expr, new_expr),
            changed_fields=changed,
        )

    def _invoke(self, change: ParamChange) -> Any:
        cb = self.on_change
        if cb is None:
            return None
        if self._wants_change_arg:
            return cb(change.new_params, change.old_signature, change.new_signature, change)
        return cb(change.new_params, change.old_signature, change.new_signature)

    # ------------------------------------------------------------------ #
    def poll_once(self) -> Optional[ParamChange]:
        """执行一次采样。

        返回 ``ParamChange``（检测到需要关注的变化）或 ``None``（无变化 / 抖动被静默）。
        """
        params = self._read()
        signature = params_signature(params)
        with self._lock:
            old_signature = self.last_signature
            old_params = self.last_params
            if signature == old_signature:
                return None
            change = self.classify(old_params, params) if old_params is not None else None
            silent = (
                change is not None
                and not change.structural_detail
                and change.expressive_delta < self.notify_delta
            )
            self.last_signature = signature
            self.last_params = params
            self.last_structural = structural_signature(params)
            self.last_expressive = expressive_signature(params)
            if change is None or silent:
                return None
            self._notified_expressive = expressive_signature(params)
            self.change_count += 1
            self.last_change = change
            self.history.append(change.to_dict())
            del self.history[:-50]

        try:
            accepted = self._invoke(change)
            self.last_error = None
            if accepted is True:
                self.rebuild_count += 1
            elif accepted is False:
                self.skip_count += 1
        except Exception as exc:  # 单次重建失败不杀死监听线程
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.logger(
                f"[serve] ParamWatcher 重建失败: {self.last_error}\n"
                f"{traceback.format_exc()}"
            )
        return change

    def _run(self) -> None:
        while not self._stop_event.wait(self.interval):
            try:
                self.poll_once()
            except Exception as exc:  # 参数读取异常也不退出
                self.last_error = f"{type(exc).__name__}: {exc}"
                self.logger(f"[serve] ParamWatcher 采样异常: {self.last_error}")


__all__ = [
    "ParamWatcher",
    "ParamChange",
    "params_signature",
    "SIGNATURE_FIELDS",
    "STRUCTURAL_FIELDS",
    "EXPRESSIVE_FIELDS",
    "split_signature",
]
