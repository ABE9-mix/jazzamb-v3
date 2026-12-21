# -*- coding: utf-8 -*-
"""JazzAmbient v3 · RAG 主旋律（lead.py）「去机械重复感」验收（v9.0）。

验收对象：``jazzamb.engine.lead.generate_lead``（只用公开接口，不改其他文件）。

覆盖：
  1. 8 风格 × seeds [1,7,42]（32 小节，density=.5 airiness=.45 warmth=.5 tension=.3）：
     打印 before → after 的 ngram4_rep（4 音 pitch n-gram 重复率）与
     rhythm_block_rep（2 小节起音型重复）逐风格数值对比；
  2. 目标：32 小节 ngram4_rep <= 0.02 且 rhythm_block_rep <= 1（全 24 组）；
  3. 无回归断言：音符数变化 <= 15%、ABAB == 0、全部音在软边界、
     2 小节 distinct pitch >= 4、相邻音程 <= 12；
  4. 同 seed 可复现（同参数连续两次输出逐音一致）；
  5. 全旧回归子进程：verify_gate2 / verify_song_arc / verify_style_pack /
     verify_style_rhythm / verify_style_directions / verify_lead_retrieval
     （+ 可选 verify_melody_quality）。

before 用「本轮优化前实测常数」——即 prompt 给的基线 + 我们改前测的 8×3 全表
（均来自 commit 8ab36fd 的 lead.py，与 prompt 的 seed=42 基线逐项一致）。

跑法::
    py -3.10 scripts\\verify_rag_variety.py
    py -3.10 scripts\\verify_rag_variety.py --skip-regression
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MusicalParams  # noqa: E402
from jazzamb.engine import lead as lead_mod  # noqa: E402
from jazzamb.engine.harmony import progression_for  # noqa: E402
from jazzamb.mood.style_registry import ALL_STYLES  # noqa: E402

STYLES = tuple(ALL_STYLES)
SEEDS = (1, 7, 42)
BARS = 32
PARAM_KW = dict(bpm=110, swing=0.0, density=0.5, airiness=0.45, warmth=0.5, tension=0.3)

# 改前基线（本轮优化前实测；格式：(音符数, ngram 分子, ngram 总数, rhythm_block_rep)）
BEFORE_32 = {
    "jp_club_jazz": {1: (121, 2, 118, 8), 7: (122, 4, 119, 9), 42: (121, 7, 118, 9)},
    "us_swing": {1: (121, 9, 118, 9), 7: (121, 10, 118, 9), 42: (122, 8, 119, 8)},
    "bossa_lounge": {1: (122, 2, 119, 2), 7: (122, 7, 119, 4), 42: (122, 4, 119, 3)},
    "modal_nocturne": {1: (78, 9, 75, 7), 7: (83, 7, 80, 6), 42: (82, 4, 79, 6)},
    "blues_shuffle": {1: (122, 3, 119, 3), 7: (122, 9, 119, 4), 42: (122, 2, 119, 3)},
    "lofi_chill": {1: (122, 9, 119, 3), 7: (122, 9, 119, 4), 42: (122, 12, 119, 4)},
    "latin_jazz": {1: (122, 16, 119, 5), 7: (122, 16, 119, 2), 42: (122, 13, 119, 3)},
    "soul_jazz": {1: (122, 16, 119, 3), 7: (122, 11, 119, 2), 42: (122, 6, 119, 3)},
}

# 改前强拍和弦契合度（同 32 小节基线，按 seed 排列；用来验证「其他约束不得下降」）
BEFORE_STRONG = {
    "jp_club_jazz": (0.852, 0.778, 0.679),
    "us_swing": (0.656, 0.700, 0.667),
    "bossa_lounge": (0.826, 0.583, 0.810),
    "modal_nocturne": (0.889, 0.652, 0.870),
    "blues_shuffle": (0.500, 0.520, 0.538),
    "lofi_chill": (0.760, 0.864, 0.696),
    "latin_jazz": (0.429, 0.615, 0.643),
    "soul_jazz": (0.793, 0.692, 0.654),
}


def make_params(style: str) -> MusicalParams:
    return MusicalParams(style=style, **PARAM_KW)


def ngram4_rep(notes) -> tuple:
    """4 音 pitch n-gram 重复：返回 (重复次数 sum(v-1), n-gram 总数)。"""
    pitches = [int(n.pitch) for n in sorted(notes, key=lambda x: (x.beat, x.pitch))]
    grams = [tuple(pitches[i:i + 4]) for i in range(len(pitches) - 3)]
    counts = Counter(grams)
    return sum(v - 1 for v in counts.values() if v > 1), max(1, len(grams))


def rhythm_block_rep(notes, bars: int = BARS) -> int:
    """2 小节块起音型（只 round beat，同 _measure_repetition2 口径）重复数。"""
    blocks = []
    ordered = sorted(notes, key=lambda x: x.beat)
    for i in range(0, bars, 2):
        onsets = tuple(round(n.beat - i * 4, 2) for n in ordered if i * 4 <= n.beat < i * 4 + 8)
        blocks.append(onsets)
    counts = Counter(blocks)
    return sum(v - 1 for v in counts.values() if v > 1)


def abab_count(notes) -> int:
    pitches = [n.pitch for n in sorted(notes, key=lambda x: (x.beat, x.pitch))]
    count = 0
    for i in range(len(pitches) - 3):
        a, b, c, d = pitches[i:i + 4]
        if a == c and b == d and a != b:
            count += 1
    return count


def block_distinct_ok(notes, bars: int = BARS) -> bool:
    for block in range((bars + 1) // 2):
        seg = [n for n in notes if block * 8.0 <= n.beat < block * 8.0 + 8.0]
        if seg and len({n.pitch for n in seg}) < lead_mod.MIN_DISTINCT_PITCHES:
            return False
    return True


def soft_bound_ok(notes) -> bool:
    return all(lead_mod.LEAD_SOFT_LOW <= int(n.pitch) <= lead_mod.LEAD_SPOTLIGHT_HIGH for n in notes)


def adjacent_ok(notes) -> bool:
    ps = [n.pitch for n in sorted(notes, key=lambda x: (x.beat, x.pitch))]
    return all(abs(ps[i + 1] - ps[i]) <= 12 for i in range(len(ps) - 1))


def strong_hit_rate(notes, style: str, bars: int = BARS) -> float:
    chords = progression_for(style, bars)
    strong = [n for n in notes if abs(n.beat % 4.0) < 0.25 or abs(n.beat % 4.0 - 2.0) < 0.25]
    if not strong:
        return 0.0
    hits = sum(1 for n in strong
               if (int(n.pitch) % 12) in chords[min(len(chords) - 1, int(n.beat // 4))].pitch_classes())
    return round(hits / len(strong), 3)


def note_key(notes):
    return [(round(float(n.beat), 4), int(n.pitch), round(float(n.duration), 4),
             int(n.velocity), str(n.bus), str(n.voice)) for n in notes]


def main() -> int:
    ap = argparse.ArgumentParser(description="RAG 主旋律去机械重复验收")
    ap.add_argument("--skip-regression", action="store_true", help="跳过旧回归子进程")
    args = ap.parse_args()

    fails: list = []

    def check(ok: bool, msg: str) -> bool:
        if not ok:
            fails.append(msg)
            print(f"  [FAIL] {msg}")
        return bool(ok)

    print("=" * 122)
    print("JazzAmbient v3 · RAG 主旋律（lead.py）去机械重复验收 · 8 风格 × seeds [1,7,42] × 32 小节")
    print("params: density=.5 airiness=.45 warmth=.5 tension=.3 | bars=32")
    print("=" * 122)
    print(f"  {'风格':16s} {'seed':>4s}  {'ngram4_rep before→after':30s} {'rhythm_block_rep before→after':30s} "
          f"{'n before→after':18s}")

    after_rows = {}
    for style in STYLES:
        after_rows[style] = {}
        for si, seed in enumerate(SEEDS):
            before_n, bn, bd, br = BEFORE_32[style][seed]
            notes = lead_mod.generate_lead(make_params(style), BARS, seed=seed)
            an, at = ngram4_rep(notes)
            ar = rhythm_block_rep(notes, BARS)
            after_rows[style][seed] = (len(notes), an, at, ar)
            b_ratio = bn / bd
            a_ratio = an / at
            print(f"  {style:16s} {seed:4d}  {b_ratio:6.2f} → {a_ratio:6.2f} ({bn:2d}/{bd:3d} → {an:2d}/{at:3d})   "
                  f"{br:2d} → {ar:2d}                        {before_n:3d} → {len(notes):3d}")

            # ---- 验收目标 ----
            check(a_ratio <= 0.02, f"{style} seed={seed} ngram4_rep {a_ratio:.3f} > 0.02")
            check(ar <= 1, f"{style} seed={seed} rhythm_block_rep {ar} > 1")
            # ---- 无回归 ----
            check(abs(len(notes) - before_n) / max(1, before_n) <= 0.15,
                  f"{style} seed={seed} 音符数变化 >15%: {before_n} -> {len(notes)}")
            check(abab_count(notes) == 0, f"{style} seed={seed} ABAB={abab_count(notes)}")
            check(soft_bound_ok(notes), f"{style} seed={seed} 有音出软边界 ({min(n.pitch for n in notes)}..{max(n.pitch for n in notes)})")
            check(block_distinct_ok(notes), f"{style} seed={seed} 2 小节 distinct<4")
            check(adjacent_ok(notes), f"{style} seed={seed} 相邻音程>12")
            shr = strong_hit_rate(notes, style)
            check(shr >= BEFORE_STRONG[style][si] - 1e-9,
                  f"{style} seed={seed} 强拍和弦契合度下降 {BEFORE_STRONG[style][si]} -> {shr}")

    # ---- 16 小节（8 unit）也必须体现变化，不是只改 32 小节 ----
    a16_ng, a16_rb = [], []
    for style in STYLES:
        for seed in SEEDS:
            notes16 = lead_mod.generate_lead(make_params(style), 16, seed=seed)
            n16, t16 = ngram4_rep(notes16)
            a16_ng.append(n16 / t16)
            a16_rb.append(rhythm_block_rep(notes16, 16))
    print(f"\n[16 小节（8 unit）] 平均 ngram4_rep 0.009 → {sum(a16_ng)/len(a16_ng):.3f} | "
          f"平均 rhythm_block_rep 1.3 → {sum(a16_rb)/len(a16_rb):.1f}（改前均值 0.009 / 1.29，后全 0）")
    check(sum(a16_ng) == 0 and sum(a16_rb) == 0,
          f"16 小节仍有重复：ngram {sum(a16_ng):.3f} / rhythm {sum(a16_rb):.0f}")

    # ---- 逐风格汇总（3 seed 平均）----
    print("\n" + "=" * 122)
    print("逐风格 before → after 汇总（seeds [1,7,42] 平均）")
    print("=" * 122)
    print(f"  {'风格':16s} {'ngram4_rep':>22s} {'rhythm_block_rep':>24s} {'音符数变化':>16s} {'强拍契合度':>18s}")
    for style in STYLES:
        b_ratios = [BEFORE_32[style][s][1] / BEFORE_32[style][s][2] for s in SEEDS]
        a_ratios = [after_rows[style][s][1] / after_rows[style][s][2] for s in SEEDS]
        b_rbs = [BEFORE_32[style][s][3] for s in SEEDS]
        a_rbs = [after_rows[style][s][3] for s in SEEDS]
        b_n = [BEFORE_32[style][s][0] for s in SEEDS]
        a_n = [after_rows[style][s][0] for s in SEEDS]
        s_b = sum(BEFORE_STRONG[style]) / 3
        s_a = sum(strong_hit_rate(lead_mod.generate_lead(make_params(style), BARS, seed=s), style) for s in SEEDS) / 3
        print(f"  {style:16s} {sum(b_ratios)/3:8.2f} → {sum(a_ratios)/3:5.2f}       "
              f"{sum(b_rbs)/3:5.1f} → {sum(a_rbs)/3:3.1f}         "
              f"{sum(a_n)/max(1,sum(b_n))-1:+7.1%}         {s_b:.3f} → {s_a:.3f}")

    # ---- 同 seed 可复现 ----
    print("\n[确定性] 同参数同 seed 连续两次 generate_lead 逐音一致")
    for style in STYLES:
        a = lead_mod.generate_lead(make_params(style), BARS, seed=42)
        b = lead_mod.generate_lead(make_params(style), BARS, seed=42)
        check(note_key(a) == note_key(b), f"{style}: 同 seed 两次输出不一致")
    print("  " + ("PASS 8/8" if not any("同 seed 两次" in f for f in fails) else "FAIL"))

    print("\n" + "=" * 122)
    print(f"核心断言：{'PASS' if not fails else 'FAIL'}（{len(fails)} 个失败）")
    print("=" * 122)

    if args.skip_regression:
        print("[skip] --skip-regression：未跑旧回归子进程")
    else:
        print("\n[旧回归] 子进程真跑")
        regressions = [
            ("verify_gate2.py", ("42/42", "GATE 2: PASS"), "42/42"),
            ("verify_song_arc.py", ("RESULT: ALL PASS",), "ALL PASS"),
            ("verify_style_pack.py", ("102/102", "STYLE PACK: PASS"), "102/102"),
            ("verify_style_rhythm.py", ("104/104", "STYLE RHYTHM: PASS"), "104/104"),
            ("verify_style_directions.py", ("STYLE DIRECTIONS: PASS",), "PASS"),
            ("verify_lead_retrieval.py", ("70/70", "ALL PASS"), "70/70"),
            ("verify_melody_quality.py", ("RESULT: ALL PASS",), "ALL PASS"),
        ]
        py310 = Path(r"C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe")
        candidates = [str(py310)] if py310.exists() else []
        candidates.append(sys.executable)
        for script, needles, label in regressions:
            ok = False
            tail = ""
            for exe in candidates:
                try:
                    cp = subprocess.run([exe, str(ROOT / "scripts" / script)], cwd=str(ROOT),
                                        capture_output=True, text=True, encoding="utf-8",
                                        errors="replace", timeout=1800)
                    out = (cp.stdout or "") + (cp.stderr or "")
                    tail = out.strip().splitlines()[-1] if out.strip() else ""
                    if cp.returncode == 0 and all(n in out for n in needles):
                        ok = True
                        break
                except Exception as exc:  # noqa: BLE001
                    tail = repr(exc)
            print(f"  [{'PASS' if ok else 'FAIL'}] {script} → {label} | {tail[:120]}")
            check(ok, f"{script} → {label} 未通过")

    print("\n" + "=" * 122)
    if fails:
        print(f"RESULT: FAIL（{len(fails)} 项）")
        for f in fails[:20]:
            print("  -", f)
        print("=" * 122)
        return 1
    print("RESULT: ALL PASS")
    print("=" * 122)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
