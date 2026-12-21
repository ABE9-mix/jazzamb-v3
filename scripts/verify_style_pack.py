# -*- coding: utf-8 -*-
"""RAG 多风格扩展（RAG_STYLE_PACK）· harmony + lead 风格包验收。

覆盖（新增 6 风格：bossa_lounge / modal_nocturne / blues_shuffle /
lofi_chill / latin_jazz / soul_jazz）：
  1. 数据完整性：PROGRESSION_POOLS >=2 池、PROGRESSIONS=core、scale_pitch_classes
     非空且覆盖和弦音、STYLE_PROFILE、THEME_LIBRARY 11 条、_cells_for 可取；
  2. generate_lead(MusicalParams(style=..., density=.5, airiness=.5, ...), 16, seed=42)
     非空、音符在软边界内、无 crash；
  3. 六风格对比：pitch class 分布 / 平均音程 / 音域有可测差异（打印对比表）；
  4. 旧风格零回归：verify_gate2.py -> 42/42 PASS；verify_song_arc.py -> ALL PASS；
     verify_lead_retrieval.py -> ALL PASS；
  5. 同 seed 确定性：同参数连续两次 generate_lead 输出一致；
  6. 新风格 16 小节 lead 统计：音符数、音域、distinct pitch、ABAB 检测 = 0。

跑法::

    py -3.10 scripts\\verify_style_pack.py          # 全量（含旧风格回归子进程）
    py -3.10 scripts\\verify_style_pack.py --skip-regression   # 只跑本文件的数据/统计项

退出码 0 = 全 PASS，1 = 有 FAIL。
"""
from __future__ import annotations

import argparse
import inspect
import math
import os
import random
import subprocess
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MusicalParams, NoteEvent  # noqa: E402
from jazzamb.engine import harmony as harmony_mod  # noqa: E402
from jazzamb.engine import lead as lead_mod  # noqa: E402

NEW_STYLES: Tuple[str, ...] = (
    "bossa_lounge",
    "modal_nocturne",
    "blues_shuffle",
    "lofi_chill",
    "latin_jazz",
    "soul_jazz",
)

# 每风格典型 BPM（RAG_STYLE_PACK 表的典型区段中值附近）
STYLE_BPM = {
    "bossa_lounge": 104,
    "modal_nocturne": 80,
    "blues_shuffle": 110,
    "lofi_chill": 80,
    "latin_jazz": 112,
    "soul_jazz": 108,
}

BARS = 16
SEED = 42

EXPECTED_ALIAS = {
    "bossa_lounge": "bossa",
    "blues_shuffle": "blues",
    "latin_jazz": "bossa",
    "modal_nocturne": "jp_club_jazz",
    "lofi_chill": "jp_club_jazz",
    "soul_jazz": "us_swing",
}


class Checker:
    def __init__(self) -> None:
        self.total = 0
        self.passed = 0
        self.failures: List[str] = []

    def check(self, name: str, ok: bool, detail: str = "", quiet: bool = False) -> bool:
        self.total += 1
        if ok:
            self.passed += 1
        else:
            self.failures.append(name)
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""))
        return bool(ok)


