# -*- coding: utf-8 -*-
"""动态音色分配与乐手接力（TimbreOrchestrator）。

废除「各轨写死单一 GM Program」：
  - StyleTimbrePalette：style × role 的合法音色池（含 gain 微调与音色标签）
  - TimbreOrchestrator.assign_all：按 warmth/airiness/energy 选音色，并做频段避让
    （comp 与 lead 不能同一 program，避免糊在一起）
  - relay_decision：只在曲式边界按概率让 lead 换乐器（乐手接力），乐句中途不换
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Timbre:
    program: int
    name: str
    gain: float = 1.0
    tags: Tuple[str, ...] = ()


# ---- 风格 × 声部 音色调色板（全部为 GM 标准 program，GeneralUser GS 覆盖）----
PALETTES: Dict[str, Dict[str, List[Timbre]]] = {
    "jp_club_jazz": {
        "lead": [
            Timbre(59, "Muted Trumpet", 0.95, ("warm", "intimate")),
            Timbre(73, "Flute", 0.90, ("airy", "bright")),
            Timbre(66, "Tenor Sax", 0.92, ("warm", "bright")),
            Timbre(65, "Alto Sax", 0.88, ("warm",)),
            Timbre(11, "Vibraphone", 0.85, ("airy", "bright")),
        ],
        "comp": [
            Timbre(4, "Rhodes EP", 0.88, ("warm", "modern")),
            Timbre(5, "Wurlitzer EP", 0.85, ("warm", "bright")),
            Timbre(0, "Acoustic Piano", 0.80, ("warm", "natural")),
            Timbre(89, "Warm Pad", 0.55, ("warm", "airy")),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.60, ("warm", "airy")),
            Timbre(94, "Halo Pad", 0.55, ("airy", "bright")),
            Timbre(95, "Sweep Pad", 0.50, ("airy",)),
        ],
        "bass": [
            Timbre(33, "Finger Bass", 0.92, ("warm", "modern")),
            Timbre(32, "Acoustic Bass", 0.90, ("warm", "natural")),
        ],
        "drums": [Timbre(0, "Drum Kit", 1.0, ("natural",))],
    },
    "us_swing": {
        "lead": [
            Timbre(66, "Tenor Sax", 0.95, ("warm", "bright")),
            Timbre(56, "Trumpet", 0.92, ("bright",)),
            Timbre(11, "Vibraphone", 0.85, ("airy", "bright")),
            Timbre(0, "Acoustic Piano", 0.80, ("warm", "natural")),
        ],
        "comp": [
            Timbre(0, "Acoustic Piano", 0.85, ("warm", "natural")),
            Timbre(26, "Jazz Guitar", 0.80, ("warm",)),
        ],
        "pad": [Timbre(89, "Warm Pad", 0.45, ("warm", "airy"))],
        "bass": [Timbre(32, "Acoustic Bass", 0.95, ("warm", "natural"))],
        "drums": [Timbre(0, "Drum Kit", 1.0, ("natural",))],
    },
    "bossa_lounge": {
        "lead": [
            Timbre(73, "Flute", 0.90, ("airy", "bright")),
            Timbre(11, "Vibraphone", 0.85, ("airy",)),
            Timbre(65, "Alto Sax", 0.85, ("warm",)),
        ],
        "comp": [
            Timbre(24, "Nylon Guitar", 0.85, ("warm", "natural")),
            Timbre(4, "Rhodes EP", 0.82, ("warm", "modern")),
        ],
        "pad": [Timbre(89, "Warm Pad", 0.55, ("warm", "airy"))],
        "bass": [Timbre(32, "Acoustic Bass", 0.90, ("warm", "natural"))],
        "drums": [Timbre(0, "Drum Kit", 0.95, ("natural",))],
    },
    "modal_nocturne": {
        "lead": [
            Timbre(73, "Flute", 0.85, ("airy",)),
            Timbre(59, "Muted Trumpet", 0.85, ("warm", "intimate")),
        ],
        "comp": [
            Timbre(4, "Rhodes EP", 0.80, ("warm", "modern")),
            Timbre(0, "Acoustic Piano", 0.75, ("warm",)),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.65, ("warm", "airy")),
            Timbre(94, "Halo Pad", 0.60, ("airy", "bright")),
        ],
        "bass": [Timbre(32, "Acoustic Bass", 0.85, ("warm",))],
        "drums": [Timbre(0, "Drum Kit", 0.85, ("natural",))],
    },
}

ROLES = ("lead", "comp", "pad", "bass", "drums")


def _score(t: Timbre, warmth: float, airiness: float, energy: float, rng: random.Random) -> float:
    s = 0.0
    if "warm" in t.tags:
        s += warmth * 0.9
    if "bright" in t.tags:
        s += energy * 0.8
    if "airy" in t.tags:
        s += airiness * 0.9
    if "intimate" in t.tags:
        s += (1.0 - energy) * 0.5
    if "natural" in t.tags:
        s += 0.15
    if "modern" in t.tags:
        s += 0.10
    return s + rng.uniform(0.0, 0.12)


class TimbreOrchestrator:
    """按风格/情绪/曲式分配音色，并在曲式边界做乐手接力。"""

    def __init__(self, seed: Optional[int] = None):
        self.rng = random.Random(seed)
        self.history: List[dict] = []

    # ---------------- 单角色选择 ----------------
    def assign(self, style: str, role: str, warmth: float = 0.5, airiness: float = 0.5,
               energy: float = 0.5, exclude_programs: Optional[set] = None) -> Timbre:
        pool = PALETTES.get(style, PALETTES["jp_club_jazz"]).get(role) or PALETTES["jp_club_jazz"]["lead"]
        cands = [t for t in pool if not exclude_programs or t.program not in exclude_programs]
        if not cands:
            cands = list(pool)
        return max(cands, key=lambda t: _score(t, warmth, airiness, energy, self.rng))

    # ---------------- 全声部分配（频段避让） ----------------
    def assign_all(self, style: str, warmth: float = 0.5, airiness: float = 0.5,
                   energy: float = 0.5, prev: Optional[Dict[str, Timbre]] = None) -> Dict[str, Timbre]:
        """先定 comp，再让 lead 避开 comp 的 program；其余固定角色按池选。"""
        comp = self.assign(style, "comp", warmth, airiness, energy)
        lead = self.assign(style, "lead", warmth, airiness, energy,
                           exclude_programs={comp.program})
        result: Dict[str, Timbre] = {
            "comp": comp,
            "lead": lead,
            "pad": self.assign(style, "pad", warmth, airiness, energy),
            "bass": self.assign(style, "bass", warmth, airiness, energy),
            "drums": self.assign(style, "drums", warmth, airiness, energy),
        }
        # 连续性：若 prev 存在，非 lead 角色尽量保持（避免每段乱换）
        if prev:
            for role in ("comp", "pad", "bass", "drums"):
                if role in prev:
                    result[role] = prev[role]
        self.history.append({r: t.name for r, t in result.items()})
        return result

    # ---------------- 乐手接力（仅曲式边界） ----------------
    def relay_decision(self, state: str, bar_index: int, probability: float = 0.30) -> bool:
        """只在 GROOVE_LOOP 开始 / VARIATION_IMPROV 入口 / TRANSITION 处按概率接力。"""
        if state not in ("GROOVE_LOOP", "VARIATION_IMPROV", "TRANSITION"):
            return False
        return self.rng.random() < probability

    def relay_lead(self, style: str, current: Timbre, warmth: float, airiness: float,
                   energy: float) -> Timbre:
        """换一个与当前不同的 lead 音色。"""
        pool = PALETTES.get(style, PALETTES["jp_club_jazz"])["lead"]
        cands = [t for t in pool if t.program != current.program]
        if not cands:
            return current
        return max(cands, key=lambda t: _score(t, warmth, airiness, energy, self.rng))

    # ---------------- 动机-音色绑定 ----------------
    def assign_for_motif(self, motif_id: str, style: str, warmth: float, airiness: float,
                         energy: float, long_context) -> Timbre:
        """同一动机必须沿用已绑定音色（禁止换音色重复同一乐句）。"""
        bound = long_context.timbre_for_motif(motif_id)
        if bound:
            for t in PALETTES.get(style, PALETTES["jp_club_jazz"])["lead"]:
                if t.name == bound:
                    return t
        t = self.assign(style, "lead", warmth, airiness, energy)
        long_context.bind_timbre(motif_id, t.name)
        return t

    def maybe_relay(self, long_context, bar: int, state: str, current_lead: Timbre,
                    style: str, warmth: float, airiness: float, energy: float,
                    is_new_motif: bool, cooldown_bars: int = 16) -> Tuple[Timbre, bool]:
        """只有「新动机引入」或「风格切换 TRANSITION」+ 冷却期满才接力；已有动机绝不换音色。"""
        is_style_transition = (state == "TRANSITION")
        if not (is_new_motif or is_style_transition):
            return current_lead, False
        if not long_context.relay_allowed(bar, cooldown_bars=cooldown_bars,
                                          is_new_motif=is_new_motif,
                                          is_stage_boundary=is_style_transition):
            return current_lead, False
        new = self.relay_lead(style, current_lead, warmth, airiness, energy)
        if new.program == current_lead.program:
            return current_lead, False
        long_context.mark_relay(bar, current_lead.name, new.name)
        return new, True

    # ---------------- 校验 ----------------
    def validate_programs(self) -> List[str]:
        """检查所有 palette program 在 GM 0~127 范围内（GeneralUser GS 全覆盖）。"""
        bad = []
        for style, roles in PALETTES.items():
            for role, pool in roles.items():
                for t in pool:
                    if not (0 <= t.program <= 127):
                        bad.append(f"{style}/{role}/{t.name}: program {t.program} 越界")
        return bad

    def summary(self) -> dict:
        return dict(history=self.history[-4:], programs_ok=not self.validate_programs())
