# -*- coding: utf-8 -*-
"""情绪映射层：MoodState -> MusicalParams。

两条硬规则：
  1. 连续量（energy / airiness / warmth / tension）走 EMA 平滑，
     alpha = 0.22；单次变化小于 min_delta = 0.02 时不推动输出，
     防止传感器抖动让音乐“抽筋”。
  2. 风格切换防抖：新风格必须连续出现 2 次才真正切换，避免误触。

map_mood 使用模块级默认实例，保持跨调用状态；测试可用 MoodMapper()
自建独立实例，或用 reset_mapper() 清空默认实例。
"""
from __future__ import annotations

from typing import Dict, Optional

from jazzamb.contracts import MoodState, MusicalParams
from jazzamb.mood.style_registry import ALL_STYLES, STYLE_SWING

# ---- 平滑参数（验收硬性要求） ----
EMA_ALPHA = 0.22
MIN_CHANGE_DELTA = 0.02
STYLE_DEBOUNCE_COUNT = 2

# 连续量的默认初值（与 MoodState 默认值一致，保证冷启动自然）
_DEFAULT_FEATURES: Dict[str, float] = {
    "energy": 0.35,
    "airiness": 0.55,
    "warmth": 0.60,
    "tension": 0.30,
}

# 逐风格 BPM 公式表：(base, span)，bpm = round(base + span * e)，
# 其中 e = _clamp((energy - 0.2) / 0.6)。前两行是旧风格的原始公式，数值逐位保留。
_STYLE_BPM_FORMULA = {
    "jp_club_jazz": (105, 19),      # 105~124 BPM：energy 0.2 -> 105，0.8 -> 124
    "us_swing": (130, 15),          # 130~145 BPM：energy 0.2 -> 130，0.8 -> 145
    "bossa_lounge": (96, 14),       # 96~110 BPM
    "modal_nocturne": (70, 16),     # 70~86 BPM
    "blues_shuffle": (96, 24),      # 96~120 BPM
    "lofi_chill": (72, 16),         # 72~88 BPM
    "latin_jazz": (102, 20),        # 102~122 BPM
    "soul_jazz": (98, 20),          # 98~118 BPM
}


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


