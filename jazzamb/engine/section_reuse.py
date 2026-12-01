# -*- coding: utf-8 -*-
"""P1-2 段落复用（AABA 曲式）：把 6 段演奏结构压缩成 4 个唯一素材。

整首 72 小节原本每段独立调一次 ``generate_full``（6 次 ≈ 90 s）。真实爵士曲
本来就有再现部，段落之间共享素材是**音乐上正确**的做法：

=========  ==========  ==========  ===============================================
段落       小节        素材        处理
=========  ==========  ==========  ===============================================
intro      1-7         intro       独立素材（不与其他段共享）
build      8-23        A           A 素材基准（最干净的一次陈述）
peak       24-41       B           B 素材基准（最饱满）
breath     42-50       ← A         稀疏化：sparsify:0.45 + density ×0.60
build2     51-63       ← B         变奏：transpose+3 / add_ghost_note / change_timbre
outro      64-72       outro       独立素材
=========  ==========  ==========  ===============================================

于是 ``generate_full`` 只需 4 次（intro / A / B / outro），采样小节数 72 → 50
（省 22 小节 ≈ 27.5 s，约 30%）。

**变换必须是真实可听的，不允许空操作**：

``transpose+N``
    音高整体 +N 半音；超出音域（21..108）用八度折叠（±12）拉回。鼓组**不**移调
    ——GM 鼓键是乐器编号不是音高，+3 会把军鼓变成另一个鼓。
``sparsify:F``
    弱拍按 ``F`` 概率保留、强拍（4/4 的第 1、3 拍）按 92% 保留：留白变多，
    骨架（强拍落点）几乎不动。
``add_ghost_note``
    每 2 小节插 1~2 个低力度（40~60）鼓点，只落在弱拍（第 2/4 拍与后半拍）。
``change_timbre``
    program 级变换：交给 ``TimbreOrchestrator`` 在同风格候选里换一个（见
    :func:`apply_timbre_transform`），事件流本身不变——这是唯一一个不动事件的
    变换，因为音色属于渲染层（`NoteEvent` 没有 program 字段）。

对外接口（P1-2 契约）：

    ReusePlan                     一段的复用决策
    build_reuse_plan(sections)    → List[ReusePlan]
    apply_transform(events, t, params, bars) → List[NoteEvent]    逐项实现
    apply_transforms(events, ts, params, bars) → List[NoteEvent]  依次套用
    audit(plan, counts=None, savings=None) → str                人类可读审计表
"""
from __future__ import annotations

import hashlib
import math
import random
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from jazzamb.contracts import MusicalParams, NoteEvent

# --------------------------------------------------------------------------- #
# 常量：4/4 拍位与音乐参数
# --------------------------------------------------------------------------- #
BEATS_PER_BAR = 4.0
#: 4/4 的强拍：第 1 拍、第 3 拍（承载和声骨架，sparsify 必须保住）
STRONG_BEATS = (0.0, 2.0)
#: 强拍保留概率（sparsify 时）——>= 0.80 的验收线
STRONG_KEEP = 0.92
#: 弱拍候选落点（第 2/4 拍 + 各后半拍），ghost note 只落这些位置
GHOST_BEATS = (1.0, 1.5, 2.5, 3.5)
#: ghost note 用的 GM 鼓键：42 closed hat / 38 acoustic snare / 44 pedal hat
GHOST_PITCHES = (42, 38, 44)
#: ghost note 力度区间（低力度 = 不抢戏的碎点）
GHOST_VELOCITY = (40, 60)
#: 音高合法域（钢琴最低 A0..最高 C8），超出的移调用八度折叠拉回
PITCH_LO, PITCH_HI = 21, 108
#: build2 的移调量（半音）——±2~5 都在「听得出换了调、又还在同一个调域」的区间
BUILD2_TRANSPOSE = 3
#: build2 取 B 素材的**小节窗口偏移**：从第 4 小节才开始，避免与 peak 逐音重合
BUILD2_OFFSET_BARS = 4
#: breath 段密度缩放（density_scale 降为核心做法）
BREATH_DENSITY_SCALE = 0.60
#: breath 段弱拍保留概率（强拍固定 92% 保留 → 总事件数下降约 41%）
BREATH_SPARSIFY = 0.25
#: 基线：Transformer 单小节成本（见 OPTIMIZATION_BACKLOG 1.2 实测值）
SEC_PER_BAR = 1.25


