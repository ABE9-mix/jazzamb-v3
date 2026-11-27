# -*- coding: utf-8 -*-
"""JazzAmbient v4.1 · 现代日系 Club Jazz 风格与艺术旋律护栏验收。

覆盖：
  1. jp_club_jazz 和声语汇：丸サ進行 / 半音下行七和弦链 / bVI / bVII / pedal bass；
  2. 32 小节 lead：每 2 小节不同音高数、最大/平均音程、A-B-A-B 次数、音域；
  3. 与 us_swing 的 lead 音程统计对照；
  4. 汇总 PASS / FAIL，全过打印 ALL PASS。

运行：
  python scripts\\verify_jp_style.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MusicalParams, NoteEvent  # noqa: E402
from jazzamb.engine.harmony import (  # noqa: E402
    CHROMATIC_DESCENDING,
    JP_PEDAL_PC,
    JP_PROGRESSION,
    MARUSA_PROGRESSION,
    comp_voicing,
    jp_harmony_vocabulary,
    pedal_bass_pitch,
    progression_for,
)
from jazzamb.engine.lead import (  # noqa: E402
    LEAD_SOFT_HIGH,
    LEAD_SOFT_LOW,
    LEAD_SPOTLIGHT_HIGH,
    fold_pitch_to_range,
    generate_lead,
)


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

    def summary(self) -> int:
        print("-" * 78)
        print(f"通过项：{self.passed}/{self.total}")
        if self.failures:
            print("未通过：" + "；".join(self.failures))
            print("RESULT: FAIL")
            return 1
        print("ALL PASS")
        return 0


def section(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def is_subsequence(needle: Sequence[str], haystack: Sequence[str]) -> bool:
    it = iter(haystack)
    return all(any(item == want for item in it) for want in needle)


def melody_pitches(events: Sequence[NoteEvent]) -> List[int]:
    """lead 单声部音高序列，按 (beat, pitch) 稳定排序。"""
    return [e.pitch for e in sorted(events, key=lambda n: (n.beat, n.pitch))]


def abab_count(events: Sequence[NoteEvent]) -> int:
    """四音窗口 A-B-A-B（连续三次同两音交替）出现次数。"""
    ps = melody_pitches(events)
    count = 0
    for i in range(len(ps) - 3):
        a, b, c, d = ps[i:i + 4]
        if a == c and b == d and a != b:
            count += 1
    return count


def interval_stats(events: Sequence[NoteEvent]) -> Dict[str, float]:
    ps = melody_pitches(events)
    intervals = [abs(ps[i + 1] - ps[i]) for i in range(len(ps) - 1)]
    if not intervals:
        return dict(count=0, max_iv=0.0, avg_iv=0.0, step_ratio=0.0, leap_ratio=0.0)
    return dict(
        count=len(intervals),
        max_iv=float(max(intervals)),
        avg_iv=sum(intervals) / len(intervals),
        step_ratio=sum(1 for x in intervals if x <= 2) / len(intervals),
        leap_ratio=sum(1 for x in intervals if x >= 5) / len(intervals),
    )


def diversity_rows(events: Sequence[NoteEvent], bars: int) -> List[Tuple[int, int, int]]:
    """每 2 小节固定块返回 (起始小节, 音符数, 不同音高数)。"""
    rows: List[Tuple[int, int, int]] = []
    for block in range((bars + 1) // 2):
        start = block * 8.0
        end = min(bars * 4.0, start + 8.0)
        seg = [e for e in events if start <= e.beat < end]
        rows.append((block * 2 + 1, len(seg), len({e.pitch for e in seg})))
    return rows


def rolling_diversity(events: Sequence[NoteEvent], bars: int) -> List[Tuple[int, int, int]]:
    """逐小节滑动的 2 小节窗口返回 (起始小节, 音符数, 不同音高数)。"""
    rows: List[Tuple[int, int, int]] = []
    for bar in range(max(0, bars - 1)):
        start = bar * 4.0
        end = min(bars * 4.0, start + 8.0)
        seg = [e for e in events if start <= e.beat < end]
        rows.append((bar + 1, len(seg), len({e.pitch for e in seg})))
    return rows


def in_spotlight(bar: int, windows: Sequence[Tuple[int, int]]) -> bool:
    return any(s <= bar < e for s, e in windows)


def make_params(style: str) -> MusicalParams:
    if style == "us_swing":
        return MusicalParams(style=style, bpm=138, swing=0.66, density=0.55,
                             airiness=0.50, warmth=0.62, tension=0.38,
                             bars_per_segment=32)
    return MusicalParams(style=style, bpm=114, swing=0.0, density=0.55,
                         airiness=0.50, warmth=0.68, tension=0.38,
                         bars_per_segment=32)


def main() -> int:
    checker = Checker()
    print("JazzAmbient v4.1 · JP Club Jazz 风格与艺术旋律验收")
    print(f"Python: {sys.version.split()[0]}")

    # ------------------------------------------------------------------ #
    section("[1] jp_club_jazz 和声语汇")
    vocab = jp_harmony_vocabulary()
    jp16 = progression_for("jp_club_jazz", 16)
    jp8 = progression_for("jp_club_jazz", 8)
    names16 = [ch.name for ch in jp16]
    names8 = [ch.name for ch in jp8]
    marusa_names = [ch.name for ch in MARUSA_PROGRESSION]
    chromatic_names = [ch.name for ch in CHROMATIC_DESCENDING]
    degrees = {ch.degree for ch in JP_PROGRESSION}

    print("  jp 16 小节循环：" + " | ".join(names16))
    print("  jp  8 小节片段：" + " | ".join(names8))
    print("  丸サ進行：" + " -> ".join(marusa_names))
    print("  半音下行链：" + " -> ".join(chromatic_names))
    print(f"  平行小调借用：bVI={vocab['borrow_degrees']}，bVII7 在循环中={('bVII7' in degrees)}")
    print(f"  和弦级数集合：{sorted(degrees)}")

    checker.check("丸サ進行为 5 个和弦且级数正确",
                  [ch.degree for ch in MARUSA_PROGRESSION] == ["IVmaj7", "III7", "vi7", "vm7", "I7"],
                  " -> ".join(ch.degree for ch in MARUSA_PROGRESSION))
    checker.check("8 小节短片段包含完整丸サ進行",
                  is_subsequence(marusa_names, names8),
                  " | ".join(names8))
    checker.check("半音下行七和弦链存在（C#m7 -> Cm7 -> Bm7）",
                  [ch.name for ch in CHROMATIC_DESCENDING]
                  == ["C#m7(9,13)", "Cm7(9,13)", "Bm7(9,13)"],
                  " -> ".join(chromatic_names))
    checker.check("平行小调借用 bVI / bVII7 存在",
                  "bVI" in degrees and "bVII7" in degrees,
                  f"degrees={sorted(degrees)}")

    # Pedal Bass 接口
    pedal = pedal_bass_pitch(jp16[0], JP_PEDAL_PC)
    print(f"  Pedal Bass 接口：pedal_bass_pitch(Dm11, {JP_PEDAL_PC}) = {pedal}（A1）")
    checker.check("Pedal Bass 接口可用且落在 A1=33", pedal == 33, f"{pedal}")

    # Rootless Voicing：无根音、四声部、含 3/7 与 9/13 延伸
    rootless_ok = True
    voicing_lines: List[str] = []
    for chord in JP_PROGRESSION:
        voicing = comp_voicing(chord)
        pcs = {(p - chord.root) % 12 for p in voicing}
        third_ok = 3 in pcs or 4 in pcs
        seventh_ok = 10 in pcs or 11 in pcs
        extension_ok = any(pc in pcs for pc in (1, 2, 5, 8, 9))
        root_free = chord.root % 12 not in {p % 12 for p in voicing}
        ok = len(voicing) == 4 and root_free and third_ok and seventh_ok and extension_ok
        rootless_ok = rootless_ok and ok
        voicing_lines.append(f"{chord.name}={voicing}")
    print("  Rootless comp voicing：" + "；".join(voicing_lines[:5]) + " …")
    checker.check("comp_voicing 全部为无根音 3/7/9/13 四声部", rootless_ok,
                  f"{len(JP_PROGRESSION)} 个和弦")

    # 软边界折叠：越界音不能被硬钳到 52/88
    folded = {
        "49": fold_pitch_to_range(49),
        "93": fold_pitch_to_range(93),
        "50": fold_pitch_to_range(50),
        "90": fold_pitch_to_range(90),
        "91": fold_pitch_to_range(91, LEAD_SPOTLIGHT_HIGH),
    }
    print(f"  八度折叠示例：{folded}（软域 {LEAD_SOFT_LOW}~{LEAD_SOFT_HIGH}，高光上限 {LEAD_SPOTLIGHT_HIGH}）")
    checker.check("越界音使用 ±12 完整八度折叠而非边界硬钳位",
                  folded["49"] == 61 and folded["93"] == 81
                  and folded["50"] == 62 and folded["90"] == 78
                  and folded["91"] == 91,
                  str(folded))

    # ------------------------------------------------------------------ #
    section("[2] jp_club_jazz 32 小节 lead 指标")
    p_jp = make_params("jp_club_jazz")
    lead_jp = generate_lead(p_jp, 32, seed=42)
    rows = diversity_rows(lead_jp, 32)
    active_rows = [(b, n, d) for b, n, d in rows if n > 0]
    min_distinct = min((d for _, _, d in active_rows), default=0)
    roll_rows = rolling_diversity(lead_jp, 32)
    roll_min = min((d for _, n, d in roll_rows if n > 0), default=0)
    roll_bad = [(b, n, d) for b, n, d in roll_rows if n > 0 and d < 4]
    stats_jp = interval_stats(lead_jp)
    abab_jp = abab_count(lead_jp)
    ps_jp = melody_pitches(lead_jp)
    rng_jp = (min(ps_jp), max(ps_jp)) if ps_jp else (0, 0)
    print(f"  音符数={len(lead_jp)}  音域={rng_jp[0]}~{rng_jp[1]}")
    print(f"  最大音程={stats_jp['max_iv']:.0f} 半音  平均音程={stats_jp['avg_iv']:.2f} 半音  "
          f"级进<=2={stats_jp['step_ratio'] * 100:.1f}%  大跳>=5={stats_jp['leap_ratio'] * 100:.1f}%")
    print(f"  A-B-A-B 检测次数={abab_jp}")
    print(f"  滑动 2 小节窗口最小不同音高={roll_min}（不足窗口={roll_bad or '无'}）")
    print("  每 2 小节固定块不同音高：")
    for bar, count, distinct in rows:
        flag = "纯留白" if count == 0 else ("OK" if distinct >= 4 else "不足")
        print(f"    小节 {bar:>2}-{bar + 1:<2}  音符={count:>2}  不同音高={distinct}  {flag}")

    checker.check("每 2 小节固定块非纯留白段不同音高数 >= 4", min_distinct >= 4,
                  f"最小 {min_distinct}")
    checker.check("每 2 小节滑动窗口非纯留白段不同音高数 >= 4", roll_min >= 4,
                  f"最小 {roll_min}")
    checker.check("A-B-A-B 两音循环检测次数为 0", abab_jp == 0, f"{abab_jp}")
    checker.check("最大相邻音程不超过一个八度（12 半音）", stats_jp["max_iv"] <= 12,
                  f"{stats_jp['max_iv']:.0f}")
    checker.check("音域在软边界 52~88 内（高光允许到 91）",
                  rng_jp[0] >= LEAD_SOFT_LOW and rng_jp[1] <= LEAD_SPOTLIGHT_HIGH,
                  f"{rng_jp[0]}~{rng_jp[1]}")

    # ------------------------------------------------------------------ #
    section("[3] 与 us_swing 的 lead 音程统计对照")
    p_us = make_params("us_swing")
    lead_us = generate_lead(p_us, 32, seed=42)
    stats_us = interval_stats(lead_us)
    ps_us = melody_pitches(lead_us)
    rng_us = (min(ps_us), max(ps_us)) if ps_us else (0, 0)
    avg_gap = abs(stats_jp["avg_iv"] - stats_us["avg_iv"])
    step_gap = abs(stats_jp["step_ratio"] - stats_us["step_ratio"]) * 100
    print(f"  jp_club_jazz：音符={len(lead_jp)}  音域={rng_jp[0]}~{rng_jp[1]}  "
          f"最大={stats_jp['max_iv']:.0f}  平均={stats_jp['avg_iv']:.2f}  "
          f"级进={stats_jp['step_ratio'] * 100:.1f}%  大跳={stats_jp['leap_ratio'] * 100:.1f}%")
    print(f"  us_swing    ：音符={len(lead_us)}  音域={rng_us[0]}~{rng_us[1]}  "
          f"最大={stats_us['max_iv']:.0f}  平均={stats_us['avg_iv']:.2f}  "
          f"级进={stats_us['step_ratio'] * 100:.1f}%  大跳={stats_us['leap_ratio'] * 100:.1f}%")
    print(f"  差异：平均音程 Δ={avg_gap:.2f} 半音；级进比例 Δ={step_gap:.1f} 个百分点")
    checker.check("两种风格的 lead 音程轮廓存在可测差异",
                  avg_gap >= 0.15 or step_gap >= 3.0,
                  f"avgΔ={avg_gap:.2f}, stepΔ={step_gap:.1f}pp")

    return checker.summary()


if __name__ == "__main__":
    raise SystemExit(main())
