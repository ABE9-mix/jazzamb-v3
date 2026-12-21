# -*- coding: utf-8 -*-
"""家庭场景预设（Scenario Presets）—— 听感验收的基准剧本。

在 MoodState 之上提供 5 个清晰的「家庭生活场景」，每个场景给出：
  - 风格倾向（jp / us / 组合）
  - 主观情绪量（energy / airiness / warmth / tension）
  - 核心听感目标（人工验收时对照）

用法：
    from jazzamb.mood.scenarios import scenario_to_mood, get_scenario
    mood = scenario_to_mood("evening_dining", style="us_swing")
    params = map_mood(mood)

命令行/自动化：scenario_summary(name) 返回结构化摘要（含参数与听感目标）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

from jazzamb.contracts import MoodState, MusicalParams


@dataclass
class Scenario:
    name: str
    label: str
    style: str                       # 默认风格
    style_options: Tuple[str, ...]   # 可对比/可覆盖的风格
    mood: str
    energy: float
    airiness: float
    warmth: float
    tension: float
    target: str                      # 核心听感目标（人工验收依据）
    spotlight_bias: float = 0.0      # 高光倾向（叠加到触发概率）


SCENARIOS: Dict[str, Scenario] = {
    "evening_dining": Scenario(
        name="evening_dining",
        label="夜晚用餐",
        style="jp_club_jazz",
        style_options=("jp_club_jazz", "us_swing", "bossa_lounge", "modal_nocturne",
                       "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz"),
        mood="warm",
        energy=0.42,
        airiness=0.55,
        warmth=0.82,
        tension=0.36,
        target="温暖、松弛、克制有格调；像烛光晚餐里的三重奏——不抢话，但偶尔有浪漫/微醺的亮点",
        spotlight_bias=0.12,
    ),
    "late_night_unwinding": Scenario(
        name="late_night_unwinding",
        label="深夜独处/放松",
        style="jp_club_jazz",
        style_options=("jp_club_jazz", "us_swing", "bossa_lounge", "modal_nocturne",
                       "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz"),
        mood="air",
        energy=0.22,
        airiness=0.82,
        warmth=0.72,
        tension=0.28,
        target="低能量、高通透与呼吸感；柔和延伸和弦、长留白；像深夜窗边的一盏小灯",
        spotlight_bias=0.04,
    ),
    "morning_light": Scenario(
        name="morning_light",
        label="清晨唤醒/日间明亮",
        style="jp_club_jazz",
        style_options=("jp_club_jazz", "us_swing", "bossa_lounge", "modal_nocturne",
                       "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz"),
        mood="bright",
        energy=0.58,
        airiness=0.50,
        warmth=0.55,
        tension=0.30,
        target="清爽、明快、轻盈律动；像拉开窗帘的第一束光，不过度紧绷",
        spotlight_bias=0.10,
    ),
    "gathering_lively": Scenario(
        name="gathering_lively",
        label="朋友小聚/人多热闹",
        style="us_swing",
        style_options=("us_swing", "jp_club_jazz", "bossa_lounge", "modal_nocturne",
                       "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz"),
        mood="bright",
        energy=0.78,
        airiness=0.32,
        warmth=0.55,
        tension=0.46,
        target="更高活力与律动推进、更丰富的声部互动与高光段落；像客厅里的小型 Live",
        spotlight_bias=0.22,
    ),
    "rainy_focus": Scenario(
        name="rainy_focus",
        label="雨天/专注阅读",
        style="jp_club_jazz",
        style_options=("jp_club_jazz", "bossa_lounge", "modal_nocturne",
                       "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz"),
        mood="focused",
        energy=0.40,
        airiness=0.45,
        warmth=0.60,
        tension=0.32,
        target="沉稳、细腻、低干扰、连贯推进；像雨声里的背景钢琴，不打断思路",
        spotlight_bias=0.06,
    ),
}


def get_scenario(name: str) -> Scenario:
    if name not in SCENARIOS:
        raise KeyError(f"未知场景 '{name}'，可用: {list(SCENARIOS)}")
    return SCENARIOS[name]


def scenario_names() -> list:
    return list(SCENARIOS)


def scenario_to_mood(name: str, style: Optional[str] = None) -> MoodState:
    """场景 → MoodState。style 可覆盖场景默认风格（用于 jp/us 对比）。"""
    s = get_scenario(name)
    use_style = style if style in s.style_options else s.style
    return MoodState(
        style=use_style,
        mood=s.mood,
        energy=s.energy,
        airiness=s.airiness,
        warmth=s.warmth,
        tension=s.tension,
        lux=80 if name in ("evening_dining", "late_night_unwinding") else 320,
        color_temp_kelvin=2800 if name in ("evening_dining", "late_night_unwinding") else 4600,
        occupancy=True,
        temperature=22.0,
        time_of_day="evening" if name == "evening_dining" else ("night" if name == "late_night_unwinding" else "day"),
    )


def scenario_to_params(name: str, style: Optional[str] = None) -> MusicalParams:
    """场景 → MusicalParams（走 mapper 的平滑逻辑，冷启动直接输出目标附近）。"""
    from jazzamb.mood.mapper import MoodMapper
    # 每次新建独立 mapper：冷启动直接输出目标值，避免全局风格防抖影响 jp/us 对比
    return MoodMapper().map(scenario_to_mood(name, style=style))


def scenario_summary(name: str, style: Optional[str] = None) -> dict:
    """结构化摘要（自动化/验收输出用）。"""
    s = get_scenario(name)
    p = scenario_to_params(name, style=style)
    return dict(
        scenario=s.name,
        label=s.label,
        style=p.style,
        mood=s.mood,
        target=s.target,
        params=dict(bpm=p.bpm, swing=p.swing, density=round(p.density, 3),
                    airiness=round(p.airiness, 3), warmth=round(p.warmth, 3),
                    tension=round(p.tension, 3)),
        spotlight_bias=s.spotlight_bias,
    )