# --------------------------------------------------------------------------- #
# 复用决策
# --------------------------------------------------------------------------- #
@dataclass
class ReusePlan:
    """一段的复用决策：素材来源 + 要套的变换。

    ``source`` 语义：
        ``"self"``  本段自己采样（该素材的**基准段**）
        ``"A"``     复用 A 素材（build 的采样结果）
        ``"B"``     复用 B 素材（peak 的采样结果）
    """

    section_index: int
    stage: str
    source: str                          # "self" | "A" | "B"
    transforms: List[str] = field(default_factory=list)
    # ---- 扩展字段（复用所需，有默认值，老调用不受影响）----
    material: str = ""                   # 素材归属：intro / A / B / outro
    bar_offset: int = 0                  # 取素材时的小节窗口偏移
    density_scale: float = 1.0           # 本段 RAG 兜底的密度缩放
    bars: int = 0                        # 本段小节数
    sample_bars: int = 0                 # 该素材需要采样的小节数（同素材取最大）

    # ---------------------------------------------------------------- 视图
    @property
    def reuses(self) -> bool:
        """本段是否复用别的段的素材（False = 基准段/独立段，要真采样）。"""
        return self.source not in ("self", "")

    def to_dict(self) -> dict:
        return dict(section=self.section_index, stage=self.stage, bars=self.bars,
                    material=self.material, source=self.source,
                    transforms=list(self.transforms), bar_offset=self.bar_offset,
                    density_scale=round(self.density_scale, 3),
                    sample_bars=self.sample_bars, reuses=self.reuses)

    def label(self) -> str:
        """审计表里的一行短描述。"""
        if not self.reuses:
            return f"{self.material}（基准）"
        extra = f" offset={self.bar_offset}" if self.bar_offset else ""
        return f"{self.material}（复用{extra}）"


#: 6 个曲式阶段 → 复用规格
#: 关键：breath 复用 A（build），build2 复用 B（peak）；intro/outro 各自独立。
_REUSE_MAP: Dict[str, dict] = {
    "intro": dict(source="self", material="intro", bar_offset=0,
                  density_scale=1.00, transforms=[]),
    "build": dict(source="self", material="A", bar_offset=0,
                  density_scale=1.00, transforms=[]),
    "peak": dict(source="self", material="B", bar_offset=0,
                 density_scale=1.00, transforms=[]),
    "breath": dict(source="A", material="A", bar_offset=0,
                   density_scale=BREATH_DENSITY_SCALE,
                   transforms=[f"sparsify:{BREATH_SPARSIFY}"]),
    "build2": dict(source="B", material="B", bar_offset=BUILD2_OFFSET_BARS,
                   density_scale=1.05,
                   transforms=[f"transpose+{BUILD2_TRANSPOSE}", "add_ghost_note",
                               "change_timbre"]),
    "outro": dict(source="self", material="outro", bar_offset=0,
                  density_scale=1.00, transforms=[]),
}


def build_reuse_plan(sections: Sequence) -> List[ReusePlan]:
    """按曲式阶段产出每段的复用决策。

    ``sections`` 只需有 ``index`` / ``stage`` / ``bars`` 三个属性（``ArrangementSection``）。
    同素材的 ``sample_bars`` 取该素材下所有段落的**最大**小节数——基准段要一次
    弹够，复用段只是从里面截窗口。
    """
    material_bars: Dict[str, int] = {}
    for sec in sections:
        spec = _REUSE_MAP.get(str(sec.stage))
        if spec is None:
            continue
        mat = spec["material"]
        material_bars[mat] = max(material_bars.get(mat, 0), int(sec.bars))

    plans: List[ReusePlan] = []
    for sec in sections:
        stage = str(sec.stage)
        spec = _REUSE_MAP.get(stage) or dict(source="self", material=stage, bar_offset=0,
                                             density_scale=1.0, transforms=[])
        material = spec["material"]
        plans.append(ReusePlan(
            section_index=int(sec.index), stage=stage, source=spec["source"],
            transforms=list(spec["transforms"]), material=material,
            bar_offset=int(spec["bar_offset"]), density_scale=float(spec["density_scale"]),
            bars=int(sec.bars), sample_bars=int(material_bars.get(material, int(sec.bars))),
        ))
    return plans


