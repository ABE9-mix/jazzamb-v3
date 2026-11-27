# -*- coding: utf-8 -*-
"""WebUI 参数监听器（ParamWatcher）。

背景
----
serve.py 的整曲（ArrangementPlan / stems / StemRack）只在进程启动时构建一次；
WebUI 的 /api/mood 只修改 web.app.state.mood。没有监听器时，UI 上切换
style / mood 后，实际播放的 plan、rack 音色与段落不会跟着变化。

ParamWatcher 以固定间隔读取「当前 MusicalParams」，计算稳定签名：
    (style, bpm, airiness, warmth, tension, density)
（浮点值 round 到 2 位，避免浮点尾差导致无意义重建）。

签名变化时调用 on_change(new_params, old_signature, new_signature)，
由 serve.py 在回调里重建整曲并一次性替换 rack.channels。

本模块只负责检测与调度，不依赖 Flask / sounddevice，便于单测。
"""
from __future__ import annotations

import threading
import time
import traceback
from typing import Any, Callable, Optional, Tuple

SIGNATURE_FIELDS = ("style", "bpm", "airiness", "warmth", "tension", "density")


def params_signature(params: Any) -> Tuple[Any, ...]:
    """把 MusicalParams（或同字段对象）压成用于比较的签名。"""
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


class ParamWatcher:
    """后台线程：每 interval 秒采样一次参数，签名变化时触发重建回调。

    参数
    ----
    params_provider:
        无参可调用，返回当前 MusicalParams。调用方需自行保证线程安全
        （例如在 serve.py 里用 ``with state.lock`` 读取）。
    on_change:
        ``on_change(params, old_signature, new_signature)``，在监听线程里同步执行。
        重建耗时较长时，监听线程会阻塞到重建结束；这是有意的串行化，避免叠加重建。
    interval:
        采样间隔（秒），默认 0.5。
    logger:
        日志函数，默认 print；测试可注入 list.append。
    """

    def __init__(
        self,
        params_provider: Callable[[], Any],
        on_change: Callable[[Any, Tuple[Any, ...], Tuple[Any, ...]], None],
        interval: float = 0.5,
        logger: Optional[Callable[[str], None]] = None,
        name: str = "jazzamb-param-watcher",
    ) -> None:
        self.params_provider = params_provider
        self.on_change = on_change
        self.interval = max(0.05, float(interval))
        self.logger = logger or print
        self.name = name
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self.last_signature: Optional[Tuple[Any, ...]] = None
        self.rebuild_count = 0
        self.last_error: Optional[str] = None

    # ------------------------------------------------------------------ #
    def _read(self) -> Any:
        return self.params_provider()

    def start(self) -> "ParamWatcher":
        if self._thread is not None and self._thread.is_alive():
            return self
        initial = self._read()
        self.last_signature = params_signature(initial)
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name=self.name, daemon=True)
        self._thread.start()
        self.logger(
            f"[serve] ParamWatcher 启动: interval={self.interval:.1f}s "
            f"signature={self.last_signature}"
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
    def poll_once(self) -> bool:
        """执行一次采样；返回是否检测到参数变化（供测试/手动驱动）。"""
        params = self._read()
        signature = params_signature(params)
        with self._lock:
            old = self.last_signature
            if signature == old:
                return False
            self.last_signature = signature
        self.rebuild_count += 1
        try:
            self.on_change(params, old, signature)
            self.last_error = None
        except Exception as exc:  # 单次重建失败不杀死监听线程
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.logger(
                f"[serve] ParamWatcher 重建失败: {self.last_error}\n"
                f"{traceback.format_exc()}"
            )
        return True

    def _run(self) -> None:
        while not self._stop_event.wait(self.interval):
            try:
                self.poll_once()
            except Exception as exc:  # 参数读取异常也不退出
                self.last_error = f"{type(exc).__name__}: {exc}"
                self.logger(f"[serve] ParamWatcher 采样异常: {self.last_error}")


__all__ = ["ParamWatcher", "params_signature", "SIGNATURE_FIELDS"]
