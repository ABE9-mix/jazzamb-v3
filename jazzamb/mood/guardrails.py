# -*- coding: utf-8 -*-
"""JazzAmbient v4.1 爵士与风格护栏层。

职责：在 MoodMapper 产出的候选 :class:`MusicalParams` 进入曲式状态机与
生成引擎之前，按规范 2.1 做最后一次“爵士常识”清洗，并把每一次修正
完整记录到 ``GuardedMusicalParams.adjustments``，禁止静默改参。

护栏分三组：

A. BPM / Swing 匹配
   - ``jp_club_jazz``：102~126 BPM，Swing <= 0.15；
   - ``us_swing``：原始 BPM < 105 时提升到 115 BPM 并收住重摇摆，
     原始 BPM > 155 时夹紧到 155；
   - 六新风格（v8.0）：各自按 BPM 区间夹紧、并设 swing 上限（见下方常量）。
   - 若调用方在 ``context`` 里提供上一拍/上一段的 BPM，则单次改变
     超过 8 BPM 时只迈出 8 BPM，由外层 ``BpmRamp`` 继续平滑逼近目标。

B. 和声张力 / 密度
   - ``evening_dining``、``late_night_unwinding`` 等低唤醒场景：
     tension <= 0.55，density <= 0.70。

C. 留白 / 密度一致性
   - airiness >= 0.60：density <= max(0.15, 1.0 - airiness)；
   - airiness >= 0.80：density <= 0.35（与上式同时满足，取更严格者）。

``context`` 中可识别的“上一 BPM”键（按优先级）：
``previous_bpm``、``prev_bpm``、``last_bpm``、``current_bpm``、
``from_bpm``、``bpm_before``、``old_bpm``；也可传
``previous_params`` / ``last_params`` / ``current_params``（对象或字典）。
另外支持 ``context["event"]["payload"]`` 内的同名字段，方便事件总线直接透传。
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Dict, List, Optional

from jazzamb.contracts import GuardedMusicalParams, MusicalParams
from jazzamb.mood.style_registry import ALL_STYLES

# --------------------------------------------------------------------------- #
# 规则常量（集中在此，便于验收脚本引用）
# --------------------------------------------------------------------------- #
JP_CLUB_BPM_MIN = 102
JP_CLUB_BPM_MAX = 126
JP_CLUB_BPM_TYPICAL_MIN = 110
JP_CLUB_BPM_TYPICAL_MAX = 118
JP_CLUB_SWING_MAX = 0.15

US_SWING_BPM_LOW = 105
US_SWING_BPM_RAISED = 115
US_SWING_BPM_MAX = 155
US_SWING_LOW_BPM_SWING_CAP = 0.55

# ---- 新六风格（RAG 多风格扩展 v8.0）BPM 夹紧 + swing 上限 ----
BOSSA_LOUNGE_BPM_MIN = 88
BOSSA_LOUNGE_BPM_TYPICAL_MIN = 100
BOSSA_LOUNGE_BPM_TYPICAL_MAX = 112
BOSSA_LOUNGE_BPM_MAX = 118
BOSSA_LOUNGE_SWING_MAX = 0.10

MODAL_NOCTURNE_BPM_MIN = 66
MODAL_NOCTURNE_BPM_TYPICAL_MIN = 72
MODAL_NOCTURNE_BPM_TYPICAL_MAX = 88
MODAL_NOCTURNE_BPM_MAX = 96
MODAL_NOCTURNE_SWING_MAX = 0.10

BLUES_SHUFFLE_BPM_MIN = 92
BLUES_SHUFFLE_BPM_TYPICAL_MIN = 104
BLUES_SHUFFLE_BPM_TYPICAL_MAX = 124
BLUES_SHUFFLE_BPM_MAX = 132
BLUES_SHUFFLE_SWING_MAX = 0.72

LOFI_CHILL_BPM_MIN = 68
LOFI_CHILL_BPM_TYPICAL_MIN = 76
LOFI_CHILL_BPM_TYPICAL_MAX = 88
LOFI_CHILL_BPM_MAX = 92
LOFI_CHILL_SWING_MAX = 0.10

LATIN_JAZZ_BPM_MIN = 96
LATIN_JAZZ_BPM_TYPICAL_MIN = 106
LATIN_JAZZ_BPM_TYPICAL_MAX = 122
LATIN_JAZZ_BPM_MAX = 130
LATIN_JAZZ_SWING_MAX = 0.10

SOUL_JAZZ_BPM_MIN = 92
SOUL_JAZZ_BPM_TYPICAL_MIN = 100
SOUL_JAZZ_BPM_TYPICAL_MAX = 120
SOUL_JAZZ_BPM_MAX = 128
SOUL_JAZZ_SWING_MAX = 0.35

MAX_BPM_STEP = 8

LOW_AROUSAL_SCENARIOS = frozenset({"evening_dining", "late_night_unwinding"})
LOW_AROUSAL_TENSION_MAX = 0.55
LOW_AROUSAL_DENSITY_MAX = 0.70
AIRINESS_DENSITY_THRESHOLD = 0.60
AIRINESS_HIGH_DENSITY_MAX = 0.35

_KNOWN_STYLES = frozenset(ALL_STYLES)
_CONTEXT_BPM_KEYS = (
    "previous_bpm",
    "prev_bpm",
    "last_bpm",
    "current_bpm",
    "from_bpm",
    "bpm_before",
    "old_bpm",
)
_CONTEXT_PARAMS_KEYS = ("previous_params", "last_params", "current_params")


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """把数值夹到闭区间 [low, high]。调用前保证 value 为有限数。"""
    return max(low, min(high, float(value)))


def _as_float(value: Any, default: float = 0.0) -> float:
    """尽力转成有限 float；无法转换或 NaN/Inf 时退回 default。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(number):
        return float(default)
    return number