class MoodMapper:
    """带 EMA 平滑与风格防抖的情绪映射器（有状态）。"""

    def __init__(
        self,
        alpha: float = EMA_ALPHA,
        min_delta: float = MIN_CHANGE_DELTA,
        style_debounce: int = STYLE_DEBOUNCE_COUNT,
    ) -> None:
        self.alpha = float(alpha)
        self.min_delta = float(min_delta)
        self.style_debounce = int(style_debounce)
        self.reset()

    # ------------------------------------------------------------------ #
    def reset(self) -> None:
        """清空全部状态，回到冷启动。"""
        self._features: Optional[Dict[str, float]] = None
        self._output: Optional[Dict[str, float]] = None
        self._style: Optional[str] = None
        self._style_candidate: Optional[str] = None
        self._style_count: int = 0

    @property
    def smoothed(self) -> Dict[str, float]:
        """当前 EMA 内部状态快照（调试/验证用，连续变化）。"""
        return dict(self._features or _DEFAULT_FEATURES)

    @property
    def output(self) -> Dict[str, float]:
        """当前对外输出参数快照（经过最小变化阈值门控）。"""
        return dict(self._output or self._features or _DEFAULT_FEATURES)

    @property
    def current_style(self) -> str:
        return self._style or "jp_club_jazz"

    # ------------------------------------------------------------------ #
    def _style_step(self, requested: str) -> str:
        """风格防抖：同一新风格连续出现 style_debounce 次才切换。"""
        requested = requested if requested in ALL_STYLES else "jp_club_jazz"
        if self._style is None:
            self._style = requested
            self._style_candidate = None
            self._style_count = 0
            return self._style

        if requested == self._style:
            # 回到当前风格，撤销候选计数
            self._style_candidate = None
            self._style_count = 0
            return self._style

        if requested == self._style_candidate:
            self._style_count += 1
        else:
            self._style_candidate = requested
            self._style_count = 1

        if self._style_count >= self.style_debounce:
            self._style = requested
            self._style_candidate = None
            self._style_count = 0
        return self._style

    def _smooth_features(self, mood: MoodState) -> Dict[str, float]:
        """对连续量做 EMA + 最小变化阈值。"""
        # 情绪词作为轻微先验偏移；环境遥测做极轻的修正。
        mood_bias = {
            "chill": (0.00, 0.00, 0.00, 0.00),
            "warm": (-0.03, -0.02, 0.08, 0.00),
            "bright": (0.08, -0.05, 0.02, 0.02),
            "focused": (0.02, -0.03, 0.00, 0.05),
            "air": (-0.05, 0.10, 0.00, -0.02),
        }.get(mood.mood, (0.0, 0.0, 0.0, 0.0))

        energy_target = _clamp(mood.energy + mood_bias[0])
        air_target = _clamp(mood.airiness + mood_bias[1])
        warmth_target = _clamp(mood.warmth + mood_bias[2])
        tension_target = _clamp(mood.tension + mood_bias[3])

        # 环境遥测：无人时更轻、更收；夜间更暗更暖；低照度略降能量。
        if not mood.occupancy:
            energy_target = _clamp(energy_target - 0.08)
        if mood.time_of_day == "night":
            energy_target = _clamp(energy_target - 0.05)
            warmth_target = _clamp(warmth_target + 0.03)
        elif mood.time_of_day == "evening":
            energy_target = _clamp(energy_target - 0.02)
        if mood.lux < 80:
            energy_target = _clamp(energy_target - 0.04)

        targets = {
            "energy": energy_target,
            "airiness": air_target,
            "warmth": warmth_target,
            "tension": tension_target,
        }

        if self._features is None:
            self._features = dict(targets)
            self._output = dict(targets)
            return dict(self._output)

        # EMA 内部状态每拍都连续推进（保证最终能到达目标）
        for key, target in targets.items():
            self._features[key] = _clamp(
                self.alpha * target + (1.0 - self.alpha) * self._features[key]
            )

        # 最小变化阈值只约束“对外输出的变化幅度”：累计变化 >= 0.02 才更新输出，
        # 避免传感器微抖让音乐抽筋，同时不会把 EMA 永久卡在目标值下方。
        if self._output is None:
            self._output = dict(self._features)
        else:
            for key in self._features:
                if abs(self._features[key] - self._output[key]) >= self.min_delta:
                    self._output[key] = self._features[key]
        return dict(self._output)

    # ------------------------------------------------------------------ #
    def map(self, mood: MoodState) -> MusicalParams:
        """把一次情绪采样映射成音乐参数。"""
        style = self._style_step(mood.style)
        f = self._smooth_features(mood)

        e = _clamp((f["energy"] - 0.2) / 0.6)
        bpm_base, bpm_span = _STYLE_BPM_FORMULA.get(style, _STYLE_BPM_FORMULA["jp_club_jazz"])
        bpm = round(bpm_base + bpm_span * e)
        swing = STYLE_SWING.get(style, 0.0)

        density = _clamp(0.20 + 0.60 * f["energy"] - 0.10 * f["airiness"] + 0.05 * f["tension"], 0.08, 0.95)

        return MusicalParams(
            style=style,
            bpm=int(bpm),
            swing=float(swing),
            density=round(density, 4),
            airiness=round(f["airiness"], 4),
            warmth=round(f["warmth"], 4),
            tension=round(f["tension"], 4),
            bars_per_segment=8,
        )


# --------------------------------------------------------------------------- #
# 模块级默认实例 + 契约函数
# --------------------------------------------------------------------------- #
_DEFAULT_MAPPER = MoodMapper()


def map_mood(mood: MoodState) -> MusicalParams:
    """契约函数：MoodState -> MusicalParams（跨调用保持平滑状态）。"""
    return _DEFAULT_MAPPER.map(mood)


def reset_mapper() -> None:
    """重置模块级默认映射器（测试/场景切换用）。"""
    _DEFAULT_MAPPER.reset()


def get_mapper() -> MoodMapper:
    """拿到默认映射器实例（只读用途或高级调试）。"""
    return _DEFAULT_MAPPER
