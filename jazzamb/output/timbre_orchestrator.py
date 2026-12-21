# -*- coding: utf-8 -*-
"""动态音色分配与乐手接力（TimbreOrchestrator）。

废除「各轨写死单一 GM Program」：
  - StyleTimbrePalette：style × role 的合法音色池（含 gain 微调、音色标签与主选权重）
  - TimbreOrchestrator.assign_all：按 warmth/airiness/energy 选音色，并做频段避让
    （comp 与 lead 不能同一 program，避免糊在一起）
  - relay_decision：只在曲式边界按概率让 lead 换乐器（乐手接力），乐句中途不换

音色调色板约束（v5.10）：
  - comp 只放电钢/钢琴/吉他/风琴类，pad 类音色绝不进入 comp（Warm Pad 只属于 pad）
  - 每个 style × role 至少 2 个候选，便于情绪变化与乐手接力
  - Timbre.priority 是该音色在本风格本角色里的主选权重，保证默认分配稳定落在
    风格匹配的乐器上（jp comp→Rhodes/Wurli、jp lead→Muted Trumpet/Flute、
    us comp→Acoustic Piano、us lead→Tenor Sax）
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
    # 风格内主选权重：同角色里优先选高 priority 的音色；0 表示备选/接力用。
    priority: float = 0.0


# ---- 风格 × 声部 音色调色板（全部为 GM 标准 program，GeneralUser GS 覆盖）----
PALETTES: Dict[str, Dict[str, List[Timbre]]] = {
    "jp_club_jazz": {
        "lead": [
            Timbre(59, "Muted Trumpet", 0.95, ("horn", "warm", "intimate"), 2.20),
            Timbre(73, "Flute", 0.90, ("flute", "airy", "bright"), 2.10),
            Timbre(66, "Tenor Sax", 0.92, ("horn", "warm", "bright"), 0.30),
            Timbre(11, "Vibraphone", 0.85, ("vibes", "airy", "bright"), 0.20),
        ],
        "comp": [
            Timbre(4, "Rhodes EP", 0.88, ("ep", "warm", "modern"), 2.20),
            Timbre(5, "Wurlitzer EP", 0.85, ("ep", "warm", "bright"), 2.10),
            Timbre(0, "Acoustic Piano", 0.78, ("piano", "warm", "natural"), 0.20),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.60, ("pad", "warm", "airy"), 2.20),
            Timbre(94, "Halo Pad", 0.55, ("pad", "airy", "bright"), 1.90),
            Timbre(95, "Sweep Pad", 0.50, ("pad", "airy"), 0.60),
        ],
        "bass": [
            Timbre(33, "Finger Bass", 0.92, ("bass", "warm", "modern"), 2.10),
            Timbre(32, "Acoustic Bass", 0.90, ("bass", "warm", "natural"), 2.00),
        ],
        "drums": [
            Timbre(0, "Standard Kit", 1.00, ("drums", "natural"), 2.20),
            Timbre(32, "Jazz Kit", 0.95, ("drums", "natural", "tight"), 2.00),
            Timbre(40, "Brush Kit", 0.85, ("drums", "natural", "soft"), 0.50),
        ],
    },
    "us_swing": {
        "lead": [
            Timbre(66, "Tenor Sax", 0.95, ("horn", "warm", "bright"), 2.30),
            Timbre(56, "Trumpet", 0.92, ("horn", "bright"), 0.50),
            Timbre(11, "Vibraphone", 0.85, ("vibes", "airy", "bright"), 0.40),
            Timbre(0, "Acoustic Piano", 0.80, ("piano", "warm", "natural"), 0.20),
        ],
        "comp": [
            Timbre(0, "Acoustic Piano", 0.85, ("piano", "warm", "natural"), 2.30),
            Timbre(26, "Jazz Guitar", 0.80, ("guitar", "warm"), 0.30),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.40, ("pad", "warm", "airy"), 2.00),
            Timbre(94, "Halo Pad", 0.35, ("pad", "airy", "bright"), 0.80),
        ],
        "bass": [
            # 传统 Swing 锁定 Acoustic Bass：备选 Finger Bass 只在极端参数下作兜底。
            Timbre(32, "Acoustic Bass", 0.95, ("bass", "warm", "natural"), 2.60),
            Timbre(33, "Finger Bass", 0.85, ("bass", "warm", "modern"), 0.10),
        ],
        "drums": [
            Timbre(32, "Jazz Kit", 0.98, ("drums", "natural", "tight"), 2.30),
            Timbre(40, "Brush Kit", 0.90, ("drums", "natural", "soft"), 2.10),
            Timbre(0, "Standard Kit", 0.95, ("drums", "natural"), 0.50),
        ],
    },
    "bossa_lounge": {
        "lead": [
            Timbre(73, "Flute", 0.90, ("flute", "airy", "bright"), 2.20),
            Timbre(11, "Vibraphone", 0.85, ("vibes", "airy"), 2.00),
            Timbre(65, "Alto Sax", 0.85, ("horn", "warm"), 0.50),
        ],
        "comp": [
            Timbre(24, "Nylon Guitar", 0.85, ("guitar", "warm", "natural"), 2.30),
            Timbre(4, "Rhodes EP", 0.82, ("ep", "warm", "modern"), 1.80),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.55, ("pad", "warm", "airy"), 2.10),
            Timbre(94, "Halo Pad", 0.45, ("pad", "airy", "bright"), 1.20),
        ],
        "bass": [
            Timbre(32, "Acoustic Bass", 0.90, ("bass", "warm", "natural"), 2.30),
            Timbre(33, "Finger Bass", 0.85, ("bass", "warm", "modern"), 0.30),
        ],
        "drums": [
            Timbre(40, "Brush Kit", 0.92, ("drums", "natural", "soft"), 2.20),
            Timbre(0, "Standard Kit", 0.95, ("drums", "natural"), 1.20),
        ],
    },
    "modal_nocturne": {
        "lead": [
            Timbre(73, "Flute", 0.85, ("flute", "airy"), 2.10),
            Timbre(59, "Muted Trumpet", 0.85, ("horn", "warm", "intimate"), 2.00),
        ],
        "comp": [
            Timbre(4, "Rhodes EP", 0.80, ("ep", "warm", "modern"), 2.20),
            Timbre(0, "Acoustic Piano", 0.75, ("piano", "warm"), 1.80),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.65, ("pad", "warm", "airy"), 2.20),
            Timbre(94, "Halo Pad", 0.60, ("pad", "airy", "bright"), 1.90),
        ],
        "bass": [
            Timbre(32, "Acoustic Bass", 0.85, ("bass", "warm"), 2.30),
            Timbre(33, "Finger Bass", 0.82, ("bass", "warm", "modern"), 0.30),
        ],
        "drums": [
            Timbre(40, "Brush Kit", 0.85, ("drums", "natural", "soft"), 2.10),
            Timbre(0, "Standard Kit", 0.90, ("drums", "natural"), 1.40),
        ],
    },
    "blues_shuffle": {
        "lead": [
            Timbre(66, "Tenor Sax", 0.93, ("horn", "warm", "bright"), 2.30),
            Timbre(56, "Trumpet", 0.90, ("horn", "bright"), 2.10),
            Timbre(57, "Trombone", 0.86, ("horn", "warm"), 0.60),
            Timbre(0, "Acoustic Piano", 0.78, ("piano", "warm", "natural"), 0.20),
        ],
        "comp": [
            Timbre(0, "Acoustic Piano", 0.88, ("piano", "warm", "natural"), 2.30),
            Timbre(26, "Jazz Guitar", 0.82, ("guitar", "warm"), 2.00),
            Timbre(16, "Drawbar Organ", 0.80, ("organ", "warm"), 0.60),
            Timbre(5, "Wurlitzer EP", 0.78, ("ep", "warm", "bright"), 0.30),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.45, ("pad", "warm", "airy"), 2.00),
            Timbre(94, "Halo Pad", 0.40, ("pad", "airy", "bright"), 0.80),
        ],
        "bass": [
            Timbre(32, "Acoustic Bass", 0.92, ("bass", "warm", "natural"), 2.30),
            Timbre(33, "Finger Bass", 0.88, ("bass", "warm", "modern"), 2.00),
            Timbre(34, "Electric Bass (pick)", 0.82, ("bass", "warm"), 0.50),
        ],
        "drums": [
            Timbre(32, "Jazz Kit", 0.95, ("drums", "natural", "tight"), 2.20),
            Timbre(40, "Brush Kit", 0.90, ("drums", "natural", "soft"), 2.00),
            Timbre(0, "Standard Kit", 0.85, ("drums", "natural"), 0.50),
        ],
    },
    "lofi_chill": {
        "lead": [
            Timbre(73, "Flute", 0.86, ("flute", "airy", "warm"), 2.10),
            Timbre(11, "Vibraphone", 0.88, ("vibes", "airy", "bright"), 2.15),
            Timbre(4, "Rhodes EP", 0.85, ("ep", "piano", "warm", "modern"), 1.90),
            Timbre(59, "Muted Trumpet", 0.80, ("horn", "warm", "intimate"), 0.40),
        ],
        "comp": [
            Timbre(4, "Rhodes EP", 0.88, ("ep", "warm", "modern"), 2.30),
            Timbre(5, "Wurlitzer EP", 0.84, ("ep", "warm", "bright"), 2.00),
            Timbre(0, "Acoustic Piano", 0.78, ("piano", "warm", "natural"), 0.80),
            Timbre(26, "Jazz Guitar", 0.76, ("guitar", "warm"), 0.30),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.60, ("pad", "warm", "airy"), 2.20),
            Timbre(94, "Halo Pad", 0.55, ("pad", "airy", "bright"), 1.80),
            Timbre(95, "Sweep Pad", 0.45, ("pad", "airy"), 0.60),
        ],
        "bass": [
            Timbre(33, "Finger Bass", 0.88, ("bass", "warm", "modern"), 2.20),
            Timbre(32, "Acoustic Bass", 0.84, ("bass", "warm", "natural"), 1.80),
            Timbre(34, "Electric Bass (pick)", 0.80, ("bass", "warm"), 0.60),
        ],
        "drums": [
            Timbre(0, "Standard Kit", 0.95, ("drums", "natural"), 2.20),
            Timbre(32, "Jazz Kit", 0.88, ("drums", "natural", "tight"), 1.80),
            Timbre(40, "Brush Kit", 0.82, ("drums", "natural", "soft"), 0.80),
        ],
    },
    "latin_jazz": {
        "lead": [
            Timbre(56, "Trumpet", 0.93, ("horn", "bright"), 2.30),
            Timbre(65, "Alto Sax", 0.88, ("horn", "warm"), 2.00),
            Timbre(57, "Trombone", 0.86, ("horn", "warm"), 0.80),
            Timbre(73, "Flute", 0.82, ("flute", "airy", "bright"), 0.50),
        ],
        "comp": [
            Timbre(0, "Acoustic Piano", 0.88, ("piano", "warm", "natural"), 2.30),
            Timbre(24, "Nylon Guitar", 0.84, ("guitar", "warm", "natural"), 2.00),
            Timbre(26, "Jazz Guitar", 0.78, ("guitar", "warm"), 0.60),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.45, ("pad", "warm", "airy"), 2.00),
            Timbre(94, "Halo Pad", 0.40, ("pad", "airy", "bright"), 0.80),
        ],
        "bass": [
            Timbre(32, "Acoustic Bass", 0.90, ("bass", "warm", "natural"), 2.30),
            Timbre(34, "Electric Bass (pick)", 0.86, ("bass", "warm"), 2.00),
            Timbre(33, "Finger Bass", 0.80, ("bass", "warm", "modern"), 0.50),
        ],
        "drums": [
            Timbre(0, "Standard Kit", 0.95, ("drums", "natural"), 2.20),
            Timbre(32, "Jazz Kit", 0.88, ("drums", "natural", "tight"), 1.70),
            Timbre(40, "Brush Kit", 0.82, ("drums", "natural", "soft"), 0.70),
            Timbre(1, "Rock Kit", 0.70, ("drums", "natural"), 0.20),
        ],
    },
    "soul_jazz": {
        "lead": [
            Timbre(65, "Alto Sax", 0.92, ("horn", "warm", "bright"), 2.20),
            Timbre(66, "Tenor Sax", 0.90, ("horn", "warm", "bright"), 2.10),
            Timbre(56, "Trumpet", 0.88, ("horn", "bright"), 1.80),
            Timbre(11, "Vibraphone", 0.80, ("vibes", "airy"), 0.40),
        ],
        "comp": [
            Timbre(16, "Drawbar Organ", 0.90, ("organ", "warm"), 2.30),
            Timbre(17, "Percussive Organ", 0.84, ("organ", "bright"), 2.00),
            Timbre(4, "Rhodes EP", 0.82, ("ep", "warm", "modern"), 1.50),
            Timbre(0, "Acoustic Piano", 0.78, ("piano", "warm", "natural"), 0.60),
        ],
        "pad": [
            Timbre(89, "Warm Pad", 0.50, ("pad", "warm", "airy"), 2.00),
            Timbre(94, "Halo Pad", 0.45, ("pad", "airy", "bright"), 0.80),
        ],
        "bass": [
            Timbre(33, "Finger Bass", 0.92, ("bass", "warm", "modern"), 2.30),
            Timbre(32, "Acoustic Bass", 0.84, ("bass", "warm", "natural"), 1.60),
            Timbre(34, "Electric Bass (pick)", 0.80, ("bass", "warm"), 0.60),
        ],
        "drums": [
            Timbre(0, "Standard Kit", 0.95, ("drums", "natural"), 2.20),
            Timbre(1, "Rock Kit", 0.90, ("drums", "natural"), 2.00),
            Timbre(32, "Jazz Kit", 0.85, ("drums", "natural", "tight"), 1.20),
            Timbre(40, "Brush Kit", 0.80, ("drums", "natural", "soft"), 0.40),
        ],
    },
}

ROLES = ("lead", "comp", "pad", "bass", "drums")

# 角色 → 允许的乐器族（防止 pad 混进 comp / lead，或钢琴混进 bass）
# organ 只扩进 comp：blues / soul 的风琴声部属于伴奏角色。
_ROLE_FAMILIES: Dict[str, Tuple[str, ...]] = {
    "lead": ("horn", "flute", "vibes", "piano"),
    "comp": ("ep", "piano", "guitar", "organ"),
    "pad": ("pad",),
    "bass": ("bass",),
    "drums": ("drums",),
}


def _score(t: Timbre, warmth: float, airiness: float, energy: float,
           rng: random.Random, role: str = "") -> float:
    s = float(t.priority)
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
    # 角色硬约束：comp / lead 绝不吃 pad 类音色（低频铺底叠在伴奏上会糊成一片）
    if role in ("comp", "lead") and "pad" in t.tags:
        s -= 10.0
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
        return max(cands, key=lambda t: _score(t, warmth, airiness, energy, self.rng, role=role))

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
        return max(cands, key=lambda t: _score(t, warmth, airiness, energy, self.rng, role="lead"))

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

    def validate_palettes(self) -> List[str]:
        """检查调色板结构：角色齐全、每格 ≥2 候选、comp 无 pad、同格 program 不重复。"""
        bad: List[str] = []
        for style, roles in PALETTES.items():
            for role in ROLES:
                pool = roles.get(role) or []
                if len(pool) < 2:
                    bad.append(f"{style}/{role}: 候选不足 2 个（{len(pool)}）")
                programs = [t.program for t in pool]
                if len(programs) != len(set(programs)):
                    bad.append(f"{style}/{role}: program 重复 {programs}")
                allowed = _ROLE_FAMILIES.get(role, ())
                for t in pool:
                    if allowed and not any(fam in t.tags for fam in allowed):
                        bad.append(f"{style}/{role}/{t.name}: 乐器族不匹配（tags={t.tags}）")
                    if role == "comp" and "pad" in t.tags:
                        bad.append(f"{style}/comp/{t.name}: pad 类音色混入 comp")
        return bad

    def summary(self) -> dict:
        return dict(history=self.history[-4:], programs_ok=not self.validate_programs(),
                    palettes_ok=not self.validate_palettes())
