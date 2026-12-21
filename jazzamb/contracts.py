# -*- coding: utf-8 -*-
"""JazzAmbient v3 核心数据契约（层间唯一通信格式，不可随意破坏）。

四层解耦：
  [1 Input]  MoodState  —— 主观情绪 + 环境遥测
  [2 Mapper] MusicalParams —— 风格/BPM/律动/密度/留白/张力
  [3 Engine] List[NoteEvent] —— 纯事件流（不碰音频）
  [4 Output] 单调时钟前瞻调度 + 双 Deck 小节对齐混音
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class MoodState:
    """输入层：用户主观情绪 + 房间环境。"""
    style: str = "jp_club_jazz"        # jp_club_jazz | us_swing
    mood: str = "chill"                # chill / warm / bright / focused / air
    energy: float = 0.35               # 0..1
    airiness: float = 0.55             # 0..1 留白呼吸感
    warmth: float = 0.60               # 0..1 温暖厚度
    tension: float = 0.30              # 0..1 和声色彩
    # ---- 环境遥测 ----
    lux: float = 320.0
    color_temp_kelvin: float = 4200.0
    occupancy: bool = True
    temperature: float = 22.0
    time_of_day: str = "day"           # morning/day/evening/night


@dataclass
class MusicalParams:
    """映射层：引擎真正消费的音乐参数。"""
    style: str = "jp_club_jazz"
    bpm: int = 112
    swing: float = 0.0                 # 0=直(16分网格)，>0.5=三连音摇摆(us_swing)
    density: float = 0.50              # 0..1 音符密度（含 lead 与 comp）
    airiness: float = 0.55             # 0..1 留白
    warmth: float = 0.60
    tension: float = 0.30
    bars_per_segment: int = 8
    progression_id: str = "core"       # 和声进行池 id（默认 core = 旧行为）


@dataclass
class NoteEvent:
    """生成层输出：纯事件流。beat 相对片段起点（拍）。"""
    beat: float
    pitch: int
    duration: float                    # 拍
    velocity: int
    bus: str                           # rhythm | harmony | lead
    voice: str                         # drums | bass | comp | pad | lead


# ---------------------------------------------------------------- 引擎契约
# 以下函数签名是层间唯一接口，各子 Agent 必须按此实现/调用：
#
#   jazzamb.mood.mapper.map_mood(mood: MoodState) -> MusicalParams
#       —— 环境/情绪 → 音乐参数（含 EMA 平滑与最小变化阈值）
#
#   jazzamb.engine.rhythm.generate_rhythm_harmony(params: MusicalParams,
#                                                 bars: int) -> List[NoteEvent]
#       —— 鼓(drums) + 贝斯(bass) + 和声(comp/pad)，低延迟常驻，不依赖 lead
#
#   jazzamb.engine.lead.generate_lead(params: MusicalParams, bars: int,
#                                     seed: int | None = None) -> List[NoteEvent]
#       —— 高留白旋律（短动机 + 句尾落点），可插拔替换算法
#
#   jazzamb.core.deck.DeckEngine(...)  —— 双 Deck 小节对齐混音（见 core/deck.py）
#   jazzamb.output.audio.open_output(...) —— 显式锁定声卡


# ---------------------------------------------------------------- v4.1 契约
from enum import Enum


class SongformState(str, Enum):
    """曲式阶段。"""
    INTRO = "INTRO"
    GROOVE_LOOP = "GROOVE_LOOP"
    VARIATION_IMPROV = "VARIATION_IMPROV"
    TRANSITION = "TRANSITION"
    OUTRO = "OUTRO"


class Role(str, Enum):
    """多角色缓存池的片段角色。"""
    INTRO = "intro"
    GROOVE_BASE = "groove_base"
    MELODY_PHRASE = "melody_phrase"
    IMPROV_FILL = "improv_fill"
    TRANSITION = "transition"
    OUTRO = "outro"


@dataclass
class SegmentPlan:
    """曲式状态机产出的下一段编排计划。"""
    state: SongformState
    role: Role
    bars: int
    style: str
    params: MusicalParams
    bar_start: int
    bar_end: int
    meta: Dict = field(default_factory=dict)


@dataclass
class GuardedMusicalParams:
    """经过爵士护栏清洗后的参数 + 修正记录。"""
    params: MusicalParams
    adjustments: List[Dict] = field(default_factory=list)
    valid: bool = True


@dataclass
class ControlEvent:
    """内部控制/外部环境统一事件（v4.1 事件总线）。"""
    event_type: str                 # trigger_improv / rhythm_flourish / spotlight /
                                    # style_change / mood_update / bpm_change / preset_apply /
                                    # people_increased / people_decreased / window_opened / window_closed / custom
    source: str = "stub"
    intensity: float = 0.5
    ttl_bars: int = 4
    payload: Dict = field(default_factory=dict)
    priority: int = 5               # 1(最高)~9(最低)
    created_at: float = 0.0


# 各模块契约（v7.1）：
#   jazzamb.mood.guardrails.apply_jazz_guardrails(params, context: dict) -> GuardedMusicalParams
#   jazzamb.engine.song_arc.SongArc / jazzamb.engine.arrangement.build_arrangement(...) -> ArrangementPlan
#   jazzamb.engine.section_reuse.plan_section_reuse(...) -> 段落复用映射（AABA）
#
# 已在 v7.1（P3-2 死代码清理）移除，勿再引用：
#   jazzamb.engine.songform / jazzamb.engine.role_cache / jazzamb.engine.artistic /
#   jazzamb.engine.style_blueprint / jazzamb.core.event_bus / jazzamb.core.buffer_pipeline /
#   jazzamb.core.transition
# 注：SongformState / SegmentPlan / Role 仍保留在本文件，作为对外契约（v4.x 脚本与
# 外部集成可能引用）；v7.1 运行时路径已不再使用，新代码请用 song_arc + arrangement。
