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
        # generate_full 结果缓存：键 (section index, bars)，每段只采样一次，
        # drums / bass / comp / pad / lead 五个声部共享同一份模型输出，
        # 避免重复推理（P0-2 启用全部声部后采样次数**不变**）。
        self._last_full: Dict[tuple, Dict[str, List[NoteEvent]]] = {}
        # 每个 (section index, role) 实际使用的来源标记：transformer / rag
        self.stem_sources: Dict[tuple, str] = {}
        # 每个 (section index, role) 的来源细节：events / fallback（empty|sparse|off）
        self.stem_details: Dict[tuple, dict] = {}
        # 真正触发过模型的次数（缓存命中不计），用于验收「不增加采样次数」
        self.full_sample_count = 0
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

    def _events_for(self, sec: ArrangementSection, role: str) -> List[NoteEvent]:
        p = self.plan.params
        bars = sec.bars
        # P0-2：五个声部全部优先用 generate_full 的产出。仍然每段只采样一次
        # （_full_voices 按 (段, 小节数) 缓存），第二个及之后的声部命中缓存。
        full = self._full_voices(sec)
        detail = self.stem_details.setdefault((sec.index, role), {})

        if role == "lead":
            # 全段优先用 Transformer 的 lead（不再只 peak/build2），空/稀疏则 RAG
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

    def source_summary(self) -> dict:
        """统计各声部来源：``{"total": n, "transformer": n, "rag": n, "ratio": 0.x}``。"""
        counts = {"transformer": 0, "rag": 0}
        for source in self.stem_sources.values():
            counts[source] = counts.get(source, 0) + 1
        total = sum(counts.values())
        gap_bars = sum(int((d or {}).get("gap_bars") or 0) for d in self.stem_details.values())
        covered_bars = sum(int((d or {}).get("covered_bars") or 0) for d in self.stem_details.values())
        return dict(total=total, transformer=counts.get("transformer", 0),
                    rag=counts.get("rag", 0),
                    ratio=round(counts.get("transformer", 0) / total, 4) if total else 0.0,
                    full_sample_count=self.full_sample_count,
                    covered_bars=covered_bars, gap_bars=gap_bars)

    def batch_generate(self) -> List[dict]:
        from jazzamb.output.timbre_orchestrator import TimbreOrchestrator
        # 每次批量生成重新采样：清掉上一轮缓存，避免重复调用 batch_generate 时拿到旧素材
        self._last_full.clear()
        self.stem_sources.clear()
        self.stem_details.clear()
        self.full_sample_count = 0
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