def material_sample_bars(plans: Sequence[ReusePlan]) -> Dict[str, int]:
    """素材 → 需要采样的小节数（同素材取最大）。"""
    out: Dict[str, int] = {}
    for rp in plans:
        out[rp.material] = max(out.get(rp.material, 0), int(rp.sample_bars or rp.bars))
    return out


# --------------------------------------------------------------------------- #
# 素材切片
# --------------------------------------------------------------------------- #
def _copy(e: NoteEvent, beat: Optional[float] = None, pitch: Optional[int] = None,
          duration: Optional[float] = None, velocity: Optional[int] = None) -> NoteEvent:
    """复制事件（NoteEvent 可变，复用素材绝不能被下游改写）。"""
    return NoteEvent(
        float(e.beat if beat is None else beat),
        int(e.pitch if pitch is None else pitch),
        float(e.duration if duration is None else duration),
        int(e.velocity if velocity is None else velocity),
        e.bus, e.voice,
    )


def slice_material(events: Sequence[NoteEvent], bars: int, bar_offset: int = 0,
                   ) -> List[NoteEvent]:
    """从素材里截 ``[bar_offset, bar_offset+bars)`` 这段窗口，并把 beat 归零。

    * 超出窗口的事件丢弃（素材比本段长是很正常的）；
    * 跨窗口边界的尾音截断到边界（不然后半段会盖住下一段）；
    * 返回的是新对象，不会污染素材缓存。
    """
    if bars <= 0:
        return []
    start = float(bar_offset) * BEATS_PER_BAR
    end = start + float(bars) * BEATS_PER_BAR
    out: List[NoteEvent] = []
    for e in events:
        if e.beat < start - 1e-6 or e.beat >= end - 1e-6:
            continue
        dur = min(float(e.duration), end - float(e.beat))
        out.append(_copy(e, beat=round(float(e.beat) - start, 4),
                         duration=round(max(0.05, dur), 4)))
    out.sort(key=lambda x: (x.beat, x.pitch))
    return out


# --------------------------------------------------------------------------- #
# 变换实现（每个都必须真实改变音频）
# --------------------------------------------------------------------------- #
def _rng(params: MusicalParams, bars: int, transform: str) -> random.Random:
    """确定性 RNG：同参数 + 同变换 + 同小节数 → 同结果（Gate2/曲式验收要求可复现）。"""
    key = (f"{getattr(params, 'style', '')}|{getattr(params, 'bpm', 0)}|"
           f"{float(getattr(params, 'density', 0.0)):.4f}|{int(bars)}|{transform}")
    return random.Random(hashlib.sha1(key.encode("utf-8")).hexdigest())


def _fold(pitch: int) -> int:
    """八度折叠：把超出 21..108 的音拉回合法音域。"""
    p = int(pitch)
    while p > PITCH_HI:
        p -= 12
    while p < PITCH_LO:
        p += 12
    return p


def transpose(events: Sequence[NoteEvent], semitones: int) -> List[NoteEvent]:
    """整体移调：音高 +N，音程结构完全不变；鼓组跳过（鼓键不是音高）。"""
    out: List[NoteEvent] = []
    for e in events:
        if e.voice == "drums":
            out.append(_copy(e))
            continue
        out.append(_copy(e, pitch=_fold(int(e.pitch) + int(semitones))))
    out.sort(key=lambda x: (x.beat, x.pitch))
    return out


def is_strong_beat(beat: float) -> bool:
    pos = round(float(beat) % BEATS_PER_BAR, 4)
    return any(abs(pos - s) < 0.05 for s in STRONG_BEATS)


