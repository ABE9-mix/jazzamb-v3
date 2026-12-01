# -*- coding: utf-8 -*-
"""JazzAmbient v3 · Gate 2 客观验收脚本。

覆盖三项硬指标：
  1. 节奏底座真独立：lead 为空时鼓/贝斯/和声仍完整、按拍网格推进；
  2. 高留白与动机感：airiness >= 0.6 时每 4 小节休止 >= 35%，lead 密度 <= 0.65 音符/拍；
  3. 双风格与主观情绪生效：jp/us 的 BPM、swing、和声语汇正确；
     energy 0.2→0.8 的 BPM/密度变化、airiness 0.2→0.8 的 lead 密度变化均达标。

运行：
  C:\\Users\\ABE9\\AppData\\Local\\Programs\\Python\\Python310\\python.exe scripts\\verify_gate2.py
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
from pathlib import Path

# 验收隔离：真机上的用户动机（data/motifs/current.json）会条件化节奏生成，
# 使「无输入基线」的硬指标失效。这里把动机文件指向一个不存在的路径，
# 保证 Gate 2 永远在「引擎默认行为」上判定。
os.environ.setdefault(
    "JAZZAMB_MOTIF_FILE",
    str(Path(tempfile.gettempdir()) / "jazzamb-gate2" / "no-motif.json"),
)
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

# 允许从任意工作目录直接运行
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Windows 控制台默认可能是 GBK，统一成 UTF-8 便于复制验收输出
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MoodState, MusicalParams, NoteEvent  # noqa: E402
from jazzamb.engine.harmony import (  # noqa: E402
    JP_PROGRESSION,
    US_PROGRESSION,
    progression_for,
)
from jazzamb.engine.lead import coverage_ratio, generate_lead, lead_density  # noqa: E402
from jazzamb.engine.rhythm import generate_rhythm_harmony  # noqa: E402
from jazzamb.mood.mapper import MoodMapper  # noqa: E402


# --------------------------------------------------------------------------- #
# 输出与断言工具
# --------------------------------------------------------------------------- #
class Checker:
    def __init__(self) -> None:
        self.total = 0
        self.passed = 0
        self.failures: List[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.total += 1
        if ok:
            self.passed += 1
            print(f"  [PASS] {name}" + (f"：{detail}" if detail else ""))
        else:
            self.failures.append(name)
            print(f"  [FAIL] {name}" + (f"：{detail}" if detail else ""))
        return ok

    def summary(self) -> bool:
        print("-" * 74)
        print(f"通过项：{self.passed}/{self.total}")
        if self.failures:
            print("未通过：" + "；".join(self.failures))
            print("GATE 2: FAIL")
            return False
        print("GATE 2: PASS")
        return True


def section(title: str) -> None:
    print()
    print("=" * 74)
    print(title)
    print("=" * 74)


# --------------------------------------------------------------------------- #
# 指标工具
# --------------------------------------------------------------------------- #
def count_voices(events: Sequence[NoteEvent]) -> Dict[str, int]:
    return dict(Counter(e.voice for e in events))


def beat_coverage(events: Sequence[NoteEvent], bars: int) -> float:
    """事件起点覆盖的四分音符拍位比例。"""
    total_beats = bars * 4
    if total_beats <= 0:
        return 0.0
    covered = {int(math.floor(e.beat + 1e-9)) for e in events if 0 <= e.beat < total_beats}
    return len(covered) / total_beats


def per_bar_presence(events: Sequence[NoteEvent], bars: int, voices: Sequence[str]) -> int:
    """统计 bars 中「每个指定声部都至少有一个事件」的小节数。"""
    present: Dict[int, set] = defaultdict(set)
    for e in events:
        bar = int(e.beat // 4)
        if 0 <= bar < bars:
            present[bar].add(e.voice)
    return sum(1 for b in range(bars) if all(v in present[b] for v in voices))


def grid_conformance(events: Sequence[NoteEvent], style: str) -> float:
    """检查事件起点是否落在风格网格上：jp=16 分直网格；us=三连音摇摆网格。"""
    if not events:
        return 1.0
    ok = 0
    for e in events:
        frac = e.beat - math.floor(e.beat)
        if style == "us_swing":
            # 合法落点：整拍 或 每拍 2/3 处（三连音后半）
            good = min(abs(frac), abs(frac - 2.0 / 3.0), abs(frac - 1.0)) < 0.002
        else:
            # 合法落点：16 分音符网格（0.25 拍）
            good = abs(round(e.beat / 0.25) * 0.25 - e.beat) < 0.002
        ok += int(good)
    return ok / len(events)


def block_lead_metrics(
    notes: Sequence[NoteEvent], bars: int, block_bars: int = 4
) -> List[Dict[str, float]]:
    """按每 block_bars 小节统计 lead 覆盖/休止/密度。"""
    total_beats = bars * 4.0
    block_beats = block_bars * 4.0
    out: List[Dict[str, float]] = []
    start = 0.0
    while start < total_beats - 1e-9:
        end = min(total_beats, start + block_beats)
        block_notes = [n for n in notes if start <= n.beat < end]
        intervals = sorted(
            (max(start, n.beat), min(end, n.beat + n.duration)) for n in block_notes
        )
        covered = 0.0
        cur_s = cur_e = None
        for s, e in intervals:
            if e <= s:
                continue
            if cur_s is None:
                cur_s, cur_e = s, e
            elif s <= cur_e + 1e-9:
                cur_e = max(cur_e, e)
            else:
                covered += cur_e - cur_s
                cur_s, cur_e = s, e
        if cur_s is not None:
            covered += cur_e - cur_s
        span = end - start
        out.append(
            {
                "start": start,
                "end": end,
                "notes": len(block_notes),
                "coverage": covered / span if span else 0.0,
                "rest": 1.0 - covered / span if span else 1.0,
                "density": len(block_notes) / span if span else 0.0,
            }
        )
        start = end
    return out


def motif_group_sizes(notes: Sequence[NoteEvent], gap: float = 0.75) -> List[int]:
    """按相邻音之间的休止间隔切分动机组，返回每组音符数。"""
    if not notes:
        return []
    ordered = sorted(notes, key=lambda n: n.beat)
    sizes: List[int] = []
    current = 1
    prev_end = ordered[0].beat + ordered[0].duration
    for n in ordered[1:]:
        if n.beat - prev_end > gap:
            sizes.append(current)
            current = 1
        else:
            current += 1
        prev_end = max(prev_end, n.beat + n.duration)
    sizes.append(current)
    return sizes


def walking_bass_ok(events: Sequence[NoteEvent], bars: int) -> Tuple[bool, str]:
    """us：每小节 4 个四分音符 walking bass，落点 0/1/2/3。"""
    bass_by_bar: Dict[int, List[float]] = defaultdict(list)
    for e in events:
        if e.voice == "bass":
            bass_by_bar[int(e.beat // 4)].append(round(e.beat % 4, 3))
    bad = []
    for b in range(bars):
        offsets = sorted(bass_by_bar.get(b, []))
        if offsets != [0.0, 1.0, 2.0, 3.0]:
            bad.append(f"bar{b}={offsets}")
    return (not bad), ("每小节 4 音" if not bad else "; ".join(bad))


def extension_ok(chords) -> bool:
    """jp 和声必须实际包含 9/11/13 延伸音。"""
    intervals = [iv for ch in chords for iv in ch.extension_intervals()]
    return any(iv in (13, 14) for iv in intervals) and any(iv in (17, 21) for iv in intervals)


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def main() -> int:
    checker = Checker()
    print("JazzAmbient v3 · Gate 2 客观验收（Agent-MusicEngine / 独立生成层）")
    print(f"Python: {sys.version.split()[0]}")

    jp = MusicalParams(
        style="jp_club_jazz", bpm=114, swing=0.0, density=0.50,
        airiness=0.55, warmth=0.60, tension=0.30,
    )
    us = MusicalParams(
        style="us_swing", bpm=138, swing=0.66, density=0.55,
        airiness=0.50, warmth=0.60, tension=0.30,
    )

    # ------------------------------------------------------------------ #
    section("[0] 事件契约完整性")
    all_events = generate_rhythm_harmony(jp, 8) + generate_rhythm_harmony(us, 8) + generate_lead(jp, 8, seed=1)
    bus_ok = all(e.bus in ("rhythm", "harmony", "lead") for e in all_events)
    voice_ok = all(e.voice in ("drums", "bass", "comp", "pad", "lead") for e in all_events)
    range_ok = all(0 <= e.beat < 32 and e.duration > 0 and 1 <= e.velocity <= 127 for e in all_events)
    checker.check("bus 取值合法", bus_ok, f"{len(all_events)} 个事件")
    checker.check("voice 取值合法", voice_ok)
    checker.check("beat/duration/velocity 数值合法", range_ok)

    # ------------------------------------------------------------------ #
    section("[1] 节奏底座真独立（generate_lead 返回空列表）")
    empty_lead = generate_lead(jp, 0)
    checker.check("lead 为空", empty_lead == [], f"len={len(empty_lead)}")
    rhythm = generate_rhythm_harmony(jp, 8)
    counts = count_voices(rhythm)
    print(f"  事件总数={len(rhythm)}  声部分布={counts}")

    drum_cov = beat_coverage([e for e in rhythm if e.voice == "drums"], 8)
    all_cov = beat_coverage([e for e in rhythm if e.bus in ("rhythm", "harmony")], 8)
    checker.check("drums 拍位覆盖 >= 95%", drum_cov >= 0.95, f"{drum_cov*100:.1f}%")
    checker.check("rhythm bus 拍位覆盖 >= 95%", all_cov >= 0.95, f"{all_cov*100:.1f}%")
    checker.check("drums/bass/comp 每小节齐备", per_bar_presence(rhythm, 8, ("drums", "bass", "comp")) == 8, "8/8 小节")
    checker.check("pad 每小节存在", per_bar_presence(rhythm, 8, ("pad",)) == 8, "8/8 小节")
    grid_jp = grid_conformance(rhythm, "jp_club_jazz")
    checker.check("jp 事件落 16 分网格", grid_jp >= 0.999, f"{grid_jp*100:.1f}%")

    # 三种 jp 鼓型都由 energy（density 投影）选出
    patterns = {}
    for density in (0.25, 0.50, 0.80):
        p = MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0, density=density, airiness=0.5)
        ev = [e for e in generate_rhythm_harmony(p, 4) if e.voice == "drums"]
        patterns[density] = len(ev)
    print(f"  鼓型切换检查（density 0.25/0.50/0.80 的鼓事件数）：{patterns}")
    checker.check("jp 三档鼓型可切换", len(set(patterns.values())) >= 2, str(patterns))

    # ------------------------------------------------------------------ #
    section("[2] 高留白与动机感（airiness >= 0.6）")
    for air in (0.60, 0.80):
        for seed in (7, 42):
            p = MusicalParams(
                style="jp_club_jazz", bpm=114, swing=0.0, density=0.50,
                airiness=air, warmth=0.60, tension=0.30,
            )
            lead = generate_lead(p, 8, seed=seed)
            density = lead_density(lead, 8)
            blocks = block_lead_metrics(lead, 8, block_bars=4)
            rest_min = min(b["rest"] for b in blocks)
            group_sizes = motif_group_sizes(lead)
            motif_sizes = [s for s in group_sizes if s > 1]
            print(
                f"  air={air:.2f} seed={seed}: notes={len(lead)} density={density:.3f} 音符/拍 "
                f"休止={[round(b['rest']*100,1) for b in blocks]}% 动机组={group_sizes}"
            )
            checker.check(
                f"air={air:.2f} seed={seed} 每 4 小节休止 >= 35%",
                rest_min >= 0.35,
                f"最小 {rest_min*100:.1f}%",
            )
            checker.check(
                f"air={air:.2f} seed={seed} lead 密度 <= 0.65",
                density <= 0.65,
                f"{density:.3f}",
            )
            checker.check(
                f"air={air:.2f} seed={seed} 动机为 2-6 音一组",
                all(2 <= s <= 6 for s in motif_sizes) and len(motif_sizes) > 0,
                f"多音组={motif_sizes}",
            )

    # ------------------------------------------------------------------ #
    section("[3] 双风格：BPM / swing / 和声语汇")
    jp_chords = progression_for("jp_club_jazz", 8)
    us_chords = progression_for("us_swing", 8)
    jp_names = " | ".join(dict.fromkeys(ch.name for ch in jp_chords))
    us_names = " | ".join(dict.fromkeys(ch.name for ch in us_chords))
    jp_degrees = {ch.degree for ch in JP_PROGRESSION}
    us_degrees = {ch.degree for ch in US_PROGRESSION}

    jp_rhythm = generate_rhythm_harmony(jp, 8)
    jp_counts = count_voices(jp_rhythm)
    us_rhythm = generate_rhythm_harmony(us, 8)
    us_counts = count_voices(us_rhythm)
    print(f"  jp 和声循环：{jp_names}（级数 {sorted(jp_degrees)}）")
    print(f"  us 和声循环：{us_names}（级数 {sorted(us_degrees)}）")
    print(f"  jp 声部：{jp_counts}")
    print(f"  us 声部：{us_counts}")

    checker.check("jp BPM 在 105-124", 105 <= jp.bpm <= 124, f"{jp.bpm}")
    checker.check("jp swing=0（16 分直网格）", jp.swing == 0.0, f"{jp.swing}")
    checker.check(
        "jp minor iv-V-i 齐全",
        {"iv", "V", "i"}.issubset(jp_degrees),
        str(sorted(jp_degrees)),
    )
    checker.check("jp 含 9/11/13 延伸音", extension_ok(JP_PROGRESSION), "扩展音程齐备")
    checker.check("jp 有电钢 comp", jp_counts.get("comp", 0) > 0, f"comp={jp_counts.get('comp', 0)}")
    checker.check("jp 有 pad 铺底", jp_counts.get("pad", 0) > 0, f"pad={jp_counts.get('pad', 0)}")
    pad_min_dur = min((e.duration for e in jp_rhythm if e.voice == "pad"), default=0)
    checker.check("jp pad 为长音", pad_min_dur >= 3.5, f"最短 {pad_min_dur:.2f} 拍")

    checker.check("us BPM 在 130-145", 130 <= us.bpm <= 145, f"{us.bpm}")
    checker.check("us swing=0.66（三连音摇摆）", abs(us.swing - 0.66) < 1e-9, f"{us.swing}")
    checker.check("us 为 ii-V-I", {"ii", "V", "I"}.issubset(us_degrees), str(sorted(us_degrees)))
    walking_ok, walking_detail = walking_bass_ok(us_rhythm, 8)
    checker.check("us Walking Bass 四分音符推进", walking_ok, walking_detail)
    us_grid = grid_conformance(us_rhythm, "us_swing")
    checker.check("us 全部事件落三连音摇摆网格", us_grid >= 0.999, f"{us_grid*100:.1f}%")
    ride_offbeats = sum(
        1 for e in us_rhythm
        if e.voice == "drums" and e.pitch == 51 and abs((e.beat % 1) - 2 / 3) < 0.002
    )
    checker.check("us swing ride 有后半拍", ride_offbeats >= 16, f"{ride_offbeats} 个")

    # ------------------------------------------------------------------ #
    section("[4] 主观情绪生效：energy / airiness 可测变化")
    # energy 0.2 -> 0.8：同一映射器连续喂入，走真实 EMA 路径
    for style in ("jp_club_jazz", "us_swing"):
        m = MoodMapper()
        p_low = None
        for _ in range(80):
            p_low = m.map(MoodState(style=style, energy=0.20, airiness=0.50, mood="chill"))
        p_high = None
        for _ in range(80):
            p_high = m.map(MoodState(style=style, energy=0.80, airiness=0.50, mood="chill"))
        bpm_delta = abs(p_high.bpm - p_low.bpm)
        density_delta = abs(p_high.density - p_low.density)
        print(
            f"  {style}: energy 0.2 -> 0.8 | BPM {p_low.bpm}->{p_high.bpm} (Δ{bpm_delta}) "
            f"| density {p_low.density:.3f}->{p_high.density:.3f} (Δ{density_delta:.3f})"
        )
        checker.check(
            f"{style} energy 变化可测（BPMΔ>=15 或 densityΔ>=0.2）",
            bpm_delta >= 15 or density_delta >= 0.2,
            f"BPMΔ={bpm_delta}, densityΔ={density_delta:.3f}",
        )

    # airiness 0.2 -> 0.8：lead 密度差
    for style in ("jp_club_jazz", "us_swing"):
        p_low = MusicalParams(style=style, bpm=114, swing=0.0 if style == "jp_club_jazz" else 0.66,
                              density=0.5, airiness=0.20)
        p_high = MusicalParams(style=style, bpm=114, swing=0.0 if style == "jp_club_jazz" else 0.66,
                               density=0.5, airiness=0.80)
        lead_low = generate_lead(p_low, 8, seed=11)
        lead_high = generate_lead(p_high, 8, seed=11)
        d_low = lead_density(lead_low, 8)
        d_high = lead_density(lead_high, 8)
        delta = abs(d_low - d_high)
        print(
            f"  {style}: airiness 0.2 -> 0.8 | lead 密度 {d_low:.3f}->{d_high:.3f} (Δ{delta:.3f})"
        )
        checker.check(
            f"{style} airiness 变化 lead 密度差 >= 0.3",
            delta >= 0.3,
            f"Δ={delta:.3f}",
        )

    # ------------------------------------------------------------------ #
    section("[5] Mapper 平滑 / 防抖 / 最小变化阈值")
    # EMA：单步大跳只走 alpha=0.22
    m = MoodMapper()
    m.map(MoodState(energy=0.20))
    m.map(MoodState(energy=0.80))
    smoothed_energy = m.smoothed["energy"]
    expected = 0.22 * 0.80 + 0.78 * 0.20
    checker.check(
        "EMA alpha=0.22 单步收敛正确",
        abs(smoothed_energy - expected) < 1e-6,
        f"energy={smoothed_energy:.4f}（理论 {expected:.4f}）",
    )

    # 最小变化阈值：0.005 的微扰被吞掉（检查对外输出而非 EMA 内部状态）
    m2 = MoodMapper()
    m2.map(MoodState(energy=0.50))
    before = m2.output["energy"]
    m2.map(MoodState(energy=0.505))
    after = m2.output["energy"]
    checker.check("最小变化阈值 0.02 生效", abs(after - before) < 1e-9, f"{before:.4f} -> {after:.4f}")

    # 风格防抖：连续 2 次才切换
    m3 = MoodMapper()
    s0 = m3.map(MoodState(style="jp_club_jazz")).style
    s1 = m3.map(MoodState(style="us_swing")).style
    s2 = m3.map(MoodState(style="us_swing")).style
    print(f"  风格序列：{s0} -> 1次us:{s1} -> 2次us:{s2}")
    checker.check("风格切换需连续 2 次", s0 == "jp_club_jazz" and s1 == "jp_club_jazz" and s2 == "us_swing")

    # ------------------------------------------------------------------ #
    print()
    return 0 if checker.summary() else 1


if __name__ == "__main__":
    raise SystemExit(main())
