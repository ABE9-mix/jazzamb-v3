# -*- coding: utf-8 -*-
"""JazzAmbient v3 —— Material 3 调试台后端（Agent-WebUI / Gate 3）。

职责
----
1. 提供四面板调试台所需的全部 HTTP API；
2. 优先调用真实引擎（jazzamb.mood.mapper.map_mood / jazzamb.core.deck.DeckEngine），
   模块缺失或调用异常时自动降级到内存状态，保证 UI 可运行、接口可测；
3. 维护 MoodState（情绪 + 环境遥测）、参数平滑滤波与“下一小节生效”的调试时钟；
4. 状态持久化到 web/.runtime/state.json（可用环境变量 JAZZAMB_STATE_FILE 覆盖目录）。

说明：本文件只属于 Agent-WebUI 的 web/ 目录，不修改 jazzamb 包内任何实现。
"""
from __future__ import annotations

import copy
import json
import math
import os
import sys
import threading
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import Flask, jsonify, render_template, request

# ---------------------------------------------------------------------------
# 路径与契约导入
# ---------------------------------------------------------------------------
WEB_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = WEB_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from jazzamb.contracts import MoodState, MusicalParams  # noqa: E402

APP_VERSION = "3.0.0"
PORT = int(os.environ.get("JAZZAMB_WEB_PORT", "5400"))
STATE_FILE = Path(
    os.environ.get("JAZZAMB_STATE_FILE", str(WEB_DIR / ".runtime" / "state.json"))
)

# 参数平滑系数：每次状态更新向目标值靠拢的比例。
SMOOTHING_ALPHA = 0.55

PARAM_FLOAT_FIELDS = ("swing", "density", "airiness", "warmth", "tension")
PARAM_INT_FIELDS = ("bpm", "bars_per_segment")

# 情绪预设：点击 mood chip 时同步带出的一组主观参数。
MOOD_PRESETS: Dict[str, Dict[str, float]] = {
    "chill": {"energy": 0.30, "airiness": 0.62, "warmth": 0.55, "tension": 0.25},
    "warm": {"energy": 0.42, "airiness": 0.48, "warmth": 0.78, "tension": 0.30},
    "bright": {"energy": 0.65, "airiness": 0.45, "warmth": 0.50, "tension": 0.35},
    "focused": {"energy": 0.55, "airiness": 0.30, "warmth": 0.45, "tension": 0.40},
    "air": {"energy": 0.25, "airiness": 0.85, "warmth": 0.40, "tension": 0.22},
}

# 房间场景预设：lux / 色温 / 室温 / 有人 / 时段。
SENSOR_PRESETS: Dict[str, Dict[str, Any]] = {
    "morning": {"lux": 120.0, "color_temp_kelvin": 3800.0, "temperature": 20.5,
                "occupancy": True, "time_of_day": "morning"},
    "day": {"lux": 800.0, "color_temp_kelvin": 5600.0, "temperature": 23.0,
            "occupancy": True, "time_of_day": "day"},
    "evening": {"lux": 90.0, "color_temp_kelvin": 3000.0, "temperature": 22.0,
                "occupancy": True, "time_of_day": "evening"},
    "night": {"lux": 4.0, "color_temp_kelvin": 2600.0, "temperature": 21.0,
              "occupancy": True, "time_of_day": "night"},
    "empty": {"lux": 12.0, "color_temp_kelvin": 4000.0, "temperature": 21.5,
              "occupancy": False, "time_of_day": "night"},
}


# ---------------------------------------------------------------------------
# 真实引擎适配（缺失时降级）
# ---------------------------------------------------------------------------
try:  # 真实映射层
    from jazzamb.mood.mapper import map_mood as _real_map_mood  # type: ignore
    MAPPER_IMPORT_ERROR: Optional[str] = None
except Exception as exc:  # pragma: no cover - 取决于其它 Agent 的实现进度
    _real_map_mood = None
    MAPPER_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_bool(value: Any) -> bool:
    """兼容 HA/JSON 里的 true / "on" / "off" / 0 / 1。"""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "on", "yes", "occupied", "detected", "home")
    return bool(value)


def _params_to_dict(params: Any) -> Dict[str, Any]:
    """把 MusicalParams / dict / 任意对象统一成可 JSON 的参数字典。"""
    if params is None:
        return {}
    if isinstance(params, dict):
        raw = dict(params)
    elif hasattr(params, "__dict__"):
        raw = dict(vars(params))
    else:
        return {}
    out: Dict[str, Any] = {}
    if "style" in raw:
        out["style"] = str(raw["style"])
    for key in PARAM_INT_FIELDS:
        if key in raw:
            try:
                out[key] = int(round(float(raw[key])))
            except (TypeError, ValueError):
                pass
    for key in PARAM_FLOAT_FIELDS:
        if key in raw:
            out[key] = round(_clamp(_safe_float(raw[key], 0.0)), 4)
    return out