def sparsify(events: Sequence[NoteEvent], keep_weak: float,
             params: MusicalParams, bars: int) -> List[NoteEvent]:
    """抽稀：强拍保留 92%，弱拍保留 ``keep_weak`` 比例（留白变多）。

    用**分层抽样**而不是独立伯努利：同样是「随机保留哪些」，但保留**数量**是
    确定的（``round(n·F)``）。独立伯努利在 30~40 个事件的段里标准差就有 8%，
    段内密度会随机漂到 25% 或 55%，「breath 做减法」的密度目标就不可复现了。

    强拍保留率 92% >= 80%（验收线），事件数下降 ≈ 8%·强拍占比 + (1-F)·弱拍占比。
    """
    keep_weak = max(0.0, min(1.0, float(keep_weak)))
    rng = _rng(params, bars, f"sparsify:{keep_weak}")
    strong = [e for e in events if is_strong_beat(e.beat)]
    weak = [e for e in events if not is_strong_beat(e.beat)]
    rng.shuffle(weak)
    rng.shuffle(strong)
    kept_strong = strong[:int(round(len(strong) * STRONG_KEEP))]
    kept_weak = weak[:int(round(len(weak) * keep_weak))]
    out = sorted(kept_strong + kept_weak, key=lambda e: (e.beat, e.pitch))
    return [_copy(e) for e in out]