def section(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def make_params(style: str) -> MusicalParams:
    """验收用的标准参数（题面给定）。"""
    return MusicalParams(
        style=style, bpm=STYLE_BPM[style], density=0.5, airiness=0.5,
        warmth=0.5, tension=0.3,
    )


def abab_count(notes: Sequence[NoteEvent]) -> int:
    """与 lead._abab_count 同口径的 A-B-A-B 两音循环检测。"""
    pitches = [n.pitch for n in sorted(notes, key=lambda x: (x.beat, x.pitch))]
    count = 0
    for i in range(len(pitches) - 3):
        a, b, c, d = pitches[i:i + 4]
        if a == c and b == d and a != b:
            count += 1
    return count


def note_key(notes: Sequence[NoteEvent]) -> List[Tuple[float, int, float, int, str, str]]:
    return [(round(float(n.beat), 4), int(n.pitch), round(float(n.duration), 4),
             int(n.velocity), str(n.bus), str(n.voice)) for n in notes]


def analyze(notes: Sequence[NoteEvent]) -> Dict[str, Any]:
    """16 小节 lead 的统计：音符数 / 音域 / distinct pitch / 平均音程 / pc 直方图。"""
    pitches = [int(n.pitch) for n in notes]
    hist = [0] * 12
    for p in pitches:
        hist[p % 12] += 1
    diffs = [abs(pitches[i + 1] - pitches[i]) for i in range(len(pitches) - 1)]
    return {
        "n": len(pitches),
        "lo": min(pitches) if pitches else 0,
        "hi": max(pitches) if pitches else 0,
        "span": (max(pitches) - min(pitches)) if pitches else 0,
        "distinct": len(set(pitches)),
        "mean_abs_iv": (sum(diffs) / len(diffs)) if diffs else 0.0,
        "hist": hist,
        "hist_share": [c / max(1, len(pitches)) for c in hist],
        "abab": abab_count(notes),
    }


# --------------------------------------------------------------------------- #
# [1] 数据完整性
# --------------------------------------------------------------------------- #
def check_data(checker: Checker) -> None:
    section("[1] 新风格数据完整性：PROGRESSION_POOLS / scale / STYLE_PROFILE / THEME_LIBRARY / cells")
    all_scales: Dict[str, Tuple[int, ...]] = {}

    for style in NEW_STYLES:
        pools = harmony_mod.PROGRESSION_POOLS.get(style)
        pool_ok = isinstance(pools, dict) and len(pools) >= 2 and "core" in pools
        checker.check(f"{style}: PROGRESSION_POOLS ≥ 2 pools（含 core）", pool_ok,
                      f"pools={list(pools) if pools else None}")
        if not pool_ok:
            continue

        core = pools["core"]
        alt_names = [k for k in pools if k != "core"]
        checker.check(f"{style}: core 16 小节 / alt 池名字存在",
                      len(core) == 16 and all(len(pools[k]) == 16 for k in alt_names),
                      f"core={len(core)} alt={ {k: len(pools[k]) for k in alt_names} }")
        checker.check(f"{style}: PROGRESSIONS[style] = core",
                      harmony_mod.PROGRESSIONS.get(style) == core)

        all_chords = [c for k in pools for c in pools[k]]
        chord_ok = all(
            isinstance(c, harmony_mod.Chord) and 0 <= c.root < 12 and 0 in c.intervals and bool(c.degree)
            for c in all_chords
        )
        ext_ok = any(any(iv >= 12 for iv in c.intervals) for c in core) and any(
            any(iv >= 12 for iv in c.intervals) for k in alt_names for c in pools[k])
        checker.check(f"{style}: Chord 合法（root/0 音程/degree）且含 9/11/13 延伸",
                      chord_ok and ext_ok)

        pcs = tuple(harmony_mod.scale_pitch_classes(style))
        covered = all(set(c.pitch_classes()) <= set(pcs) for c in all_chords)
        checker.check(f"{style}: scale_pitch_classes 非空且覆盖所有和弦音",
                      bool(pcs) and covered and len(set(pcs)) == len(pcs),
                      f"n_pc={len(set(pcs))} uncovered={sorted(set().union(*[set(c.pitch_classes()) for c in all_chords]) - set(pcs))}")
        all_scales[style] = pcs

        prof = lead_mod.STYLE_PROFILE.get(style)
        prof_ok = (
            isinstance(prof, dict)
            and isinstance(prof.get("vel"), tuple) and len(prof["vel"]) == 2
            and 0 <= prof["vel"][0] < prof["vel"][1] <= 127
            and isinstance(prof.get("land_pref"), tuple) and len(prof["land_pref"]) > 0
            and float(prof.get("micro", -1)) == 0.0
            and float(prof.get("contour_amp", 0)) > 0
        )
        checker.check(f"{style}: STYLE_PROFILE 有 vel/land_pref/micro=0/contour_amp", prof_ok,
                      str(prof))

        themes = lead_mod.THEME_LIBRARY.get(style) or []
        th_ok = len(themes) == 11
        int_ok = all(isinstance(t, lead_mod.MotifTheme) and len(t.intervals) == 4
                     and all(1 <= abs(iv) <= 7 for iv in t.intervals) for t in themes)
        name_ok = all(bool(t.name) and t.contour in ("arch", "asc", "desc", "wave") for t in themes)
        checker.check(f"{style}: THEME_LIBRARY 11 条 MotifTheme（4 音程 ±1..7）",
                      th_ok and int_ok and name_ok, f"count={len(themes)}")
        checker.check(f"{style}: THEME_LIBRARY 11 条动机不重复",
                      len({tuple(t.intervals) for t in themes}) == 11)

        cells = lead_mod._cells_for(style)
        cells_ok = 4 <= len(cells) <= 9 and all(
            isinstance(c, tuple) and 4 <= len(c) <= 6 and c[0] == 0.0
            and all(c[i] < c[i + 1] for i in range(len(c) - 1)) and c[-1] <= 8.0
            for c in cells
        )
        try:
            picked = lead_mod._pick_cell(style, random.Random(1), n_max=6)
            pick_ok = picked in cells
        except Exception:  # noqa: BLE001
            picked, pick_ok = None, False
        checker.check(f"{style}: _cells_for 有 4~9 条 4~6 音 cell 且 _pick_cell 可 pick",
                      cells_ok and pick_ok, f"n_cells={len(cells)} pick={picked}")

    # 六风格的音阶集合必须互相不同，也不能落回旧风格
    old_sets = {tuple(harmony_mod.scale_pitch_classes(s)) for s in ("jp_club_jazz", "us_swing")}
    distinct_ok = len(set(all_scales.values())) == len(NEW_STYLES) and not (set(all_scales.values()) & old_sets)
    checker.check("6 个新风格 scale_pitch_classes 两两不同（且不同于旧风格）", distinct_ok,
                  f"distinct={len(set(all_scales.values()))}/6")

    # _bar_index_theme 的 style 过滤 alias 必须齐全
    alias = getattr(lead_mod, "BAR_INDEX_STYLE_ALIAS", {})
    checker.check("BAR_INDEX_STYLE_ALIAS 覆盖 6 新风格且映射正确",
                  all(alias.get(k) == v for k, v in EXPECTED_ALIAS.items()),
                  str({k: alias.get(k) for k in NEW_STYLES}))

    # alias 真接到 _bar_index_theme 的 nearest 调用上（新风格不再因未知 style 桶返空）
    hits = 0
    try:
        for style in NEW_STYLES:
            chord0 = harmony_mod.progression_for(style, BARS)[0]
            th = lead_mod._bar_index_theme(make_params(style), chord0, random.Random("bar_index|42"))
            hits += int(th is not None)
        alias_call_ok = True
    except Exception:  # noqa: BLE001
        alias_call_ok = False
    checker.check("_bar_index_theme 对新风格走 alias 检索不报错（命中>=1）",
                  alias_call_ok and hits >= 1, f"hits={hits}/6")

    # strict_resolution 已从 style 判定改回 params.swing（<0.5=strict）
    src_lines = [ln.strip() for ln in inspect.getsource(lead_mod._shape_leaps).splitlines()
                 if "strict_resolution =" in ln]
    strict_swing_ok = bool(src_lines) and "params.swing" in src_lines[0] and "style" not in src_lines[0]
    checker.check("strict_resolution 按 params.swing 判定（非 style 字面量）", strict_swing_ok,
                  str(src_lines[:1]))

    # 专属 cell 的网格特征（可测、可打印）
    def _vals(style: str) -> List[float]:
        return [float(x) for c in lead_mod._cells_for(style) for x in c]

    bossa_ok = any(abs(x - 0.25) < 1e-9 for x in _vals("bossa_lounge")) and any(
        abs(x - 0.75) < 1e-9 for x in _vals("bossa_lounge"))
    latin_ok = any(abs(x - 0.25) < 1e-9 for x in _vals("latin_jazz")) and any(
        abs(x - 0.75) < 1e-9 for x in _vals("latin_jazz"))
    blues_frac = sum(1 for x in _vals("blues_shuffle")
                     if abs(x * 3 - round(x * 3)) < 1e-6 and abs(x - round(x)) > 1e-6)
    modal_gaps = [b - a for c in lead_mod._cells_for("modal_nocturne")
                  for a, b in zip(c, c[1:])]
    modal_ok = bool(modal_gaps) and min(modal_gaps) >= 1.0
    lofi_ok = any(abs(x - 0.75) < 1e-9 for x in _vals("lofi_chill"))
    soul_ok = any(abs(x - 0.5) < 1e-9 for x in _vals("soul_jazz")) and any(
        abs(x - 1.5) < 1e-9 for x in _vals("soul_jazz"))
    checker.check("专属 cell 网格特征：bossa/latin 16分切分、blues 三连音、modal 稀疏、lofi 慵懒、soul 8分",
                  all([bossa_ok, latin_ok, blues_frac > 0, modal_ok, lofi_ok, soul_ok]),
                  f"blues_frac={blues_frac} modal_min_gap={min(modal_gaps) if modal_gaps else None}")


# --------------------------------------------------------------------------- #
# [2] generate_lead 冒烟
# --------------------------------------------------------------------------- #
def check_generate(checker: Checker) -> Dict[str, List[NoteEvent]]:
    section("[2] generate_lead(MusicalParams(style=..., density=.5, airiness=.5, ...), 16, seed=42)")
    results: Dict[str, List[NoteEvent]] = {}
    low = lead_mod.LEAD_SOFT_LOW
    high = lead_mod.LEAD_SPOTLIGHT_HIGH

    for style in NEW_STYLES:
        p = make_params(style)
        try:
            notes = lead_mod.generate_lead(p, BARS, seed=SEED)
            err = None
        except Exception as exc:  # noqa: BLE001
            notes, err = [], repr(exc)
        results[style] = notes
        checker.check(f"{style}: generate_lead 无 crash / 非空",
                      err is None and len(notes) > 0, f"n={len(notes)} err={err}")
        if not notes:
            continue
        pitches = [int(n.pitch) for n in notes]
        checker.check(f"{style}: 音符在软边界内 [{low}, {high}]",
                      min(pitches) >= low and max(pitches) <= high,
                      f"min={min(pitches)} max={max(pitches)}")
        checker.check(f"{style}: 事件字段合法（beat/duration/velocity/bus/voice）",
                      all(0 <= n.beat < BARS * 4 and n.duration > 0 and 1 <= n.velocity <= 127
                          and n.bus == "lead" and n.voice == "lead" for n in notes))
        checker.check(f"{style}: 相邻音程 <= 12 半音 / ABAB 检测 = 0",
                      all(abs(pitches[i + 1] - pitches[i]) <= 12 for i in range(len(pitches) - 1))
                      and abab_count(notes) == 0, f"abab={abab_count(notes)}")
    return results


# --------------------------------------------------------------------------- #
# [3] 六风格对比表
# --------------------------------------------------------------------------- #
def check_compare(checker: Checker, results: Dict[str, List[NoteEvent]]) -> None:
    section("[3] 六新风格对比：pitch class 分布 / 平均音程 / 音域（可测差异）")
    stats = {s: analyze(results[s]) for s in NEW_STYLES}
    print("  风格            音符数  平均|音程|  音域(lo-hi)  跨度  distinct  pitch-class 分布（12 格计数）")
    print("  " + "-" * 118)
    for s in NEW_STYLES:
        a = stats[s]
        hist_txt = ",".join(str(c) for c in a["hist"])
        print(f"  {s:14s} {a['n']:5d}  {a['mean_abs_iv']:8.2f}  "
              f"[{a['lo']:2d},{a['hi']:2d}]   {a['span']:3d}  {a['distinct']:4d}    [{hist_txt}]")

    # 可测差异：平均音程 6 值不全同、音域跨度有差、pc 分布两两 TV 距离 > 0.05
    mean_vals = [round(stats[s]["mean_abs_iv"], 2) for s in NEW_STYLES]
    span_vals = [stats[s]["span"] for s in NEW_STYLES]
    tvs = []
    for a, b in combinations(NEW_STYLES, 2):
        h1, h2 = stats[a]["hist_share"], stats[b]["hist_share"]
        tvs.append(sum(abs(x - y) for x, y in zip(h1, h2)) / 2.0)
    checker.check("平均音程有可测差异（>=4 个不同值）", len(set(mean_vals)) >= 4,
                  f"values={mean_vals}")
    checker.check("音域有可测差异（>=3 个不同跨度，max-min>=2）",
                  len(set(span_vals)) >= 3 and max(span_vals) - min(span_vals) >= 2,
                  f"spans={span_vals}")
    checker.check("pitch class 分布两两可区分（min TV >= 0.05）", min(tvs) >= 0.05,
                  f"min_TV={min(tvs):.3f} max_TV={max(tvs):.3f}")
    sig = [(round(stats[s]["mean_abs_iv"], 2), stats[s]["span"], tuple(stats[s]["hist"])) for s in NEW_STYLES]
    checker.check("六风格综合统计指纹互不相同", len(set(sig)) == len(NEW_STYLES))


# --------------------------------------------------------------------------- #
# [4] 旧风格零回归（子进程真跑）
# --------------------------------------------------------------------------- #
def _run_script(name: str, timeout: int = 600) -> Tuple[int, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / name)],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout, env=env,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def check_regressions(checker: Checker, skip: bool) -> None:
    section("[4] 旧风格零回归：verify_gate2.py / verify_song_arc.py / verify_lead_retrieval.py")
    if skip:
        print("  [skip] --skip-regression：未跑三个旧回归脚本")
        return
    specs = [
        ("verify_gate2.py", ("42/42", "GATE 2: PASS"), "42/42 PASS"),
        ("verify_song_arc.py", ("ALL PASS",), "ALL PASS"),
        ("verify_lead_retrieval.py", ("ALL PASS", "70/70"), "ALL PASS"),
    ]
    for name, needles, expect in specs:
        try:
            code, out = _run_script(name)
            tail_lines = [ln for ln in out.strip().splitlines() if ln.strip()][-4:]
            ok = code == 0 and all(n in out for n in needles)
            checker.check(f"{name} → {expect}", ok,
                          f"exit={code} | " + " / ".join(tail_lines)[-300:])
        except Exception as exc:  # noqa: BLE001
            checker.check(f"{name} → {expect}", False, f"exception={exc!r}")