def _fallback_map_mood(mood: MoodState) -> MusicalParams:
    """内存降级映射：把情绪 + 环境遥测映射成可感知差异的音乐参数。

    与真实 mapper 的接口完全一致；只有 jazzamb.mood.mapper 缺失/异常时使用。
    """
    # 光照强度（对数压缩）与时段共同决定“明亮度”
    lux_factor = _clamp(math.log10(1.0 + max(0.0, mood.lux)) / 3.2)
    time_factor = {"morning": 0.55, "day": 1.0, "evening": 0.62, "night": 0.18}.get(
        (mood.time_of_day or "day").lower(), 0.75
    )
    light = _clamp(0.60 * lux_factor + 0.40 * time_factor)
    occupancy = 1.0 if mood.occupancy else 0.55

    energy = _clamp(mood.energy * (0.50 + 0.50 * light) * occupancy)
    airiness = _clamp(mood.airiness + (1.0 - light) * 0.35 + (0.15 if not mood.occupancy else 0.0))
    warmth = _clamp(mood.warmth + (0.15 if mood.color_temp_kelvin < 3300 else 0.0)
                    + (0.05 if light < 0.40 else -0.03))
    tension = _clamp(mood.tension + (0.12 if light < 0.35 else 0.0))

    if mood.style == "us_swing":
        bpm = int(round(130 + 15 * energy))
        swing = 0.66
    else:
        bpm = int(round(104 + 20 * energy))
        swing = 0.0
    density = _clamp(0.18 + 0.68 * energy + 0.12 * (1.0 - airiness))

    return MusicalParams(
        style=mood.style,
        bpm=max(60, min(180, bpm)),
        swing=round(swing, 3),
        density=round(density, 3),
        airiness=round(airiness, 3),
        warmth=round(warmth, 3),
        tension=round(tension, 3),
        bars_per_segment=8,
    )


class DeckEngineBridge:
    """DeckEngine 的可选桥接器。

    真实模块存在时，在首次启动 Deck 时尝试构造并把控制命令转发过去；
    任何构造/调用失败都不影响 Web 调试台自身的本地模拟状态（UI 仍可测）。
    """

    def __init__(self) -> None:
        self.engine: Any = None
        self.mode = "fallback"
        self.import_ok = False
        self.error: Optional[str] = None
        self.last_error: Optional[str] = None
        try:
            from jazzamb.core.deck import DeckEngine  # type: ignore
            self._deck_class = DeckEngine
            self.import_ok = True
            self.mode = "ready"
        except Exception as exc:  # pragma: no cover
            self._deck_class = None
            self.import_ok = False
            self.error = f"{type(exc).__name__}: {exc}"

    def ensure(self) -> None:
        if self.engine is not None or not self.import_ok or self._deck_class is None:
            return
        attempts = [
            lambda: self._deck_class(),
            lambda: self._deck_class(sample_rate=48000),
            lambda: self._deck_class(48000),
        ]
        for make in attempts:
            try:
                self.engine = make()
                self.mode = "real"
                self.error = None
                return
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
        self.mode = "fallback"

    def call(self, names: List[str], *args: Any, **kwargs: Any) -> Any:
        if self.engine is None:
            return None
        for name in names:
            fn = getattr(self.engine, name, None)
            if callable(fn):
                try:
                    return fn(*args, **kwargs)
                except TypeError:
                    # 部分实现使用 dict 作为唯一入参
                    try:
                        return fn(kwargs or (args[0] if args else {}))
                    except Exception as exc:  # pragma: no cover
                        self.last_error = f"{name}: {type(exc).__name__}: {exc}"
                except Exception as exc:  # pragma: no cover
                    self.last_error = f"{name}: {type(exc).__name__}: {exc}"
        return None

    def status(self) -> Dict[str, Any]:
        mode = self.mode
        if self.import_ok and self.engine is None:
            mode = "ready"
        raw = None
        if self.engine is not None:
            try:
                candidate = self.call(["status"])
                if isinstance(candidate, dict):
                    raw = candidate
            except Exception:
                raw = None
        return {
            "mode": mode,
            "import_ok": self.import_ok,
            "connected": self.engine is not None,
            "error": self.last_error or self.error,
            "raw": raw,
        }