def add_ghost_note(events: Sequence[NoteEvent], params: MusicalParams, bars: int,
                   role: str = "drums") -> List[NoteEvent]:
    """在弱拍插入低力度鼓点（ghost note）：每 2 小节 1~2 个，力度 40~60。

    只作用于**鼓声部**（``role != "drums"`` 时原样返回）：ghost note 是鼓手的
    碎点，塞进 lead/comp 会把鼓键当音高弹成噪音。

    落点从 ``GHOST_BEATS × GHOST_PITCHES`` 里随机挑**空位**（该拍位还没有鼓），
    这样每个 ghost 都是真正新增的事件，不会与既有鼓点重合。
    """
    rng = _rng(params, bars, "add_ghost_note")
    out: List[NoteEvent] = [_copy(e) for e in events]
    if str(role) != "drums":
        return out
    existing = {(round(float(e.beat), 3), int(e.pitch)) for e in out if e.voice == "drums"}
    pairs = max(1, (int(bars) + 1) // 2)          # 每 2 小节为一对
    added = 0
    for k in range(pairs):
        n = 1 if k % 2 == 0 else 2                # 一对里 1~2 个
        for j in range(n):
            bar = min(int(bars) - 1, k * 2 + (j % 2))
            if bar < 0:
                continue
            options = [(round(bar * BEATS_PER_BAR + pos, 4), int(pitch))
                       for pos in GHOST_BEATS for pitch in GHOST_PITCHES]
            rng.shuffle(options)
            chosen = None
            for beat, pitch in options:
                if (round(beat, 3), pitch) not in existing:
                    chosen = (beat, pitch)
                    break
            if chosen is None:                    # 该小节所有弱拍位都被占了
                continue
            beat, pitch = chosen
            existing.add((round(beat, 3), pitch))
            vel = rng.randint(GHOST_VELOCITY[0], GHOST_VELOCITY[1])
            out.append(NoteEvent(beat, pitch, 0.25, int(vel), "rhythm", role))
            added += 1
    out.sort(key=lambda x: (x.beat, x.pitch))
    return out


def apply_timbre_transform(timbre, style: str, role: str, params: MusicalParams,
                           seed: int = 0):
    """换音色：交给 ``TimbreOrchestrator`` 在同风格候选里换一个 program。

    不直接改 program 数字——候选池、频段避让、乐器族约束都在编排器里维护，
    这里只是「换一个与当前不同的同风格候选」。
    """
    from jazzamb.output.timbre_orchestrator import TimbreOrchestrator
    if timbre is None:
        return None
    orch = TimbreOrchestrator(seed=seed)
    return orch.assign(style or getattr(params, "style", "jp_club_jazz"), role,
                       float(getattr(params, "warmth", 0.6)),
                       float(getattr(params, "airiness", 0.55)),
                       0.85,
                       exclude_programs={int(timbre.program)})


#: 变换语法：``name`` / ``name:arg`` / ``name+arg`` / ``name-arg``
#: （``transpose+3`` 与 ``transpose:3`` 等价，``transpose-2`` = 下行 2 半音）
_TRANSFORM_RE = re.compile(r"^\s*([A-Za-z_]+)\s*(?:[:+]?\s*([+-]?\d+(?:\.\d+)?))?\s*$")


def parse_transform(transform: str) -> tuple:
    """把 ``"sparsify:0.45"`` / ``"transpose+3"`` 拆成 ``(name, float_arg|None)``。"""
    m = _TRANSFORM_RE.match(str(transform))
    if not m:
        return str(transform).strip(), None
    arg = m.group(2)
    return m.group(1), (float(arg) if arg is not None else None)


def apply_transform(events: Sequence[NoteEvent], transform: str,
                    params: MusicalParams, bars: int,
                    role: str = "drums") -> List[NoteEvent]:
    """套用一个变换（逐项实现）。

    支持：``transpose+N`` / ``sparsify:F`` / ``add_ghost_note`` / ``change_timbre``。
    ``change_timbre`` 是 program 级变换（事件流不变，音色由渲染层换，
    见 :func:`apply_timbre_transform`）；其余三个都在事件层真实改变音频。
    """
    name, arg = parse_transform(transform)

    if name == "transpose":
        return transpose(events, int(arg or 0))
    if name == "sparsify":
        return sparsify(events, float(arg if arg is not None else 0.5), params, bars)
    if name == "add_ghost_note":
        return add_ghost_note(events, params, bars, role=role)
    if name == "change_timbre":
        # program 级：事件不变，program 在渲染时由 apply_timbre_transform 换掉
        return [_copy(e) for e in events]
    print(f"[reuse] 未知变换 {transform!r}，已忽略", flush=True)
    return [_copy(e) for e in events]


def apply_transforms(events: Sequence[NoteEvent], transforms: Sequence[str],
                     params: MusicalParams, bars: int,
                     role: str = "drums") -> List[NoteEvent]:
    """依次套用变换列表。"""
    out: List[NoteEvent] = [_copy(e) for e in events]
    for t in transforms or []:
        out = apply_transform(out, t, params, bars, role=role)
    return out


# --------------------------------------------------------------------------- #
# 复读检测：音高 + 节奏联合指纹
# --------------------------------------------------------------------------- #
def fingerprint(events: Sequence[NoteEvent]) -> Counter:
    """(音高, 量化到 1/100 拍的落点) 多重集合——音高与节奏联合指纹。"""
    return Counter((int(e.pitch), round(float(e.beat), 2)) for e in events)


def fingerprint_similarity(a: Sequence[NoteEvent], b: Sequence[NoteEvent]) -> float:
    """两段事件的多重集余弦相似度（1.0 = 逐音重合，0 = 完全无关）。"""
    fa, fb = fingerprint(a), fingerprint(b)
    na, nb = sum(fa.values()), sum(fb.values())
    if not na or not nb:
        return 0.0
    inter = sum((fa & fb).values())
    return round(inter / math.sqrt(na * nb), 4)


def similarity_report(a: Sequence[NoteEvent], b: Sequence[NoteEvent]) -> dict:
    """联合指纹 + 纯音高 + 纯节奏三个口径，便于判断「是不是原样重播」。"""
    fa, fb = fingerprint(a), fingerprint(b)
    na, nb = sum(fa.values()), sum(fb.values())
    joint = fingerprint_similarity(a, b)
    pa = Counter(p for p, _ in fa.elements())
    pb = Counter(p for p, _ in fb.elements())
    ra = Counter(t for _, t in fa.elements())
    rb = Counter(t for _, t in fb.elements())
    pitch_sim = (sum((pa & pb).values()) / math.sqrt(sum(pa.values()) * sum(pb.values()))
                 if pa and pb else 0.0)
    rhythm_sim = (sum((ra & rb).values()) / math.sqrt(sum(ra.values()) * sum(rb.values()))
                  if ra and rb else 0.0)
    return dict(joint=joint, pitch=round(pitch_sim, 4), rhythm=round(rhythm_sim, 4),
                events_a=na, events_b=nb)


# --------------------------------------------------------------------------- #
# 审计与收益
# --------------------------------------------------------------------------- #
def reuse_savings(plans: Sequence[ReusePlan], seconds_per_bar: float = SEC_PER_BAR) -> dict:
    """复用收益：采样次数 / 采样小节数 / 估算节省的生成时间。"""
    plans = list(plans)
    total_bars = sum(int(rp.bars) for rp in plans)
    base_bars = sum(int(rp.sample_bars or rp.bars) for rp in plans if not rp.reuses)
    n_sections = len(plans)
    n_unique = sum(1 for rp in plans if not rp.reuses)
    baseline_sec = round(total_bars * float(seconds_per_bar), 1)
    actual_sec = round(base_bars * float(seconds_per_bar), 1)
    return dict(sections=n_sections, unique_materials=n_unique,
                total_bars=total_bars, sampled_bars=base_bars,
                saved_bars=total_bars - base_bars,
                baseline_sec=baseline_sec, actual_sec=actual_sec,
                saved_sec=round(baseline_sec - actual_sec, 1),
                saved_ratio=round((total_bars - base_bars) / total_bars, 4) if total_bars else 0.0)


def audit(plan, counts: Optional[Dict[int, dict]] = None,
          savings: Optional[dict] = None) -> str:
    """人类可读的复用审计表。

    Args:
        plan: ``List[ReusePlan]`` 或带 ``reuse_of`` 的 ``ArrangementPlan``。
        counts: ``{section_index: {"before": n, "after": n, ...}}`` 事件数变化，
            由调用方（生成器）统计后传入；不给则只打印决策。
        savings: :func:`reuse_savings` 的结果；不给则按 plan 现算。
    """
    plans = list(getattr(plan, "reuse_of", plan) or [])
    savings = savings or reuse_savings(plans)
    counts = counts or {}

    lines: List[str] = []
    lines.append("=" * 108)
    lines.append(f"段落复用审计（AABA）：{savings['sections']} 段 → "
                 f"{savings['unique_materials']} 个唯一素材 · "
                 f"采样 {savings['sampled_bars']}/{savings['total_bars']} 小节")
    lines.append("=" * 108)
    header = (f"{'sec':<4}{'stage':<8}{'小节':<9}{'素材':<8}{'来源':<8}"
              f"{'变换':<52}{'事件数':<17}{'采样'}")
    lines.append(header)
    lines.append("-" * 108)
    for rp in plans:
        c = counts.get(rp.section_index) or {}
        before, after = c.get("before"), c.get("after")
        if before is None or after is None:
            ev_txt = "-"
        else:
            delta = after - before
            pct = (delta / before * 100.0) if before else 0.0
            ev_txt = f"{before}→{after} ({delta:+d}/{pct:+.0f}%)"
        tf = ", ".join(rp.transforms) if rp.transforms else "—"
        if rp.density_scale != 1.0:
            tf = f"{tf} ×density{rp.density_scale:.2f}"
        if rp.bar_offset:
            tf = f"{tf} @bar+{rp.bar_offset}"
        lines.append(
            f"{rp.section_index:<4}{rp.stage:<8}{f'{rp.bars}b':<9}"
            f"{rp.material:<8}{('self' if not rp.reuses else 'reuse'):<8}"
            f"{tf:<52}{ev_txt:<17}{'是' if not rp.reuses else '否'}")
    lines.append("-" * 108)
    lines.append(
        f"generate_full 调用：{savings['unique_materials']} 次（原 {savings['sections']} 次）"
        f" · 采样小节 {savings['sampled_bars']}（原 {savings['total_bars']}，"
        f"省 {savings['saved_bars']} 小节 ≈ {savings['saved_sec']}s / "
        f"{savings['saved_ratio'] * 100:.1f}%）"
        f" · 估算生成 {savings['baseline_sec']}s → {savings['actual_sec']}s")
    lines.append("=" * 108)
    return "\n".join(lines)

