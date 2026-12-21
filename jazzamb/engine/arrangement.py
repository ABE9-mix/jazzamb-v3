# -*- coding: utf-8 -*-
"""整曲演奏结构先行（Arrangement Plan）与批量片段生成。

流程：
  1. build_arrangement(style, params, total_bars) → ArrangementPlan
     —— 按 SongArc 的 6 阶段，规划每段的活动声部、高光角色、密度、lead 引入偏移；
        同时产出 ``reuse_of``（P1-2 段落复用决策：哪段复用哪个素材、套哪些变换）
  2. ArrangementGenerator.batch_generate(plan) → 生成各段各角色 NoteEvent + 渲染 stem WAV
     —— 「先定演奏结构，再生成所需片段」，播放阶段只调度不推理

段落复用（P1-2 / AABA）：
  6 段曲式只采样 4 次（intro / A / B / outro）。``build`` 是 A 的基准段，
  ``breath`` 复用 A 的素材做稀疏化；``peak`` 是 B 的基准段，``build2`` 复用 B 的
  素材做变奏（移调 + ghost note + 换音色）。同源段落**只采样一次**，复用段拿到
  基准段的成品事件后再套变换（见 ``jazzamb/engine/section_reuse.py``）。
  采样次数：``generate_full`` 6 → 4，采样小节 72 → 50。
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE, "src"))

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.harmony import alt_progression_id
from jazzamb.engine.song_arc import SongArc
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.lead import generate_lead
from jazzamb.engine.section_reuse import (
    ReusePlan,
    apply_timbre_transform,
    apply_transforms,
    audit as reuse_audit,
    build_reuse_plan,
    material_sample_bars,
    reuse_savings,
    slice_material,
)
from jazzamb.core.stem_rack import ROLES, render_stem

OUT_DIR = os.path.join(BASE, "data", "segments", "stems")


@dataclass
class ArrangementSection:
    index: int
    stage: str
    bar_start: int
    bar_end: int
    active_roles: List[str]
    spotlight_role: Optional[str]
    density: float
    lead_intro_bars: int = 0     # lead 相对本段延迟引入的小节数
    #: P1-2 复用决策（素材来源 + 变换）；None 表示不做复用分析
    reuse: Optional[ReusePlan] = None

    @property
    def bars(self) -> int:
        return self.bar_end - self.bar_start + 1

    def to_dict(self) -> dict:
        out = dict(index=self.index, stage=self.stage,
                   bars=f"{self.bar_start}-{self.bar_end}", count=self.bars,
                   active_roles=self.active_roles, spotlight=self.spotlight_role,
                   density=round(self.density, 2), lead_intro_bars=self.lead_intro_bars)
        if self.reuse is not None:
            out["reuse_of"] = self.reuse.to_dict()
        return out


@dataclass
class ArrangementPlan:
    total_bars: int
    style: str
    params: MusicalParams
    sections: List[ArrangementSection]
    stems_needed: List[dict] = field(default_factory=list)
    #: P1-2 段落复用计划：每段一条 ReusePlan（与 sections 一一对应）
    reuse_of: List[ReusePlan] = field(default_factory=list)

    def section_at(self, bar: int) -> ArrangementSection:
        for s in self.sections:
            if s.bar_start <= bar <= s.bar_end:
                return s
        return self.sections[-1]

    def reuse_for(self, index: int) -> Optional[ReusePlan]:
        for rp in self.reuse_of:
            if rp.section_index == index:
                return rp
        return None

    def summary(self) -> dict:
        out = dict(total_bars=self.total_bars, style=self.style,
                   sections=[s.to_dict() for s in self.sections],
                   stem_count=len(self.stems_needed))
        if self.reuse_of:
            out["reuse"] = [rp.to_dict() for rp in self.reuse_of]
            out["reuse_savings"] = reuse_savings(self.reuse_of)
        return out


# 各阶段的角色配置
_STAGE_ROLES = {
    "intro":  (["pad", "comp"], 0),
    "build":  (["lead", "pad", "comp", "bass", "drums"], 2),
    "peak":   (["lead", "comp", "bass", "drums", "pad"], 0),
    "breath": (["pad", "comp"], 0),
    "build2": (["lead", "comp", "bass", "drums", "pad"], 0),
    "outro":  (["lead", "pad", "comp", "bass"], 2),
}


def build_arrangement(style: str, params: MusicalParams, total_bars: int = 72) -> ArrangementPlan:
    arc = SongArc(total_bars)
    sections: List[ArrangementSection] = []
    for i, st in enumerate(arc.stages):
        roles, lead_intro = _STAGE_ROLES.get(st.name, (["pad", "comp"], 2))
        spotlight = "lead" if st.name == "peak" else None
        sections.append(ArrangementSection(
            index=i, stage=st.name, bar_start=st.bar_start, bar_end=st.bar_end,
            active_roles=list(roles), spotlight_role=spotlight,
            density=round(arc.density_at(st.bar_start), 3), lead_intro_bars=lead_intro))

    # [P1-2] 段落复用：6 段 → 4 个唯一素材（intro / A / B / outro）
    reuse_of = build_reuse_plan(sections)
    for sec, rp in zip(sections, reuse_of):
        sec.reuse = rp

    stems_needed = []
    for s in sections:
        for role in s.active_roles:
            stems_needed.append(dict(section=s.index, stage=s.stage, role=role,
                                     bars=s.bars, density=s.density,
                                     spotlight=(role == s.spotlight_role)))
    return ArrangementPlan(total_bars=total_bars, style=style, params=params,
                           sections=sections, stems_needed=stems_needed,
                           reuse_of=reuse_of,
                           )
    # 注：stems_needed 在 dataclass 默认工厂后才赋值，此处返回前已构造


#: 稀疏保护阈值：Transformer 某声部事件数必须 >= 小节数 * 该值，否则回落 RAG。
#: 依据：实测 18 小节产出 drums 150 / bass 38 / comp 72 / pad 60 / lead 45；
#: 正常声部每小节至少 1 个事件，低于此值说明模型这一段基本没弹该声部。
MIN_EVENTS_PER_BAR = 1.0

#: 模型单次 generate_full 的**素材容量**：实测约 7 小节（16 小节请求里音符只到
#: beat 27 左右就 EOS，之后是静音）。超过这个跨度的小节模型不会继续弹，必须用
#: RAG 补齐，否则整段后半会静音（P0-2 之前 comp/pad 就有这个洞）。
MODEL_CONTENT_BARS_HINT = 7
#: 覆盖率（有音符的小节 / 本段小节数）达到该比例就认为模型弹满了，不再补
COVERAGE_OK_RATIO = 0.85

#: generate_full 覆盖的声部（与 transformer_backend._VOICE_BUS 一致）
_FULL_VOICES = ("drums", "bass", "comp", "pad", "lead")


class ArrangementGenerator:
    """按 ArrangementPlan 批量生成并渲染 stems（先结构、后生成）。"""

    def __init__(self, plan: ArrangementPlan, seed: Optional[int] = None,
                 backend: str = "rag"):
        self.plan = plan
        self.seed = seed
        self.backend = backend
        self.rng = __import__("random").Random(seed)
        # generate_full 结果缓存：``(section index, bars)`` → 五声部事件。
        # [P1-2] 同源段落共用**基准段**的键：build/peak 采样一次，breath/build2
        # 命中缓存（缓存里存的是基准段采样时的小节数，够长即可裁窗口）。
        self._last_full: Dict[tuple, Dict[str, List[NoteEvent]]] = {}
        self._user_melody_cache: Optional[bool] = None
        self._batch_attempted: bool = False
        # 每个 (section index, role) 实际使用的来源标记：transformer / rag
        # （复用段沿用基准段的真实来源，保证 serve 的占比统计口径不变）
        self.stem_sources: Dict[tuple, str] = {}
        # 每个 (section index, role) 的来源细节：events / fallback（empty|sparse|off）
        self.stem_details: Dict[tuple, dict] = {}
        # 真正触发过模型的次数（缓存/复用命中不计），用于验收「不增加采样次数」
        self.full_sample_count = 0

        # ---- P1-2 复用索引（init 时一次算好，热路径只查表） ----
        self._reuse_by_index: Dict[int, ReusePlan] = {
            int(rp.section_index): rp for rp in (plan.reuse_of or [])}
        #: 素材 → 基准段（source == "self" 的那一段）
        self._base_sections: Dict[str, ArrangementSection] = {}
        #: 段 index → 该段所属素材需要采样的小节数
        self._sample_bars: Dict[int, int] = {}
        #: 复用段 index → 基准段的缓存键（用于直接命中 _last_full）
        self._base_full_key: Dict[int, tuple] = {}
        #: (material, role) → 基准段的成品事件（复用段的素材来源）
        self._material_events: Dict[tuple, List[NoteEvent]] = {}
        #: (section index, role) → 变奏段换掉的音色
        self._timbre_overrides: Dict[tuple, object] = {}
        self._build_reuse_index()
        os.makedirs(OUT_DIR, exist_ok=True)

    # ---------------------------------------------------------------- 复用索引
    def _build_reuse_index(self) -> None:
        """预计算复用索引：素材 → 基准段、每段采样小节数、复用段的缓存键。"""
        if not self.plan.reuse_of:
            return
        bars_map = material_sample_bars(self.plan.reuse_of)
        for sec in self.plan.sections:
            rp = self._reuse_by_index.get(int(sec.index))
            if rp is None:
                continue
            self._sample_bars[int(sec.index)] = int(bars_map.get(rp.material, sec.bars))
            if not rp.reuses:
                self._base_sections[rp.material] = sec
        for sec in self.plan.sections:
            rp = self._reuse_by_index.get(int(sec.index))
            if rp is None or not rp.reuses:
                continue
            base = self._base_sections.get(rp.material)
            if base is not None:
                self._base_full_key[int(sec.index)] = (
                    int(base.index), int(self._sample_bars.get(int(base.index), base.bars)))

    def reset_reuse_cache(self) -> None:
        """清空复用相关缓存（每轮批量生成前调用，避免拿到上一轮的素材）。"""
        self._last_full.clear()
        self.stem_sources.clear()
        self.stem_details.clear()
        self._material_events.clear()
        self._timbre_overrides.clear()
        self.full_sample_count = 0

    # ---------------------------------------------------------------- 采样
    def _try_batch_sample(self) -> Optional[dict]:
        """[P2] 把所有「需要真实采样」的段落一次性批量生成。

        返回 ``self._last_full``（成功）或 ``None``（后端不支持 / 失败 / 只有 1 段）。
        P1-2 已经把复用段排除在采样之外，所以这里通常只有 3~4 段。
        """
        if self.backend != "transformer":
            return None
        # 需要采样的段：不在 _base_full_key 里（复用段）的段
        targets = []
        seen_base = set(self._base_full_key.values())
        for sec in self.plan.sections:
            idx = int(sec.index)
            if idx in self._base_full_key:      # 复用段不采样
                continue
            bars = int(self._sample_bars.get(idx, sec.bars))
            targets.append((idx, sec.bars, bars))
        # 去重（同一 (bars) 只采一次，多个段共享）
        uniq = {}
        for idx, sec_bars, bars in targets:
            uniq.setdefault(bars, []).append((idx, sec_bars))
        if len(uniq) <= 1:
            return None                          # 单段批量没意义
        try:
            from jazzamb.engine.transformer_backend import TransformerBackend
            backend = TransformerBackend.instance()
            if not hasattr(backend, "generate_full_batch"):
                return None
            bars_list = list(uniq.keys())
            rows, info = backend.generate_full_batch(self.plan.params, bars_list, seed=self.seed)
            if not rows or len(rows) != len(bars_list):
                return None
            for bars, voices in zip(bars_list, rows):
                for idx, sec_bars in uniq[bars]:
                    self._last_full[(idx, sec_bars)] = voices
            self.full_sample_count += len(bars_list)
            print(f"[arrange] 批量采样: {len(bars_list)} 批 / {len(targets)} 段 "
                  f"bars={bars_list} batch_ms={int(info.get('model_ms', 0))}", flush=True)
            return self._last_full
        except Exception as e:
            print(f"[arrange] 批量采样失败，退回逐段: {type(e).__name__}: {e}", flush=True)
            return None

    def _full_voices(self, sec: ArrangementSection) -> Optional[Dict[str, List[NoteEvent]]]:
        """取本段 generate_full 的整段多声部结果（带缓存，失败也缓存空结果）。

        [P1-2] 同源段落只**采样一次**：``breath`` 直接复用 ``build`` 的采样结果，
        ``build2`` 复用 ``peak`` 的。复用段不触发模型，``full_sample_count`` 因此
        是 4（6 段 → 4 个唯一素材）而不是 6。
        """
        if self.backend != "transformer":
            return None
        key = (sec.index, sec.bars)
        if key in self._last_full:
            return self._last_full[key]
        # 复用段：直接命中基准段的缓存（不采样）
        base_key = self._base_full_key.get(int(sec.index))
        if base_key is not None and base_key in self._last_full:
            voices = self._last_full[base_key]
            self._last_full[key] = voices
            return voices
        bars = int(self._sample_bars.get(int(sec.index), sec.bars))

        # [P2] 批量采样：第一次进入时把「所有需要采样的段」一次喂给模型。
        # GPU 上单次 forward 极短、墙钟受 kernel launch 限制，batch 是最有效的杠杆
        # （实测 6 段: 逐段 63.5s → 批量 10.0s）。失败则退回逐段采样，不影响正确性。
        if not self._batch_attempted:
            self._batch_attempted = True
            hit = self._try_batch_sample()
            if hit is not None and key in self._last_full:
                return self._last_full[key]

        try:
            from jazzamb.engine.transformer_backend import TransformerBackend
            voices = TransformerBackend.instance().generate_full(self.plan.params, bars=bars)
        except Exception as e:
            print(f"[arrange] generate_full 失败，本段 RAG 兜底: {type(e).__name__}: {e}")
            voices = {v: [] for v in _FULL_VOICES}
        self.full_sample_count += 1
        # 失败也写缓存：否则同一段的各声部会各自重试一次昂贵采样
        self._last_full[key] = voices
        return voices

    def _transformer_voice(self, sec: ArrangementSection, role: str,
                           full: Optional[Dict[str, List[NoteEvent]]]
                           ) -> Optional[List[NoteEvent]]:
        """取本段该声部的 Transformer 事件；为空或过稀疏时返回 None（交给 RAG）。

        稀疏保护：声部事件数 < 小节数 * MIN_EVENTS_PER_BAR 视为「模型这段基本
        没弹这个声部」，回落 RAG，避免拿到一两颗音就渲染出大片空白。
        """
        if not full:
            return None
        events = full.get(role) or []
        if not events:
            self.stem_details.setdefault((sec.index, role), {})["fallback"] = "empty"
            return None
        need = sec.bars * MIN_EVENTS_PER_BAR
        if len(events) < need:
            self.stem_details.setdefault((sec.index, role), {})["fallback"] = "sparse"
            return None
        return events

    def _polish_lead(self, lead: List[NoteEvent], sec: ArrangementSection) -> List[NoteEvent]:
        """lead 旋律审美优化：和弦咬合 + 轮廓 + 动机呼应 + 律动对齐。"""
        from jazzamb.engine.melody_polish import MelodyPolisher
        # 用 _section_params(sec)：和弦锚定必须跟本段实际的和声方向一致（peak 走 alt）
        lead = MelodyPolisher(self._section_params(sec), sec.bars,
                              seed=self.rng.randint(0, 10 ** 6)).process(lead)
        if sec.spotlight_role == "lead":
            lead = [NoteEvent(n.beat, n.pitch, n.duration, min(127, int(n.velocity * 1.15)),
                              n.bus, n.voice) for n in lead]
        return lead

    # ---------------------------------------------------------------- RAG 兜底
    def _section_params(self, sec: ArrangementSection) -> MusicalParams:
        """本段 RAG 兜底用的参数：复用段按 ``density_scale`` 降密度（breath 做减法）。

        和声方向（deterministic）：基准段里只有 peak（B 段）换该风格的 alt 进行池，
        其余段保持 core；复用段（breath/build2）只套基准段素材的变换，不重新分配方向。
        """
        rp = self._reuse_by_index.get(int(sec.index))
        scale = float(getattr(rp, "density_scale", 1.0) or 1.0) if rp is not None else 1.0
        p = self.plan.params
        direction = alt_progression_id(p.style) if sec.stage == "peak" else "core"
        base = replace(p, progression_id=direction)
        if abs(scale - 1.0) < 1e-6:
            return base
        return replace(base, density=max(0.05, min(1.0, float(p.density) * scale)))

    def _rag_rhythm(self, sec: ArrangementSection, role: str) -> List[NoteEvent]:
        """RAG 节奏/和声层：drums/bass 常驻，comp/pad 兜底。"""
        rp = self._reuse_by_index.get(int(sec.index))
        scale = float(getattr(rp, "density_scale", 1.0) or 1.0) if rp is not None else 1.0
        rh = generate_rhythm_harmony(self._section_params(sec), sec.bars,
                                     improv=(sec.stage in ("peak", "build2")),
                                     density_scale=sec.density * scale)
        return [e for e in rh if e.voice == role]

    def _covered_bars(self, events: List[NoteEvent], bars: int) -> set:
        """事件覆盖到的小节号集合（只算本段范围内）。"""
        return {int(e.beat // 4) for e in events if 0 <= e.beat < bars * 4}

    def _gap_fill(self, sec: ArrangementSection, role: str,
                  tf_events: List[NoteEvent]) -> tuple:
        """模型没弹到的小节用 RAG 补齐（**不增加采样次数**，纯规则生成）。

        返回 ``(events, detail)``；detail 记录覆盖小节数与补齐小节数，供
        ``stem_details`` / 验收脚本统计。覆盖率 >= COVERAGE_OK_RATIO 时原样返回。
        """
        bars = sec.bars
        covered = self._covered_bars(tf_events, bars)
        need = max(1, int(round(bars * COVERAGE_OK_RATIO)))
        if len(covered) >= need:
            return list(tf_events), dict(covered_bars=len(covered), gap_bars=0)
        rag = self._rag_rhythm(sec, role)
        fill = [e for e in rag if int(e.beat // 4) not in covered]
        merged = list(tf_events) + fill
        merged.sort(key=lambda e: e.beat)
        return merged, dict(covered_bars=len(covered), gap_bars=bars - len(covered))

    # ---------------------------------------------------------------- 事件
    def _events_for(self, sec: ArrangementSection, role: str) -> List[NoteEvent]:
        """本段本声部的事件。

        复用段（``breath`` / ``build2``）不重新生成，而是拿基准段的成品事件
        截窗口后再套变换；基准段（``build`` / ``peak``）的成品会被缓存给复用段。
        同一段重复调用返回同一份素材（幂等），``rng`` 不会被重复推进。
        """
        rp = self._reuse_by_index.get(int(sec.index))
        if rp is not None and rp.reuses:
            return self._reused_events(sec, role, rp)
        if rp is not None and (rp.material, role) in self._material_events:
            # 基准段成品已经生成过：直接给同一份（验收脚本会重复取同一段做对比）
            return self._material_events[(rp.material, role)]
        events = self._base_events(sec, role)
        if rp is not None:
            # 基准段成品留档：同源段落只采样一次，复用段从这里取素材
            self._material_events[(rp.material, role)] = events
        return events

    def _user_melody_ready(self) -> bool:
        """是否已有「可用的用户旋律动机」（快照优先）。

        缓存一次：同一轮 batch_generate 里段很多，不要每次都读盘。
        """
        if self._user_melody_cache is not None:
            return self._user_melody_cache
        ready = False
        try:
            from jazzamb.engine.motif_bank import get_motif_theme
            ready = get_motif_theme() is not None
        except Exception:
            ready = False
        self._user_melody_cache = ready
        if ready:
            print("[arrange] 检测到用户旋律动机 → lead 走 RAG（尊重用户输入）", flush=True)
        return ready

    def _base_events(self, sec: ArrangementSection, role: str) -> List[NoteEvent]:
        """基准段/独立段的生成逻辑（P0-2：五个声部全段优先 Transformer）。"""
        p = self._section_params(sec)   # 含本段和声方向（peak → alt）
        bars = sec.bars
        # P0-2：五个声部全部优先用 generate_full 的产出。仍然每段只采样一次
        # （_full_voices 按 (段, 小节数) 缓存），第二个及之后的声部命中缓存。
        full = self._full_voices(sec)
        detail = self.stem_details.setdefault((sec.index, role), {})

        if role == "lead":
            # 用户意图优先：确认过的旋律动机必须能被听见。
            # Transformer 的 lead 是"模型即兴"，会覆盖掉用户动机；所以一旦有已确认
            # 的用户旋律，lead 一律走 RAG（generate_lead 内部以用户动机为主题）。
            if self._user_melody_ready():
                lead = generate_lead(p, bars, seed=self.rng.randint(0, 10 ** 6))
                self.stem_sources[(sec.index, role)] = "rag_user_motif"
                detail["events"] = len(lead)
                detail["user_motif"] = True
                return self._polish_lead(lead, sec)
            # 没有用户旋律：全段优先用 Transformer 的 lead（空/稀疏则 RAG）
            ev = self._transformer_voice(sec, "lead", full)
            if ev is not None:
                merged, fill_info = self._gap_fill(sec, "lead", ev)
                self.stem_sources[(sec.index, role)] = "transformer"
                detail.update(fill_info)
                detail["events"] = len(merged)
                return self._polish_lead(merged, sec)
            lead = generate_lead(p, bars, seed=self.rng.randint(0, 10 ** 6))
            self.stem_sources[(sec.index, role)] = "rag"
            detail["events"] = len(lead)
            return self._polish_lead(lead, sec)

        # drums / bass / comp / pad：同样优先 Transformer，空或过稀疏则 RAG 兜底
        if role in _FULL_VOICES:
            ev = self._transformer_voice(sec, role, full)
            if ev is not None:
                merged, fill_info = self._gap_fill(sec, role, ev)
                self.stem_sources[(sec.index, role)] = "transformer"
                detail.update(fill_info)
                detail["events"] = len(merged)
                return merged

        self.stem_sources[(sec.index, role)] = "rag"
        rag_events = self._rag_rhythm(sec, role)
        detail["events"] = len(rag_events)
        return rag_events

    def _reused_events(self, sec: ArrangementSection, role: str,
                        rp: ReusePlan) -> List[NoteEvent]:
        """复用段：取基准段素材 → 截窗口 → 套变换（**不重新采样**）。"""
        base = self._base_sections.get(rp.material)
        key = (rp.material, role)
        material = self._material_events.get(key)
        if material is None:
            # 防御：plan 顺序被改过、基准段还没跑过时，现场按基准段规则补一份
            material = self._base_events(base, role) if base is not None else []
            self._material_events[key] = material
        sliced = slice_material(material, sec.bars, rp.bar_offset)
        out = apply_transforms(sliced, rp.transforms, self._section_params(sec), sec.bars,
                               role=role)
        # 来源沿用基准段的真实来源，serve 的 transformer 占比口径因此不变
        src = self.stem_sources.get((base.index, role), "rag") if base is not None else "rag"
        self.stem_sources[(sec.index, role)] = src
        covered = len(self._covered_bars(out, sec.bars))
        detail = self.stem_details.setdefault((sec.index, role), {})
        detail.update(dict(events=len(out), covered_bars=covered,
                           gap_bars=max(0, sec.bars - covered)))
        detail["reuse"] = dict(material=rp.material, source=rp.source,
                               transforms=list(rp.transforms), bar_offset=int(rp.bar_offset),
                               density_scale=round(float(rp.density_scale), 3),
                               events_before=len(sliced), events_after=len(out))
        return out

    # ---------------------------------------------------------------- 音色
    def _timbre_for(self, sec: ArrangementSection, role: str, timbres: dict):
        """本段本声部的音色：变奏段的 ``change_timbre`` 由编排器换一个同风格候选。"""
        rp = self._reuse_by_index.get(int(sec.index))
        if rp is None or "change_timbre" not in (rp.transforms or []):
            return timbres.get(role)
        key = (sec.index, role)
        if key not in self._timbre_overrides:
            base = timbres.get(role)
            new = apply_timbre_transform(base, self.plan.style, role, self.plan.params,
                                         seed=int(self.seed or 0) + int(sec.index) * 977)
            self._timbre_overrides[key] = new or base
            if base is not None and new is not None and new.program != base.program:
                print(f"[reuse] sec{sec.index:02d} {role} 换音色: "
                      f"{base.name}(prog {base.program}) → {new.name}(prog {new.program})",
                      flush=True)
            self.stem_details.setdefault((sec.index, role), {})["program"] = (
                new.program if new is not None else None)
        return self._timbre_overrides[key]

    # ---------------------------------------------------------------- 统计
    def _reuse_counts(self) -> Dict[int, dict]:
        """每段的「素材事件数 → 本段事件数」（审计表用）。"""
        counts: Dict[int, dict] = {}
        for sec in self.plan.sections:
            before = after = 0
            for role in sec.active_roles:
                d = self.stem_details.get((sec.index, role), {}) or {}
                r = d.get("reuse")
                if r:
                    before += int(r.get("events_before") or 0)
                    after += int(r.get("events_after") or 0)
                else:
                    n = int(d.get("events") or 0)
                    before += n
                    after += n
            counts[int(sec.index)] = dict(before=before, after=after,
                                          roles=len(sec.active_roles))
        return counts

    def reuse_audit_text(self, counts: Optional[Dict[int, dict]] = None) -> str:
        """人类可读的复用审计表（P1-2 验收项 1）。"""
        return reuse_audit(self.plan, counts if counts is not None else self._reuse_counts())

    def source_summary(self) -> dict:
        """统计各声部来源：``{"total": n, "transformer": n, "rag": n, "ratio": 0.x}``。"""
        counts = {"transformer": 0, "rag": 0}
        for source in self.stem_sources.values():
            counts[source] = counts.get(source, 0) + 1
        total = sum(counts.values())
        gap_bars = sum(int((d or {}).get("gap_bars") or 0) for d in self.stem_details.values())
        covered_bars = sum(int((d or {}).get("covered_bars") or 0) for d in self.stem_details.values())
        savings = (reuse_savings(self.plan.reuse_of) if self.plan.reuse_of
                   else dict(sections=len(self.plan.sections), unique_materials=len(self.plan.sections),
                             total_bars=0, sampled_bars=0, saved_bars=0,
                             baseline_sec=0.0, actual_sec=0.0, saved_sec=0.0, saved_ratio=0.0))
        return dict(total=total, transformer=counts.get("transformer", 0),
                    rag=counts.get("rag", 0),
                    ratio=round(counts.get("transformer", 0) / total, 4) if total else 0.0,
                    full_sample_count=self.full_sample_count,
                    covered_bars=covered_bars, gap_bars=gap_bars,
                    reused_sections=sum(1 for rp in (self.plan.reuse_of or []) if rp.reuses),
                    reuse_savings=savings)

    # ---------------------------------------------------------------- 批量生成
    def batch_generate(self) -> List[dict]:
        from jazzamb.output.timbre_orchestrator import TimbreOrchestrator
        # 每次批量生成重新采样：清掉上一轮缓存，避免重复调用 batch_generate 时拿到旧素材
        self.reset_reuse_cache()
        orch = TimbreOrchestrator(seed=self.seed)
        timbres = orch.assign_all(self.plan.style, self.plan.params.warmth,
                                  self.plan.params.airiness, 0.5)
        results = []
        for sec in self.plan.sections:
            for role in sec.active_roles:
                t0 = time.time()
                events = self._events_for(sec, role)
                name = f"sec{sec.index:02d}_{sec.stage}_{role}"
                out = os.path.join(OUT_DIR, name + ".wav")
                info = render_stem(role, events, sec.bars, self.plan.params.bpm, out,
                                   timbre=self._timbre_for(sec, role, timbres))
                info.update(section=sec.index, stage=sec.stage, bars=sec.bars,
                            source=self.stem_sources.get((sec.index, role), "rag"),
                            gen_ms=int((time.time() - t0) * 1000))
                results.append(info)
                reuse = (self.stem_details.get((sec.index, role), {}) or {}).get("reuse") or {}
                tag = (f" ← {reuse.get('material')}复用"
                       f"({reuse.get('events_before')}→{reuse.get('events_after')})"
                       if reuse else "")
                print(f"  stem {name:<28} bars={sec.bars:<2} events={info['events']:<3} "
                      f"source={info['source']:<11} render={info['gen_ms']}ms "
                      f"wav={info['seconds']}s{tag}")
        # [P1-2] 段落复用审计表（6 段各自的来源 + 变换 + 事件数变化）
        print(self.reuse_audit_text(), flush=True)
        return results