# ---------------------------------------------------------------------------
# 调试台状态机
# ---------------------------------------------------------------------------
class DebugState:
    """线程安全的调试台状态。所有 UI 控件最终都落在这里。"""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.mood = MoodState()
        self.params: Dict[str, Any] = _params_to_dict(_fallback_map_mood(self.mood))
        self.target_params: Dict[str, Any] = dict(self.params)
        self.pending_params: Optional[Dict[str, Any]] = None
        self.smoothing_updates = 0
        self.last_smoothing_at: Optional[float] = None

        # 双 Deck / 通道状态
        self.running = False
        self.active_deck = "A"
        self.crossfader = 0.0
        self.crossfader_mode = "auto"          # auto | manual
        self.rhythm_on = True
        self.lead_on = True
        self.rhythm_gain = 0.85
        self.lead_gain = 0.75
        self.deck_positions: Dict[str, float] = {"A": 0.0, "B": 0.0}
        self._frozen_positions: Dict[str, float] = {"A": 0.0, "B": 0.0}
        self._deck_loaded = False
        self.deck_start_count = 0
        self.deck_stop_count = 0
        self.stems_pending = False
        self.stems_pending_fields: List[str] = []
        self.stems_revision = 0
        self.stems_updated_at: Optional[float] = None
        self.switch_pending: Optional[str] = None
        # serve.py 可注入真实音频控制：{"start": fn, "stop": fn, "crossfader": fn, "stems": fn, "next": fn}
        self.deck_control: Dict[str, Any] = {}
        self.deck_control_error: Optional[str] = None
        self._last_tick = time.monotonic()
        self._bar_started = time.monotonic()
        self._bar_count = 0

        self.logs: deque = deque(maxlen=500)
        self.deck_bridge = DeckEngineBridge()
        self.mapper_mode = "real" if _real_map_mood is not None else "fallback"
        self.mapper_error = MAPPER_IMPORT_ERROR
        self.started_at = time.time()

        self._load_state()
        # 初始化后先算出目标参数（真实 mapper 可能已存在）
        with self.lock:
            self.target_params = self._compute_target_params()
            self.params = dict(self.target_params)
            self.pending_params = None
        self._log("boot", "JazzAmbient 调试台后端已就绪", {
            "mapper": self.mapper_mode,
            "deck_import_ok": self.deck_bridge.import_ok,
        })

        self._stop_event = threading.Event()
        self._ticker = threading.Thread(target=self._ticker_loop, name="jazzamb-bar-clock", daemon=True)
        self._ticker.start()

    # ---------------- 参数映射与平滑 ----------------
    def _compute_target_params(self) -> Dict[str, Any]:
        if _real_map_mood is not None:
            try:
                parsed: Dict[str, Any] = {}
                # 真实 mapper 可能带“风格防抖”（需连续出现 2 次才切换）。
                # 调试台里的风格 chip 是明确的用户点击，不属于传感器抖动，
                # 因此重复调用直到 mapper 提交用户选择的风格（最多 5 次）。
                for _ in range(5):
                    mapped = _real_map_mood(copy.deepcopy(self.mood))
                    parsed = _params_to_dict(mapped)
                    if parsed.get("style") == self.mood.style:
                        break
                if parsed:
                    self.mapper_mode = "real"
                    self.mapper_error = None
                    if parsed.get("style") != self.mood.style:
                        # 极端情况下（第三方 mapper 防抖策略更长）以显式 UI 选择为准
                        parsed["style"] = self.mood.style
                    return parsed
            except Exception as exc:  # pragma: no cover - 真实模块异常时降级
                self.mapper_mode = "fallback"
                self.mapper_error = f"{type(exc).__name__}: {exc}"
        return _params_to_dict(_fallback_map_mood(self.mood))

    def _smooth_params(self, base: Dict[str, Any], target: Dict[str, Any]) -> Dict[str, Any]:
        """对数值参数做一阶低通（EMA），风格/小节数直接采用目标值。"""
        out: Dict[str, Any] = dict(base)
        if "style" in target:
            out["style"] = target["style"]
        if "bars_per_segment" in target:
            out["bars_per_segment"] = int(target["bars_per_segment"])
        for key in PARAM_FLOAT_FIELDS:
            if key in target:
                b = _safe_float(base.get(key, target[key]), target[key])
                out[key] = round(b + (float(target[key]) - b) * SMOOTHING_ALPHA, 4)
        if "bpm" in target:
            b = _safe_float(base.get("bpm", target["bpm"]), target["bpm"])
            out["bpm"] = int(round(b + (float(target["bpm"]) - b) * SMOOTHING_ALPHA))
        return out

    def _stage_params(self) -> Dict[str, Any]:
        """重新映射，并把平滑后的结果放到 pending（等下一小节应用）。"""
        self.target_params = self._compute_target_params()
        base = self.pending_params if self.pending_params is not None else self.params
        self.pending_params = self._smooth_params(base, self.target_params)
        self.smoothing_updates += 1
        self.last_smoothing_at = time.time()
        return self.pending_params

    def _bar_seconds(self) -> float:
        bpm = _safe_float(self.params.get("bpm", 112), 112.0)
        return max(0.8, 4.0 * 60.0 / max(40.0, bpm))

    def _next_bar_in(self) -> float:
        now = time.monotonic()
        remain = self._bar_seconds() - (now - self._bar_started)
        return round(max(0.0, remain), 3)

    def _on_bar_boundary(self) -> None:
        if self.pending_params is not None:
            before = dict(self.params)
            self.params = self.pending_params
            self.pending_params = None
            changed = {k: [before.get(k), self.params.get(k)] for k in self.params
                       if before.get(k) != self.params.get(k)}
            self._log("bar_apply", "参数已在下一小节边界生效", {"changed": changed, "params": dict(self.params)})
        if self.switch_pending is not None:
            target = self.switch_pending
            self.switch_pending = None
            self.active_deck = target
            self.crossfader_mode = "auto"
            self.crossfader = 0.0 if target == "A" else 1.0
            self._log("deck_cut", f"小节边界切入 Deck {target}", {
                "active": target,
                "crossfader": self.crossfader,
                "crossfader_mode": self.crossfader_mode,
            })

    def _tick(self) -> None:
        """推进 Deck 播放位置与小节时钟（调用方需持有锁）。"""
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now
        duration = self._deck_duration()
        if self.running:
            for key in ("A", "B"):
                self.deck_positions[key] = (self.deck_positions[key] + dt) % duration
        while now - self._bar_started >= self._bar_seconds():
            self._bar_started += self._bar_seconds()
            self._bar_count += 1
            self._on_bar_boundary()

    def _ticker_loop(self) -> None:
        while not self._stop_event.wait(0.1):
            with self.lock:
                try:
                    self._tick()
                except Exception:  # pragma: no cover - 调试台不应因时钟异常退出
                    pass

    def _deck_duration(self) -> float:
        bpm = _safe_float(self.params.get("bpm", 112), 112.0)
        bars = int(self.params.get("bars_per_segment", 8) or 8)
        return max(1.0, bars * 4.0 * 60.0 / max(40.0, bpm))

    # ---------------- 日志 ----------------
    def _log(self, event: str, message: str, data: Optional[Dict[str, Any]] = None) -> None:
        entry: Dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "epoch": round(time.time(), 3),
            "event": event,
            "message": message,
        }
        if data:
            entry["data"] = data
        self.logs.appendleft(entry)

    # ---------------- 持久化 ----------------
    def _load_state(self) -> None:
        try:
            if not STATE_FILE.exists():
                return
            raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            mood_raw = raw.get("mood") or {}
            for key in ("style", "mood", "time_of_day"):
                if key in mood_raw:
                    setattr(self.mood, key, str(mood_raw[key]))
            for key in ("energy", "airiness", "warmth", "tension", "lux",
                        "color_temp_kelvin", "temperature"):
                if key in mood_raw:
                    setattr(self.mood, key, float(mood_raw[key]))
            if "occupancy" in mood_raw:
                self.mood.occupancy = bool(mood_raw["occupancy"])
            deck = raw.get("deck") or {}
            self.crossfader = _clamp(_safe_float(deck.get("crossfader", self.crossfader), self.crossfader))
            mode = str(deck.get("crossfader_mode", self.crossfader_mode))
            self.crossfader_mode = mode if mode in ("auto", "manual") else "auto"
            self.rhythm_on = _safe_bool(deck.get("rhythm_on", self.rhythm_on))
            self.lead_on = _safe_bool(deck.get("lead_on", self.lead_on))
            self.rhythm_gain = _clamp(_safe_float(deck.get("rhythm_gain", self.rhythm_gain), self.rhythm_gain))
            self.lead_gain = _clamp(_safe_float(deck.get("lead_gain", self.lead_gain), self.lead_gain))
            self.active_deck = "B" if str(deck.get("active", "A")) == "B" else "A"
        except Exception:
            # 损坏的持久化文件不应阻止调试台启动
            pass

    def _save_state(self) -> None:
        try:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "mood": asdict(self.mood),
                "deck": {
                    "crossfader": self.crossfader,
                    "crossfader_mode": self.crossfader_mode,
                    "rhythm_on": self.rhythm_on,
                    "lead_on": self.lead_on,
                    "rhythm_gain": self.rhythm_gain,
                    "lead_gain": self.lead_gain,
                    "active": self.active_deck,
                },
                "params": self.params,
                "saved_at": round(time.time(), 3),
            }
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(str(tmp), str(STATE_FILE))
        except Exception:
            pass

    # ---------------- 状态快照 ----------------
    def _deck_control(self, action: str, **kwargs: Any) -> Any:
        """执行可选的真实音频控制钩子；未注入时返回 None。

        serve.py 可以把真实 DeckEngine 的启停/重建挂到这里，Web 层只负责
        状态机与 UI 回显，避免直接重复操作真实音频对象。
        """
        fn = (self.deck_control or {}).get(action)
        if not callable(fn):
            return None
        try:
            return fn(**kwargs)
        except TypeError:
            try:
                return fn(kwargs)
            except Exception as exc:  # pragma: no cover
                self.deck_control_error = f"{action}: {type(exc).__name__}: {exc}"
                return None
        except Exception as exc:  # pragma: no cover
            self.deck_control_error = f"{action}: {type(exc).__name__}: {exc}"
            return None

    def _decorate_deck_payload(self, deck: Any) -> Dict[str, Any]:
        """统一正常化 Deck 快照：自动 Crossfader、停止冻结、stems 提示。"""
        if not isinstance(deck, dict):
            deck = {}
        deck = dict(deck)
        active = str(deck.get("active") or self.active_deck)
        if active not in ("A", "B"):
            active = self.active_deck
        fading = bool(deck.get("fading", False))
        mode = str(deck.get("crossfader_mode") or self.crossfader_mode)
        if mode not in ("auto", "manual"):
            mode = "auto"

        if fading:
            card_a = deck.get("A") if isinstance(deck.get("A"), dict) else {}
            card_b = deck.get("B") if isinstance(deck.get("B"), dict) else {}
            ga = _safe_float(card_a.get("gain", 0.0), 0.0)
            gb = _safe_float(card_b.get("gain", 0.0), 0.0)
            if ga + gb > 1e-6:
                xf = gb / (ga + gb)
            else:
                xf = _clamp(_safe_float(deck.get("crossfader", 0.5), 0.5))
            crossfader_mode = "auto"
        else:
            xf = _clamp(_safe_float(deck.get("crossfader", self.crossfader), self.crossfader))
            if mode == "auto" or deck.get("auto") is True:
                xf = 0.0 if active == "A" else 1.0
            crossfader_mode = "auto" if (mode == "auto" or deck.get("auto") is True) else "manual"

        deck["active"] = active
        deck["fading"] = fading
        deck["crossfader"] = round(xf, 3)
        deck["crossfader_mode"] = crossfader_mode
        deck["stems_pending"] = bool(deck.get("stems_pending", self.stems_pending))
        fields = deck.get("stems_pending_fields", self.stems_pending_fields)
        deck["stems_pending_fields"] = list(fields) if isinstance(fields, (list, tuple, set)) else []
        deck["stems_revision"] = int(deck.get("stems_revision", self.stems_revision) or 0)
        if not deck.get("next_switch") and self.switch_pending:
            deck["next_switch"] = {
                "target": self.switch_pending,
                "in_sec": self._next_bar_in(),
            }

        engine = deck.get("engine")
        if not isinstance(engine, dict):
            engine = self.deck_bridge.status()
        deck["engine"] = engine

        if not self.running:
            # 停止状态：冻结在上次停止时的位置，绝不再跟随引擎/本地时钟推进。
            deck["running"] = False
            for name in ("A", "B"):
                card = dict(deck.get(name) or {})
                card["pos_sec"] = round(float(self._frozen_positions.get(name, self.deck_positions.get(name, 0.0))), 2)
                card["gain"] = 0.0
                card["frozen"] = True
                card.setdefault("loaded", bool(self._deck_loaded))
                deck[name] = card
        else:
            deck["running"] = bool(deck.get("running", True))
            for name in ("A", "B"):
                card = dict(deck.get(name) or {})
                card["frozen"] = False
                deck[name] = card

        # 同步调试台内部状态，保证后续 /api/deck/next 与按钮判断使用真实 active。
        self.active_deck = active
        if crossfader_mode == "auto" and not fading:
            self.crossfader = xf
        return deck

    def _deck_card(self, name: str) -> Dict[str, Any]:
        duration = self._deck_duration()
        if self.running:
            pos = self.deck_positions[name]
        else:
            pos = self._frozen_positions.get(name, self.deck_positions[name])
        if self.running:
            gain = math.cos(self.crossfader * math.pi / 2) if name == "A" else math.sin(self.crossfader * math.pi / 2)
        else:
            gain = 0.0
        return {
            "name": name,
            "loaded": bool(self._deck_loaded),
            "meta": {
                "source": self.params.get("style", "jp_club_jazz"),
                "bpm": int(self.params.get("bpm", 112)),
                "bars": int(self.params.get("bars_per_segment", 8)),
            },
            "pos_sec": round(float(pos), 2),
            "duration": round(duration, 2),
            "gain": round(float(gain), 3),
            "frozen": not self.running,
        }

    def deck_payload(self) -> Dict[str, Any]:
        crossfader = self.crossfader
        if self.crossfader_mode == "auto":
            crossfader = 0.0 if self.active_deck == "A" else 1.0
        return {
            "running": self.running,
            "active": self.active_deck,
            "fading": False,
            "crossfader_mode": self.crossfader_mode,
            "crossfader": round(crossfader, 3),
            "rhythm_on": self.rhythm_on,
            "lead_on": self.lead_on,
            "rhythm_gain": round(self.rhythm_gain, 3),
            "lead_gain": round(self.lead_gain, 3),
            "stems_pending": self.stems_pending,
            "stems_pending_fields": list(self.stems_pending_fields),
            "stems_revision": self.stems_revision,
            "A": self._deck_card("A"),
            "B": self._deck_card("B"),
            "next_switch": (
                {"target": self.switch_pending, "in_sec": self._next_bar_in()}
                if self.switch_pending else None
            ),
            "engine": self.deck_bridge.status(),
        }

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            self._tick()
            sensors = {
                "lux": round(float(self.mood.lux), 1),
                "color_temp_kelvin": round(float(self.mood.color_temp_kelvin), 1),
                "temperature": round(float(self.mood.temperature), 1),
                "occupancy": bool(self.mood.occupancy),
                "time_of_day": self.mood.time_of_day,
            }
            deck = self._decorate_deck_payload(self.deck_payload())
            payload = {
                "ok": True,
                "app": "jazzamb-webui",
                "version": APP_VERSION,
                "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "uptime_sec": round(time.time() - self.started_at, 1),
                "running": self.running,
                "style": self.mood.style,
                "mood": self.mood.mood,
                "energy": round(float(self.mood.energy), 3),
                "airiness": round(float(self.mood.airiness), 3),
                "warmth": round(float(self.mood.warmth), 3),
                "tension": round(float(self.mood.tension), 3),
                "mood_state": asdict(self.mood),
                "params": dict(self.params),
                "mapped": dict(self.params),
                "target_params": dict(self.target_params),
                "pending_params": dict(self.pending_params) if self.pending_params is not None else None,
                "smoothing": {
                    "alpha": SMOOTHING_ALPHA,
                    "updates": self.smoothing_updates,
                    "last_update": self.last_smoothing_at,
                },
                "bar": {
                    "bpm": int(self.params.get("bpm", 112)),
                    "bar_seconds": round(self._bar_seconds(), 3),
                    "next_bar_in_sec": self._next_bar_in(),
                    "boundary_count": self._bar_count,
                },
                "sensors": sensors,
                "deck": deck,
                # 兼容原型页面的顶层字段
                "active": deck["active"],
                "crossfader": deck["crossfader"],
                "crossfader_mode": deck.get("crossfader_mode", "auto"),
                "fading": deck.get("fading", False),
                "stems_pending": deck.get("stems_pending", False),
                "stems_pending_fields": deck.get("stems_pending_fields", []),
                "A": deck["A"],
                "B": deck["B"],
                "rhythm_on": deck["rhythm_on"],
                "lead_on": deck["lead_on"],
                "rhythm_gain": deck["rhythm_gain"],
                "lead_gain": deck["lead_gain"],
                "engine": {
                    "mapper": self.mapper_mode,
                    "mapper_error": self.mapper_error,
                    "deck": deck["engine"].get("mode", "fallback"),
                    "deck_import_ok": deck["engine"].get("import_ok", False),
                    "deck_error": deck["engine"].get("error"),
                },
                "logs": list(self.logs)[:3],
            }
            return payload

    # ---------------- 修改入口 ----------------
    def apply_mood(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """应用 /api/mood 请求。返回包含状态变化的响应。"""
        with self.lock:
            changed: Dict[str, Any] = {}
            mood_name = payload.get("mood")
            # 只点 mood 预设（不带数值）时，带出预设的四个主观参数
            if isinstance(mood_name, str) and mood_name in MOOD_PRESETS and not any(
                key in payload for key in ("energy", "airiness", "warmth", "tension")
            ):
                for key, value in MOOD_PRESETS[mood_name].items():
                    setattr(self.mood, key, value)
                    changed[key] = value
            if "style" in payload and payload["style"] in ("jp_club_jazz", "us_swing", "bossa_lounge", "modal_nocturne", "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz"):
                self.mood.style = str(payload["style"])
                changed["style"] = self.mood.style
            if isinstance(mood_name, str) and mood_name:
                self.mood.mood = mood_name
                changed["mood"] = mood_name
            for key in ("energy", "airiness", "warmth", "tension"):
                if key in payload:
                    value = _clamp(_safe_float(payload[key], getattr(self.mood, key)))
                    setattr(self.mood, key, value)
                    changed[key] = round(value, 3)
            pending = self._stage_params()
            self._log("mood_update", "情绪/风格参数已更新", {
                "changed": changed,
                "target": dict(self.target_params),
                "pending": dict(pending),
            })
            self._save_state()
            snap = self.snapshot()
            snap["changed"] = changed
            snap["pending_params"] = dict(self.pending_params) if self.pending_params else None
            return snap

    def apply_sensors(self, payload: Dict[str, Any], source: str = "simulator") -> Dict[str, Any]:
        with self.lock:
            preset = payload.get("preset")
            values: Dict[str, Any] = {}
            if isinstance(preset, str) and preset in SENSOR_PRESETS:
                values.update(SENSOR_PRESETS[preset])
            # 本地模拟器允许显式覆盖任意传感器字段
            mapping = {
                "lux": ("lux", float),
                "color_temp_kelvin": ("color_temp_kelvin", float),
                "temperature": ("temperature", float),
                "occupancy": ("occupancy", _safe_bool),
                "time_of_day": ("time_of_day", str),
            }
            for key, (attr, caster) in mapping.items():
                if key in payload:
                    try:
                        values[attr] = caster(payload[key])
                    except (TypeError, ValueError):
                        continue
            changed: Dict[str, Any] = {}
            for key, value in values.items():
                if key == "occupancy":
                    value = _safe_bool(value)
                if key == "time_of_day":
                    value = str(value)
                if key in ("lux", "color_temp_kelvin", "temperature"):
                    value = float(value)
                if getattr(self.mood, key) != value:
                    setattr(self.mood, key, value)
                    changed[key] = value
            pending = self._stage_params()
            self._log(source, "环境遥测已更新", {
                "preset": preset,
                "changed": changed,
                "sensors": self.snapshot()["sensors"],
                "pending": dict(pending),
            })
            self._save_state()
            snap = self.snapshot()
            snap["changed"] = changed
            return snap

    def start_deck(self) -> Dict[str, Any]:
        with self.lock:
            if self.running:
                # 幂等：重复点击启动不重复打开真实声卡，只回显当前状态。
                return self.snapshot()
            self.deck_bridge.ensure()
            self.running = True
            self._deck_loaded = True
            self.deck_start_count += 1
            self._last_tick = time.monotonic()
            self._bar_started = time.monotonic()
            if self.crossfader_mode == "auto":
                self.crossfader = 0.0 if self.active_deck == "A" else 1.0
            self._log("deck_start", "双 Deck 已启动", {
                "start_count": self.deck_start_count,
                "active": self.active_deck,
                "crossfader_mode": self.crossfader_mode,
                "engine": self.deck_bridge.status(),
            })
            if callable((self.deck_control or {}).get("start")):
                self._deck_control("start")
            else:
                self.deck_bridge.call(["start", "start_decks", "run", "play"])
            self._save_state()
            return self.snapshot()

    def stop_deck(self) -> Dict[str, Any]:
        with self.lock:
            if self.running:
                # 先抓取停止瞬间的位置，之后 UI 只读这个冻结位置，绝不继续跟随引擎。
                try:
                    current = self.deck_payload()
                except Exception:
                    current = {}
                if isinstance(current, dict):
                    if current.get("A", {}).get("loaded") or current.get("B", {}).get("loaded"):
                        self._deck_loaded = True
                    for name in ("A", "B"):
                        card = current.get(name) if isinstance(current.get(name), dict) else {}
                        self._frozen_positions[name] = round(
                            _safe_float(card.get("pos_sec", self.deck_positions.get(name, 0.0)),
                                        self.deck_positions.get(name, 0.0)), 3)
                else:
                    self._frozen_positions = {name: round(self.deck_positions.get(name, 0.0), 3)
                                              for name in ("A", "B")}
                self.running = False
                self.switch_pending = None
                self.deck_stop_count += 1
                self._last_tick = time.monotonic()
                self._bar_started = time.monotonic()
                self._log("deck_stop", "双 Deck 已停止（位置已冻结）", {
                    "stop_count": self.deck_stop_count,
                    "frozen_positions": dict(self._frozen_positions),
                })
                if callable((self.deck_control or {}).get("stop")):
                    self._deck_control("stop")
                else:
                    self.deck_bridge.call(["cancel_pending_switch"])
                    self.deck_bridge.call(["stop", "shutdown", "close"])
            self._save_state()
            return self.snapshot()

    def set_crossfader(self, value: float) -> Dict[str, Any]:
        with self.lock:
            self.crossfader = _clamp(value)
            self.crossfader_mode = "manual"
            self.active_deck = "A" if self.crossfader < 0.5 else "B"
            if callable((self.deck_control or {}).get("crossfader")):
                self._deck_control("crossfader", value=self.crossfader)
            else:
                self.deck_bridge.call(["set_crossfader", "set_crossfader_value", "crossfade"], value=self.crossfader)
            self._log("crossfader", "Crossfader 已更新（手动模式）", {
                "value": round(self.crossfader, 3),
                "active": self.active_deck,
                "mode": self.crossfader_mode,
            })
            self._save_state()
            return self.snapshot()

    def clear_stems_pending(self) -> Dict[str, Any]:
        """由真实音频侧在空闲 Deck 重建完成后调用，清除“下一段生效”提示。"""
        with self.lock:
            self.stems_pending = False
            self.stems_pending_fields = []
            self._log("stems_applied", "Rhythm/Lead 设置已应用到新片段", {
                "revision": self.stems_revision,
            })
            self._save_state()
            return self.snapshot()

    def set_stems(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            changed: Dict[str, Any] = {}
            for key in ("rhythm_on", "lead_on"):
                if key in payload:
                    value = _safe_bool(payload[key])
                    if getattr(self, key) != value:
                        setattr(self, key, value)
                        changed[key] = value
            for key in ("rhythm_gain", "lead_gain"):
                if key in payload:
                    value = _clamp(_safe_float(payload[key], getattr(self, key)))
                    if abs(value - getattr(self, key)) > 1e-9:
                        setattr(self, key, value)
                        changed[key] = round(value, 3)
            if changed:
                self.stems_pending = True
                self.stems_pending_fields = sorted(set(self.stems_pending_fields) | set(changed.keys()))
                self.stems_revision += 1
                self.stems_updated_at = time.time()
            if callable((self.deck_control or {}).get("stems")):
                self._deck_control("stems", rhythm_on=self.rhythm_on, lead_on=self.lead_on,
                                   rhythm_gain=self.rhythm_gain, lead_gain=self.lead_gain)
            else:
                self.deck_bridge.call(["set_stem_gains", "set_stems", "set_stem_state"], **{
                    "rhythm_on": self.rhythm_on,
                    "lead_on": self.lead_on,
                    "rhythm_gain": self.rhythm_gain,
                    "lead_gain": self.lead_gain,
                })
            self._log("stems", "Rhythm/Lead 通道已更新（下一段生效）", {
                "changed": changed,
                "pending_segment": bool(changed),
                "pending_fields": list(self.stems_pending_fields),
                "revision": self.stems_revision,
            })
            self._save_state()
            snap = self.snapshot()
            snap["changed"] = changed
            snap["pending_segment"] = bool(changed)
            return snap

    def next_bar(self) -> Dict[str, Any]:
        with self.lock:
            # 先走统一快照，确保 serve.py 注入的真实 active 已同步到本地状态机。
            current = self._decorate_deck_payload(self.deck_payload())
            current_active = str(current.get("active") or self.active_deck) if isinstance(current, dict) else self.active_deck
            if current_active not in ("A", "B"):
                current_active = self.active_deck
            self.active_deck = current_active
            target = "B" if current_active == "A" else "A"
            self.switch_pending = target
            self.crossfader_mode = "auto"
            in_sec = self._next_bar_in()
            if callable((self.deck_control or {}).get("next")):
                self._deck_control("next", target=target)
            else:
                self.deck_bridge.call(["request_switch_next_bar", "request_switch_at_bar", "next_bar"])
            self._log("deck_next", f"已排队：下一小节切入 Deck {target}", {
                "in_sec": in_sec,
                "from": current_active,
                "target": target,
                "crossfader_mode": self.crossfader_mode,
            })
            self._save_state()
            snap = self.snapshot()
            snap["switch"] = {"target": target, "in_sec": in_sec}
            return snap


state = DebugState()

app = Flask(__name__, template_folder="templates")
app.json.ensure_ascii = False


def _json_body() -> Dict[str, Any]:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _normalize_ha_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """把 HA 常见的 state_changed 包装摊平成传感器字段。

    支持：
      - 直传 {"lux":..., "temperature":..., "occupancy":...}
      - {"attributes": {...}} / {"new_state": {...}}
      - {"event": {"data": {"entity_id": "...", "new_state": {"state": "120"}}}}
      - 按 entity_id 将通用 state 归入 lux/temperature/occupancy
    """
    def flatten(node: Any, depth: int = 0) -> Dict[str, Any]:
        flat: Dict[str, Any] = {}
        if not isinstance(node, dict) or depth > 4:
            return flat
        for key, value in node.items():
            if isinstance(value, dict) and key in ("data", "event", "attributes", "new_state"):
                flat.update(flatten(value, depth + 1))
            else:
                flat[key] = value
        return flat

    merged = flatten(payload)
    # 顶层直传字段优先于包装层字段
    merged.update({k: v for k, v in payload.items() if not isinstance(v, dict)})
    entity = str(merged.get("entity_id", "")).lower()
    state = merged.get("state")
    if state is not None and entity:
        if any(token in entity for token in ("illumin", "lux", "brightness")):
            merged.setdefault("lux", state)
        elif "temperature" in entity or "temp" in entity:
            merged.setdefault("temperature", state)
        elif any(token in entity for token in ("occupancy", "motion", "presence")):
            merged.setdefault("occupancy", _safe_bool(state))
    return merged


def _api_wrap(fn):
    """统一 API 异常处理：任何内部异常都不让调试台白屏。"""
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # pragma: no cover
            return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), 500
    inner.__name__ = fn.__name__
    return inner


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@app.get("/")
def index():
    return render_template("index.html", version=APP_VERSION)


@app.get("/mobile")
def mobile():
    """移动端动机输入页：MIDI 键盘 + 打击垫 + 传感器。

    页面本身通过 WebSocket 连接 5401 的 motif_server；这里只负责把静态
    模板发出去，不改变原有调试台任何逻辑。
    """
    return render_template("mobile.html")


@app.get("/player")
def _player_page():
    """桌面播放器界面：Now Playing + MIDI 输入面板。

    仅新增这一条渲染路由，其余调试台路由与逻辑保持原样。
    """
    return render_template("player.html")


@app.get("/api/status")
@_api_wrap
def api_status():
    return jsonify(state.snapshot())


@app.post("/api/mood")
@_api_wrap
def api_mood():
    return jsonify(state.apply_mood(_json_body()))


@app.post("/api/ha/webhook")
@_api_wrap
def api_ha_webhook():
    payload = _normalize_ha_payload(_json_body())
    # 允许 webhook 直接携带 preset
    snap = state.apply_sensors(payload, source="ha_webhook")
    return jsonify(snap)


@app.post("/api/simulator")
@_api_wrap
def api_simulator():
    return jsonify(state.apply_sensors(_json_body(), source="simulator"))


@app.post("/api/deck/start")
@_api_wrap
def api_deck_start():
    return jsonify(state.start_deck())


@app.post("/api/deck/stop")
@_api_wrap
def api_deck_stop():
    return jsonify(state.stop_deck())


@app.post("/api/deck/crossfader")
@_api_wrap
def api_deck_crossfader():
    payload = _json_body()
    value = payload.get("value", payload.get("crossfader", payload.get("x", 0.0)))
    return jsonify(state.set_crossfader(_safe_float(value, 0.0)))


@app.post("/api/deck/stems")
@_api_wrap
def api_deck_stems():
    payload = _json_body()
    # 兼容不同前端/脚本命名：rhythm/lead 对象或布尔值也可
    for bus in ("rhythm", "lead"):
        nested = payload.get(bus)
        if isinstance(nested, dict):
            payload.setdefault(f"{bus}_on", nested.get("on", nested.get("enabled")))
            payload.setdefault(f"{bus}_gain", nested.get("gain", nested.get("volume")))
        elif isinstance(nested, bool):
            payload.setdefault(f"{bus}_on", nested)
    aliases = {
        "rhythm_enabled": "rhythm_on", "lead_enabled": "lead_on",
        "rhythm_volume": "rhythm_gain", "lead_volume": "lead_gain",
        "rhythm_level": "rhythm_gain", "lead_level": "lead_gain",
    }
    for source, target in aliases.items():
        if source in payload and target not in payload:
            payload[target] = payload[source]
    return jsonify(state.set_stems(payload))


@app.post("/api/deck/next")
@_api_wrap
def api_deck_next():
    return jsonify(state.next_bar())


@app.get("/api/log")
@_api_wrap
def api_log():
    try:
        limit = int(request.args.get("limit", "10"))
    except ValueError:
        limit = 10
    limit = max(1, min(200, limit))
    with state.lock:
        entries = list(state.logs)[:limit]
    return jsonify({"ok": True, "count": len(entries), "log": entries})


@app.get("/api/health")
def api_health():
    return jsonify({"ok": True, "app": "jazzamb-webui", "version": APP_VERSION})


def main() -> None:
    # 关闭 reloader，避免调试时钟线程被启动两次。
    print(f"[JazzAmbient] Material 3 调试台 -> http://127.0.0.1:{PORT}")
    print(f"[JazzAmbient] mapper={state.mapper_mode} deck_import_ok={state.deck_bridge.import_ok}")
    app.run(host="127.0.0.1", port=PORT, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
