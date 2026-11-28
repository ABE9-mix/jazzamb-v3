# -*- coding: utf-8 -*-
"""整曲演奏结构先行（Arrangement Plan）与批量片段生成。

流程：
  1. build_arrangement(style, params, total_bars) → ArrangementPlan
     —— 按 SongArc 的 6 阶段，规划每段的活动声部、高光角色、密度、lead 引入偏移
  2. ArrangementGenerator.batch_generate(plan) → 生成各段各角色 NoteEvent + 渲染 stem WAV
     —— 「先定演奏结构，再生成所需片段」，播放阶段只调度不推理
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE, "src"))

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.song_arc import SongArc
from jazzamb.engine.rhythm import generate_rhythm_harmony
from jazzamb.engine.lead import generate_lead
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

    @property
    def bars(self) -> int:
        return self.bar_end - self.bar_start + 1

    def to_dict(self) -> dict:
        return dict(index=self.index, stage=self.stage,
                    bars=f"{self.bar_start}-{self.bar_end}", count=self.bars,
                    active_roles=self.active_roles, spotlight=self.spotlight_role,
                    density=round(self.density, 2), lead_intro_bars=self.lead_intro_bars)


@dataclass
class ArrangementPlan:
    total_bars: int
    style: str
    params: MusicalParams
    sections: List[ArrangementSection]
    stems_needed: List[dict] = field(default_factory=list)

    def section_at(self, bar: int) -> ArrangementSection:
        for s in self.sections:
            if s.bar_start <= bar <= s.bar_end:
                return s
        return self.sections[-1]

    def summary(self) -> dict:
        return dict(total_bars=self.total_bars, style=self.style,
                    sections=[s.to_dict() for s in self.sections],
                    stem_count=len(self.stems_needed))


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

    stems_needed = []
    for s in sections:
        for role in s.active_roles:
            stems_needed.append(dict(section=s.index, stage=s.stage, role=role,
                                     bars=s.bars, density=s.density,
                                     spotlight=(role == s.spotlight_role)))
    return ArrangementPlan(total_bars=total_bars, style=style, params=params,
                           sections=sections, stems_needed=stems_needed,
                           )
    # 注：stems_needed 在 dataclass 默认工厂后才赋值，此处返回前已构造


class ArrangementGenerator:
    """按 ArrangementPlan 批量生成并渲染 stems（先结构、后生成）。"""

    def __init__(self, plan: ArrangementPlan, seed: Optional[int] = None,
                 backend: str = "rag"):
        self.plan = plan
        self.seed = seed
        self.backend = backend
        self.rng = __import__("random").Random(seed)
        # generate_full 结果缓存：键 (section index, bars)，每段只采样一次，
        # comp / pad / lead 三个声部共享同一份模型输出，避免重复推理。
        self._last_full: Dict[tuple, Dict[str, List[NoteEvent]]] = {}
        # 每个 (section index, role) 实际使用的来源标记：transformer / rag
        self.stem_sources: Dict[tuple, str] = {}
        os.makedirs(OUT_DIR, exist_ok=True)

    def _full_voices(self, sec: ArrangementSection) -> Optional[Dict[str, List[NoteEvent]]]:
        """取本段 generate_full 的整段多声部结果（带缓存，失败也缓存空结果）。"""
        if self.backend != "transformer":
            return None
        key = (sec.index, sec.bars)
        if key in self._last_full:
            return self._last_full[key]
        try:
            from jazzamb.engine.transformer_backend import TransformerBackend
            voices = TransformerBackend.instance().generate_full(self.plan.params, bars=sec.bars)
        except Exception as e:
            print(f"[arrange] generate_full 失败，本段 RAG 兜底: {type(e).__name__}: {e}")
            voices = {v: [] for v in ("drums", "bass", "comp", "pad", "lead")}
        # 失败也写缓存：否则同一段的 comp/pad/lead 会各自重试一次昂贵采样
        self._last_full[key] = voices
        return voices

    def _polish_lead(self, lead: List[NoteEvent], sec: ArrangementSection) -> List[NoteEvent]:
        """lead 旋律审美优化：和弦咬合 + 轮廓 + 动机呼应 + 律动对齐。"""
        from jazzamb.engine.melody_polish import MelodyPolisher
        lead = MelodyPolisher(self.plan.params, sec.bars,
                              seed=self.rng.randint(0, 10 ** 6)).process(lead)
        if sec.spotlight_role == "lead":
            lead = [NoteEvent(n.beat, n.pitch, n.duration, min(127, int(n.velocity * 1.15)),
                              n.bus, n.voice) for n in lead]
        return lead

    def _rag_rhythm(self, sec: ArrangementSection, role: str) -> List[NoteEvent]:
        """RAG 节奏/和声层：drums/bass 常驻，comp/pad 兜底。"""
        rh = generate_rhythm_harmony(self.plan.params, sec.bars,
                                     improv=(sec.stage in ("peak", "build2")),
                                     density_scale=sec.density)
        return [e for e in rh if e.voice == role]

    def _events_for(self, sec: ArrangementSection, role: str) -> List[NoteEvent]:
        p = self.plan.params
        bars = sec.bars
        # 只有需要 Transformer 预填充的声部才触发整段采样：comp/pad 全段，
        # lead 仅高光段。每段最多一次，后续声部复用缓存。
        need_full = (role in ("comp", "pad")
                     or (role == "lead" and sec.stage in ("peak", "build2")))
        full = self._full_voices(sec) if need_full else None

        if role == "lead":
            # 高光段（peak/build2）优先用 generate_full 的 lead，空则 RAG
            use_tf = full is not None and sec.stage in ("peak", "build2")
            ev = full.get("lead") if use_tf else None
            if ev:
                self.stem_sources[(sec.index, role)] = "transformer"
                return self._polish_lead(ev, sec)
            lead = generate_lead(p, bars, seed=self.rng.randint(0, 10 ** 6))
            self.stem_sources[(sec.index, role)] = "rag"
            return self._polish_lead(lead, sec)

        # comp / pad：全段优先用 Transformer 预填充和声，某声部为空则 RAG 兜底
        if role in ("comp", "pad") and full is not None:
            ev = full.get(role) or []
            if ev:
                self.stem_sources[(sec.index, role)] = "transformer"
                return ev
        # drums / bass 保持 RAG；comp/pad 兜底同样走这里
        self.stem_sources[(sec.index, role)] = "rag"
        return self._rag_rhythm(sec, role)

    def batch_generate(self) -> List[dict]:
        from jazzamb.output.timbre_orchestrator import TimbreOrchestrator
        # 每次批量生成重新采样：清掉上一轮缓存，避免重复调用 batch_generate 时拿到旧素材
        self._last_full.clear()
        self.stem_sources.clear()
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
                                   timbre=timbres.get(role))
                info.update(section=sec.index, stage=sec.stage, bars=sec.bars,
                            source=self.stem_sources.get((sec.index, role), "rag"),
                            gen_ms=int((time.time() - t0) * 1000))
                results.append(info)
                print(f"  stem {name:<28} bars={sec.bars:<2} events={info['events']:<3} "
                      f"source={info['source']:<11} render={info['gen_ms']}ms wav={info['seconds']}s")
        return results