# --------------------------------------------------------------------------- #
# [5] 同 seed 确定性
# --------------------------------------------------------------------------- #
def check_determinism(checker: Checker, results: Dict[str, List[NoteEvent]]) -> None:
    section("[5] 同 seed 确定性：同参数连续两次 generate_lead 输出一致")
    for style in NEW_STYLES:
        again = lead_mod.generate_lead(make_params(style), BARS, seed=SEED)
        same = note_key(again) == note_key(results[style])
        checker.check(f"{style}: 同参数同 seed 两次输出逐音一致", same,
                      f"n={len(results[style])} vs {len(again)}")


# --------------------------------------------------------------------------- #
# [6] 新风格 16 小节 lead 统计
# --------------------------------------------------------------------------- #
def check_generation_stats(checker: Checker, results: Dict[str, List[NoteEvent]]) -> None:
    section("[6] 新风格 16 小节 lead 统计：音符数 / 音域 / distinct pitch / ABAB 检测")
    print("  风格            音符数   音域(lo-hi)   音域跨度  distinct pitch  ABAB")
    print("  " + "-" * 82)
    for style in NEW_STYLES:
        a = analyze(results[style])
        print(f"  {style:14s} {a['n']:5d}    [{a['lo']:2d},{a['hi']:2d}]     {a['span']:3d}         "
              f"{a['distinct']:3d}            {a['abab']}")
    for style in NEW_STYLES:
        a = analyze(results[style])
        checker.check(f"{style}: 16 小节 lead 统计 ABAB 检测 = 0（n={a['n']}, 音域={a['lo']}-{a['hi']}, distinct={a['distinct']}）",
                      a["abab"] == 0, f"abab={a['abab']}")


# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser(description="RAG_STYLE_PACK harmony+lead 风格包验收")
    parser.add_argument("--skip-regression", action="store_true",
                        help="跳过三个旧回归脚本子进程")
    args = parser.parse_args()

    print("=" * 78)
    print("JazzAmbient v3 · RAG_STYLE_PACK · harmony + lead 风格包验收")
    print("=" * 78)
    print(f"python: {sys.version.split()[0]} | styles: {list(NEW_STYLES)}")
    print(f"seed={SEED} bars={BARS} | params: density=.5 airiness=.5 warmth=.5 tension=.3")

    checker = Checker()
    check_data(checker)
    results = check_generate(checker)
    check_compare(checker, results)
    check_regressions(checker, args.skip_regression)
    check_determinism(checker, results)
    check_generation_stats(checker, results)

    print("\n" + "=" * 78)
    print(f"通过项：{checker.passed}/{checker.total}")
    if checker.failures:
        print("失败项：" + "，".join(checker.failures))
        print("STYLE PACK: FAIL")
        print("=" * 78)
        return 1
    print("STYLE PACK: PASS")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