def _as_int(value: Any, default: int = 112) -> int:
    """尽力转成 int（四舍五入），无法转换时退回 default。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return int(default)
    if not math.isfinite(number):
        return int(default)
    return int(round(number))


def _same_as_float(original: Any, normalized: float) -> bool:
    """判断原始值是否本来就等于归一化后的有限浮点数。"""
    try:
        return float(original) == float(normalized)
    except (TypeError, ValueError):
        return False


def _record(
    adjustments: List[Dict[str, Any]],
    field_name: str,
    before: Any,
    after: Any,
    reason: str,
) -> None:
    """记录一次真实发生的修正。值相同则不记录，避免伪造调整记录。"""
    if before == after:
        return
    adjustments.append({
        "field": field_name,
        "before": before,
        "after": after,
        "reason": reason,
    })


def _set_value(
    values: Dict[str, Any],
    adjustments: List[Dict[str, Any]],
    field_name: str,
    after: Any,
    reason: str,
) -> None:
    """修改 values 中的字段并同步写入调整记录。"""
    before = values[field_name]
    if before == after:
        return
    values[field_name] = after
    _record(adjustments, field_name, before, after, reason)


def _scenario_name(context: Mapping[str, Any]) -> str:
    """从 context 提取场景 ID，兼容字符串、字典和带 name 属性的对象。"""
    for key in ("scenario", "scenario_id", "preset"):
        if key not in context:
            continue
        raw = context.get(key)
        if isinstance(raw, str):
            return raw.strip().lower()
        if isinstance(raw, Mapping):
            for name_key in ("name", "id", "scenario"):
                value = raw.get(name_key)
                if isinstance(value, str):
                    return value.strip().lower()
        name = getattr(raw, "name", None)
        if isinstance(name, str):
            return name.strip().lower()
    return ""


def _extract_previous_bpm(context: Mapping[str, Any]) -> Optional[int]:
    """提取调用方提供的上一 BPM；没有则返回 None（不做步进限制）。"""
    sources: List[Mapping[str, Any]] = [context]

    event = context.get("event")
    if isinstance(event, Mapping):
        payload = event.get("payload")
        if isinstance(payload, Mapping):
            sources.append(payload)
        sources.append(event)

    payload = context.get("payload")
    if isinstance(payload, Mapping):
        sources.append(payload)

    for source in sources:
        for key in _CONTEXT_BPM_KEYS:
            if key in source and source[key] is not None:
                value = _as_int(source[key], default=-1)
                if value > 0:
                    return value

        for key in _CONTEXT_PARAMS_KEYS:
            previous = source.get(key)
            if isinstance(previous, MusicalParams):
                value = _as_int(previous.bpm, default=-1)
                if value > 0:
                    return value
            elif isinstance(previous, Mapping) and previous.get("bpm") is not None:
                value = _as_int(previous.get("bpm"), default=-1)
                if value > 0:
                    return value
    return None


# --------------------------------------------------------------------------- #
# 主护栏函数
# --------------------------------------------------------------------------- #
def apply_jazz_guardrails(params: MusicalParams, context: dict) -> GuardedMusicalParams:
    """对候选 MusicalParams 做风格自洽清洗，返回带完整修正记录的包装对象。

    参数
    ----
    params:
        MoodMapper 或控制事件产生的候选参数；函数不会修改传入对象。
    context:
        可包含 ``scenario`` / ``source`` / 上一 BPM / 事件 payload 等上下文。

    返回
    ----
    GuardedMusicalParams
        ``params`` 为清洗后的新对象，``adjustments`` 按发生顺序记录
        ``{field, before, after, reason}``，``valid`` 表示输出是否可用于
        后续生成（已知风格且所有数值有限时为 True）。
    """
    ctx: Mapping[str, Any] = context if isinstance(context, Mapping) else {}

    # 先复制所有可变字段，避免污染调用方对象。
    values: Dict[str, Any] = {
        "style": params.style if isinstance(params.style, str) else str(params.style),
        "bpm": _as_int(params.bpm),
        "swing": _as_float(params.swing),
        "density": _as_float(params.density),
        "airiness": _as_float(params.airiness),
        "warmth": _as_float(params.warmth),
        "tension": _as_float(params.tension),
        "bars_per_segment": _as_int(params.bars_per_segment, default=8),
    }
    adjustments: List[Dict[str, Any]] = []

    # 若原始类型/数值本身不合法，先留痕（不静默吞掉异常输入）。
    if values["bpm"] != params.bpm:
        _record(adjustments, "bpm", params.bpm, values["bpm"],
                "BPM 必须为整数，按四舍五入归一")
    if values["bars_per_segment"] != params.bars_per_segment:
        _record(adjustments, "bars_per_segment", params.bars_per_segment,
                values["bars_per_segment"], "每段小节数必须为正整数，按四舍五入归一")
    if values["bars_per_segment"] < 1:
        _set_value(values, adjustments, "bars_per_segment", 1,
                   "每段小节数不得小于 1")

    # 非数值 / NaN / Inf 在 _as_float 中已退回安全默认值，这里补上留痕。
    for field_name in ("swing", "density", "airiness", "warmth", "tension"):
        original_value = getattr(params, field_name)
        if not _same_as_float(original_value, values[field_name]):
            _record(
                adjustments,
                field_name,
                original_value,
                values[field_name],
                f"{field_name} 不是有限数值，归一为 {values[field_name]:.4f}",
            )

    # ------------------------------------------------------------------ #
    # 通用连续量合法性：先保证所有 0..1 字段有限且在范围内。
    # ------------------------------------------------------------------ #
    for field_name in ("swing", "density", "airiness", "warmth", "tension"):
        raw_value = values[field_name]
        clamped = _clamp(raw_value)
        if raw_value != clamped:
            _set_value(
                values,
                adjustments,
                field_name,
                clamped,
                f"{field_name} 超出合法范围 [0, 1]，夹紧到 {clamped:.4f}",
            )

    style = values["style"]
    original_bpm = values["bpm"]  # 用于判断“原始 BPM 过低”的摇摆降级

    # ------------------------------------------------------------------ #
    # B. 低唤醒场景：先收张力与总密度，避免后续规则被高密度掩盖。
    # ------------------------------------------------------------------ #
    scenario = _scenario_name(ctx)
    if scenario in LOW_AROUSAL_SCENARIOS:
        if values["tension"] > LOW_AROUSAL_TENSION_MAX:
            _set_value(
                values,
                adjustments,
                "tension",
                LOW_AROUSAL_TENSION_MAX,
                f"场景 {scenario} 属于低唤醒场景，tension 上限 "
                f"{LOW_AROUSAL_TENSION_MAX:.2f}",
            )
        if values["density"] > LOW_AROUSAL_DENSITY_MAX:
            _set_value(
                values,
                adjustments,
                "density",
                LOW_AROUSAL_DENSITY_MAX,
                f"场景 {scenario} 属于低唤醒场景，density 上限 "
                f"{LOW_AROUSAL_DENSITY_MAX:.2f}",
            )

    # ------------------------------------------------------------------ #
    # C. 留白 / 密度一致性：airiness 越高，density 上限越低。
    # ------------------------------------------------------------------ #
    airiness = values["airiness"]
    if airiness >= AIRINESS_DENSITY_THRESHOLD:
        linear_cap = max(0.15, 1.0 - airiness)
        density_cap = linear_cap
        reason = (
            f"airiness={airiness:.4f} >= {AIRINESS_DENSITY_THRESHOLD:.2f}，"
            f"留白与密度需自洽，density 上限为 max(0.15, 1-airiness)="
            f"{linear_cap:.4f}"
        )
        if airiness >= 0.80:
            density_cap = min(density_cap, AIRINESS_HIGH_DENSITY_MAX)
            reason += f"；且 airiness >= 0.80 时 density <= {AIRINESS_HIGH_DENSITY_MAX:.2f}"
        if values["density"] > density_cap:
            _set_value(
                values,
                adjustments,
                "density",
                density_cap,
                reason,
            )

    # ------------------------------------------------------------------ #
    # A. BPM 与 Swing 的风格匹配。
    # ------------------------------------------------------------------ #
    if style == "jp_club_jazz":
        target_bpm = min(JP_CLUB_BPM_MAX, max(JP_CLUB_BPM_MIN, values["bpm"]))
        if target_bpm != values["bpm"]:
            _set_value(
                values,
                adjustments,
                "bpm",
                target_bpm,
                f"jp_club_jazz 基准速度须在 {JP_CLUB_BPM_MIN}~{JP_CLUB_BPM_MAX} BPM"
                f"（典型 {JP_CLUB_BPM_TYPICAL_MIN}~{JP_CLUB_BPM_TYPICAL_MAX}），"
                f"将 {values['bpm']} 夹紧到 {target_bpm}",
            )

        if values["swing"] > JP_CLUB_SWING_MAX:
            _set_value(
                values,
                adjustments,
                "swing",
                JP_CLUB_SWING_MAX,
                f"jp_club_jazz 使用现代 16 分网格，Swing 须 <= "
                f"{JP_CLUB_SWING_MAX:.2f}，防止老式重摇摆破坏 Club 质感",
            )

    elif style == "us_swing":
        if values["bpm"] > US_SWING_BPM_MAX:
            _set_value(
                values,
                adjustments,
                "bpm",
                US_SWING_BPM_MAX,
                f"us_swing 超过 {US_SWING_BPM_MAX} BPM 会超出可控演奏与渲染范围，"
                f"夹紧到 {US_SWING_BPM_MAX}",
            )

        # 注意：用“原始 BPM”判断是否属于慢速硬摇摆，而不是先把 BPM 提升后
        # 再判断，否则会丢掉原始输入的风格冲突证据。
        if original_bpm < US_SWING_BPM_LOW:
            if values["bpm"] < US_SWING_BPM_RAISED:
                _set_value(
                    values,
                    adjustments,
                    "bpm",
                    US_SWING_BPM_RAISED,
                    f"us_swing 原始 BPM {original_bpm} < {US_SWING_BPM_LOW}，"
                    f"慢速硬摇摆不成立，提升到 {US_SWING_BPM_RAISED} BPM 的合理摇摆区间",
                )
            if values["swing"] > US_SWING_LOW_BPM_SWING_CAP:
                _set_value(
                    values,
                    adjustments,
                    "swing",
                    US_SWING_LOW_BPM_SWING_CAP,
                    f"原始 BPM {original_bpm} 过低，重摇摆会显得笨重，"
                    f"将 swing 降至 {US_SWING_LOW_BPM_SWING_CAP:.2f}",
                )

    elif style == "bossa_lounge":
        target_bpm = min(BOSSA_LOUNGE_BPM_MAX, max(BOSSA_LOUNGE_BPM_MIN, values["bpm"]))
        if target_bpm != values["bpm"]:
            _set_value(
                values,
                adjustments,
                "bpm",
                target_bpm,
                f"bossa_lounge 基准速度须在 {BOSSA_LOUNGE_BPM_MIN}~{BOSSA_LOUNGE_BPM_MAX} BPM"
                f"（典型 {BOSSA_LOUNGE_BPM_TYPICAL_MIN}~{BOSSA_LOUNGE_BPM_TYPICAL_MAX}），"
                f"将 {values['bpm']} 夹紧到 {target_bpm}",
            )
        if values["swing"] > BOSSA_LOUNGE_SWING_MAX:
            _set_value(
                values,
                adjustments,
                "swing",
                BOSSA_LOUNGE_SWING_MAX,
                f"bossa_lounge 使用直 16 分网格，Swing 须 <= {BOSSA_LOUNGE_SWING_MAX:.2f}",
            )

    elif style == "modal_nocturne":
        target_bpm = min(MODAL_NOCTURNE_BPM_MAX, max(MODAL_NOCTURNE_BPM_MIN, values["bpm"]))
        if target_bpm != values["bpm"]:
            _set_value(
                values,
                adjustments,
                "bpm",
                target_bpm,
                f"modal_nocturne 基准速度须在 {MODAL_NOCTURNE_BPM_MIN}~{MODAL_NOCTURNE_BPM_MAX} BPM"
                f"（典型 {MODAL_NOCTURNE_BPM_TYPICAL_MIN}~{MODAL_NOCTURNE_BPM_TYPICAL_MAX}），"
                f"将 {values['bpm']} 夹紧到 {target_bpm}",
            )
        if values["swing"] > MODAL_NOCTURNE_SWING_MAX:
            _set_value(
                values,
                adjustments,
                "swing",
                MODAL_NOCTURNE_SWING_MAX,
                f"modal_nocturne 为慢速 modal 爵士，Swing 须 <= {MODAL_NOCTURNE_SWING_MAX:.2f}",
            )

    elif style == "blues_shuffle":
        target_bpm = min(BLUES_SHUFFLE_BPM_MAX, max(BLUES_SHUFFLE_BPM_MIN, values["bpm"]))
        if target_bpm != values["bpm"]:
            _set_value(
                values,
                adjustments,
                "bpm",
                target_bpm,
                f"blues_shuffle 基准速度须在 {BLUES_SHUFFLE_BPM_MIN}~{BLUES_SHUFFLE_BPM_MAX} BPM"
                f"（典型 {BLUES_SHUFFLE_BPM_TYPICAL_MIN}~{BLUES_SHUFFLE_BPM_TYPICAL_MAX}），"
                f"将 {values['bpm']} 夹紧到 {target_bpm}",
            )
        if values["swing"] > BLUES_SHUFFLE_SWING_MAX:
            _set_value(
                values,
                adjustments,
                "swing",
                BLUES_SHUFFLE_SWING_MAX,
                f"blues_shuffle 为三连音 shuffle，Swing 须 <= {BLUES_SHUFFLE_SWING_MAX:.2f}",
            )

    elif style == "lofi_chill":
        target_bpm = min(LOFI_CHILL_BPM_MAX, max(LOFI_CHILL_BPM_MIN, values["bpm"]))
        if target_bpm != values["bpm"]:
            _set_value(
                values,
                adjustments,
                "bpm",
                target_bpm,
                f"lofi_chill 基准速度须在 {LOFI_CHILL_BPM_MIN}~{LOFI_CHILL_BPM_MAX} BPM"
                f"（典型 {LOFI_CHILL_BPM_TYPICAL_MIN}~{LOFI_CHILL_BPM_TYPICAL_MAX}），"
                f"将 {values['bpm']} 夹紧到 {target_bpm}",
            )
        if values["swing"] > LOFI_CHILL_SWING_MAX:
            _set_value(
                values,
                adjustments,
                "swing",
                LOFI_CHILL_SWING_MAX,
                f"lofi_chill 为慵懒 16 分直网格，Swing 须 <= {LOFI_CHILL_SWING_MAX:.2f}",
            )

    elif style == "latin_jazz":
        target_bpm = min(LATIN_JAZZ_BPM_MAX, max(LATIN_JAZZ_BPM_MIN, values["bpm"]))
        if target_bpm != values["bpm"]:
            _set_value(
                values,
                adjustments,
                "bpm",
                target_bpm,
                f"latin_jazz 基准速度须在 {LATIN_JAZZ_BPM_MIN}~{LATIN_JAZZ_BPM_MAX} BPM"
                f"（典型 {LATIN_JAZZ_BPM_TYPICAL_MIN}~{LATIN_JAZZ_BPM_TYPICAL_MAX}），"
                f"将 {values['bpm']} 夹紧到 {target_bpm}",
            )
        if values["swing"] > LATIN_JAZZ_SWING_MAX:
            _set_value(
                values,
                adjustments,
                "swing",
                LATIN_JAZZ_SWING_MAX,
                f"latin_jazz 为 2-3 clave 直网格，Swing 须 <= {LATIN_JAZZ_SWING_MAX:.2f}",
            )

    elif style == "soul_jazz":
        target_bpm = min(SOUL_JAZZ_BPM_MAX, max(SOUL_JAZZ_BPM_MIN, values["bpm"]))
        if target_bpm != values["bpm"]:
            _set_value(
                values,
                adjustments,
                "bpm",
                target_bpm,
                f"soul_jazz 基准速度须在 {SOUL_JAZZ_BPM_MIN}~{SOUL_JAZZ_BPM_MAX} BPM"
                f"（典型 {SOUL_JAZZ_BPM_TYPICAL_MIN}~{SOUL_JAZZ_BPM_TYPICAL_MAX}），"
                f"将 {values['bpm']} 夹紧到 {target_bpm}",
            )
        if values["swing"] > SOUL_JAZZ_SWING_MAX:
            _set_value(
                values,
                adjustments,
                "swing",
                SOUL_JAZZ_SWING_MAX,
                f"soul_jazz 带轻 swing 短句，Swing 须 <= {SOUL_JAZZ_SWING_MAX:.2f}",
            )

    # ------------------------------------------------------------------ #
    # A3. BPM 单次步进约束（放在风格夹紧之后，保证先有合法目标再有步进）。
    # ------------------------------------------------------------------ #
    previous_bpm = _extract_previous_bpm(ctx)
    if previous_bpm is not None:
        target_bpm = values["bpm"]
        delta = target_bpm - previous_bpm
        if abs(delta) > MAX_BPM_STEP:
            limited_bpm = previous_bpm + (MAX_BPM_STEP if delta > 0 else -MAX_BPM_STEP)
            _set_value(
                values,
                adjustments,
                "bpm",
                limited_bpm,
                f"BPM 单次变化 {delta:+d} 超过上限 {MAX_BPM_STEP}，"
                f"本次只步进到 {limited_bpm}（目标 {target_bpm} 交由 BpmRamp 分小节逼近）",
            )

    # 浮点规则可能产生 -0.0，统一成 0.0，避免日志出现难看的负零。
    if values["swing"] == 0.0:
        values["swing"] = 0.0
    if values["density"] == 0.0:
        values["density"] = 0.0

    guarded = replace(params, **values)

    # valid 表示输出是否“已完成护栏化且可交给后续层”；已知风格、所有数值
    # 均有限并落在 0..1（BPM 除外）时为 True。BPM 的步进中间值可能尚未到达
    # 风格区间，这是交给 BpmRamp 的正常过渡态，不算无效参数。
    finite_fields = all(
        math.isfinite(float(getattr(guarded, name)))
        for name in ("swing", "density", "airiness", "warmth", "tension")
    )
    valid = bool(style in _KNOWN_STYLES and finite_fields and guarded.bpm > 0)

    return GuardedMusicalParams(params=guarded, adjustments=adjustments, valid=valid)
