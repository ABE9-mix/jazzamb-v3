# -*- coding: utf-8 -*-
"""P4 · lead 接入「真实乐句检索种子」验收（bar_index → lead.theme_b）。

跑法::

    python scripts\\verify_lead_retrieval.py              # 全量（含 Gate2 / bar_index 回归）
    python scripts\\verify_lead_retrieval.py --skip-sub   # 只测 lead 接入本身

验收项::

  1. 改前 vs 改后：同一 params/seed 下 generate_lead 输出对比
     （音符数 / 音域 / 前 6 个音程 / 差异音符数）。
     「改前」= 用 ``git show HEAD:jazzamb/engine/lead.py`` 抽出的**接入前源码**
     在独立模块命名空间里跑同一 params/seed，是最硬的基线。
  2. 三层降级逐音一致：
       a) 索引缺失：JAZZAMB_BAR_INDEX → 不存在路径 + 清缓存
       b) 检索为空：BarIndex.nearest → []
       c) 异常：BarIndex.nearest → raise
     三种都必须与「改前源码」逐音（beat/pitch/duration/velocity）完全一致。
  3. 用户动机不被抢：data/motifs/current.json 有用户动机时，
     第 1 小节（beat < 4）必须与改前逐音一致，且 B 段（bar 4 起）确有变化。
  4. 检索种子统计：20 个不同 seed 的命中样本文件名分布 + 音程分布。
  5. 回归：``scripts/verify_gate2.py`` → 42/42 PASS。
  6. 回归：``scripts/verify_bar_index.py`` → 7/7 PASS。

退出码：0 = 全 PASS；1 = 有 FAIL。
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import random
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import jazzamb.engine.bar_index as bar_index_mod  # noqa: E402
import jazzamb.engine.motif_bank as motif_bank  # noqa: E402
from jazzamb.contracts import MusicalParams, NoteEvent  # noqa: E402
from jazzamb.engine import lead as lead_mod  # noqa: E402
from jazzamb.engine.harmony import progression_for  # noqa: E402

BARS = 8
SEED_STAT_COUNT = 20
STYLES = ("jp_club_jazz", "us_swing")
AIRINESS = (0.20, 0.45, 0.70)
SEEDS = (1, 7, 42)
B_SEGMENT_BEAT = 16.0   # plan=("A","A'","B","A''") → 第 3 个 2 小节单元 = B 段


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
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
        print(f"  [{mark}] {name}")
        if detail and (not quiet or not ok):
            for line in str(detail).splitlines():
                print(f"         {line}")
        return bool(ok)


def section(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def make_params(style: str, airiness: float) -> MusicalParams:
    return MusicalParams(
        style=style, bpm=120, swing=0.5, density=0.50, airiness=airiness,
        warmth=0.5, tension=0.4, bars_per_segment=8,
    )


def keyed(notes: Sequence[NoteEvent]) -> List[Tuple[float, int, float, int]]:
    """逐音指纹：beat / pitch / duration / velocity（全部按事件顺序）。"""
    return [(round(float(n.beat), 4), int(n.pitch), round(float(n.duration), 4), int(n.velocity))
            for n in notes]


def describe(notes: Sequence[NoteEvent]) -> Dict[str, Any]:
    """音符数 / 音域 / 前 6 个音程。"""
    pitches = [int(n.pitch) for n in notes]
    intervals = [pitches[i + 1] - pitches[i] for i in range(len(pitches) - 1)]
    return {
        "n": len(notes),
        "range": [min(pitches), max(pitches)] if pitches else [],
        "first6": intervals[:6],
        "pitch_set": len(set(pitches)),
    }


def bar_notes(notes: Sequence[NoteEvent], lo: float, hi: float) -> List[Tuple[float, int, float, int]]:
    return [(round(float(n.beat), 4), int(n.pitch), round(float(n.duration), 4), int(n.velocity))
            for n in notes if lo - 1e-9 <= float(n.beat) < hi - 1e-9]


def diff_count(a: Sequence[NoteEvent], b: Sequence[NoteEvent]) -> int:
    ka, kb = keyed(a), keyed(b)
    if len(ka) != len(kb):
        return max(len(ka), len(kb))
    return sum(1 for x, y in zip(ka, kb) if x != y)


# --------------------------------------------------------------------------- #
# 改前基线：从 git HEAD 抽源码，独立命名空间里跑
# --------------------------------------------------------------------------- #
def load_head_baseline(tmp_dir: Path) -> Optional[ModuleType]:
    """``git show HEAD:jazzamb/engine/lead.py`` → 独立模块（接入前实现）。"""
    try:
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "show", "HEAD:jazzamb/engine/lead.py"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        source = proc.stdout
    except Exception as exc:                      # 非 git 环境 / 文件未入库
        print(f"  [warn] 取不到接入前源码（{exc!r}），改用「关掉检索 hook」的等价基线")
        return None
    if "_bar_index_theme" in source:
        print("  [warn] HEAD 版本已含检索接入，基线不成立；改用「关掉检索 hook」的等价基线")
        return None
    path = tmp_dir / "lead_head_baseline.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("lead_head_baseline", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules["lead_head_baseline"] = module
    spec.loader.exec_module(module)
    return module


class HookOff:
    """上下文：把 lead 的检索 hook 关掉（JAZZAMB_BAR_INDEX → 不存在路径 + 清缓存）。"""

    def __init__(self, path: Path) -> None:
        self.path = str(path)
        self.prev: Optional[str] = None
        self.prev_hook: Optional[Callable[..., Any]] = None

    def __enter__(self) -> "HookOff":
        self.prev = os.environ.get(lead_mod.BAR_INDEX_ENV)
        os.environ[lead_mod.BAR_INDEX_ENV] = self.path
        lead_mod.bar_index_cache_clear()
        return self

    def __exit__(self, *exc: Any) -> None:
        if self.prev is None:
            os.environ.pop(lead_mod.BAR_INDEX_ENV, None)
        else:
            os.environ[lead_mod.BAR_INDEX_ENV] = self.prev
        lead_mod.bar_index_cache_clear()


def baseline_generate(baseline: Optional[ModuleType], params: MusicalParams,
                      seed: Optional[int]) -> List[NoteEvent]:
    """跑「改前」实现。baseline 模块存在就直接用，否则用 hook-off 等价基线。"""
    if baseline is not None:
        return baseline.generate_lead(params, BARS, seed=seed)
    orig = lead_mod._bar_index_theme
    lead_mod._bar_index_theme = lambda *a, **k: None    # type: ignore[assignment]
    try:
        return lead_mod.generate_lead(params, BARS, seed=seed)
    finally:
        lead_mod._bar_index_theme = orig                # type: ignore[assignment]


# --------------------------------------------------------------------------- #
# [1] 改前 vs 改后
# --------------------------------------------------------------------------- #
def check_before_after(checker: Checker, baseline: Optional[ModuleType]) -> None:
    section("[1] 改前 vs 改后（同一 params/seed，generate_lead 输出对比）")
    print(f"  {'case':28s} {'音符数':>9s} {'音域':>17s} 前 6 音程（改前 → 改后）{'':<16s}差异")
    print("  " + "-" * 108)
    changed_cases = 0
    for style in STYLES:
        for air in AIRINESS:
            for seed in SEEDS:
                params = make_params(style, air)
                before = baseline_generate(baseline, params, seed)
                after = lead_mod.generate_lead(params, BARS, seed=seed)
                db, da = describe(before), describe(after)
                dn = diff_count(before, after)
                if dn:
                    changed_cases += 1
                first_diff = "-"
                for x, y in zip(keyed(before), keyed(after)):
                    if x != y:
                        parts = []
                        if x[1] != y[1]:
                            parts.append(f"pitch {x[1]}→{y[1]}")
                        if x[2] != y[2]:
                            parts.append(f"dur {x[2]:g}→{y[2]:g}")
                        if x[3] != y[3]:
                            parts.append(f"vel {x[3]}→{y[3]}")
                        first_diff = f"beat {y[0]:g}: " + ", ".join(parts or ["?"])
                        break
                iv_txt = ("同前" if db["first6"] == da["first6"]
                          else f"{db['first6']} → {da['first6']}")
                case = f"{style}|air={air:.2f}|seed={seed}"
                print(f"  {case:28s} {db['n']:3d} → {da['n']:<3d} "
                      f"{str(db['range']):>8s} → {str(da['range']):<8s} "
                      f"{iv_txt:46s} {dn:>2d} 音（{first_diff}）")
                checker.check(
                    f"{case} 音符数不变（密度契约）",
                    db["n"] == da["n"],
                    f"改前 {db['n']} → 改后 {da['n']}",
                    quiet=True,
                )
                checker.check(
                    f"{case} 音域在软边界内",
                    bool(da["range"]) and da["range"][0] >= lead_mod.LEAD_SOFT_LOW
                    and da["range"][1] <= lead_mod.LEAD_SPOTLIGHT_HIGH,
                    f"range={da['range']} 允许 [{lead_mod.LEAD_SOFT_LOW}, {lead_mod.LEAD_SPOTLIGHT_HIGH}]",
                    quiet=True,
                )
    print(f"\n  18 组里 {changed_cases} 组输出有变化（检索生效），"
          f"{18 - changed_cases} 组无变化")
    print("  说明：前 6 个音程基本不变 —— 它们落在 A 段（第 1~2 小节，用户动机 + 模板主题），"
          "检索只改 B 段；\n        差异从 beat≥16 的 B 段开始，并由 B 段末音影响后续 A'' 段的起句。")
    checker.check("至少有 1 组输出被检索改变（接入真的生效）", changed_cases > 0,
                  f"changed={changed_cases}/18")


# --------------------------------------------------------------------------- #
# [2] 三层降级逐音一致
# --------------------------------------------------------------------------- #
def _degrade_cases() -> List[Tuple[str, MusicalParams, int]]:
    cases = []
    for style in STYLES:
        for air in (0.20, 0.45, 0.70):
            cases.append((style, make_params(style, air), 7))
    return cases


def check_degrade(checker: Checker, baseline: Optional[ModuleType], tmp_dir: Path) -> None:
    section("[2] 三层降级：索引缺失 / 检索空 / 异常 → 必须与改前逐音一致")

    # ---- a) 索引缺失 ----
    missing = tmp_dir / "no_such_bar_index.npz"
    with HookOff(missing):
        idx = lead_mod._bar_index()
        checker.check("索引缺失时 _bar_index() 返回 None", idx is None, f"path={missing}")
        for style, params, seed in _degrade_cases():
            before = baseline_generate(baseline, params, seed)
            after = lead_mod.generate_lead(params, BARS, seed=seed)
            same = keyed(before) == keyed(after)
            checker.check(
                f"[缺失] {style} air={params.airiness:.2f} seed={seed} 逐音一致",
                same,
                f"改前 {len(before)} 音 / 改后 {len(after)} 音 / 差异 {diff_count(before, after)}",
            )

    # ---- b) 检索为空 ----
    orig_nearest = bar_index_mod.BarIndex.nearest

    def _empty(self: Any, *a: Any, **k: Any) -> List[Any]:
        return []

    try:
        bar_index_mod.BarIndex.nearest = _empty       # type: ignore[assignment]
        lead_mod.bar_index_cache_clear()
        idx = lead_mod._bar_index()
        checker.check("检索空分支：索引本身可用（只是 nearest 返空）",
                      idx is not None and len(idx) > 0, f"bars={0 if idx is None else len(idx)}")
        for style, params, seed in _degrade_cases():
            before = baseline_generate(baseline, params, seed)
            after = lead_mod.generate_lead(params, BARS, seed=seed)
            checker.check(
                f"[检索空] {style} air={params.airiness:.2f} seed={seed} 逐音一致",
                keyed(before) == keyed(after),
                f"改前 {len(before)} 音 / 改后 {len(after)} 音 / 差异 {diff_count(before, after)}",
            )
    finally:
        bar_index_mod.BarIndex.nearest = orig_nearest   # type: ignore[assignment]
        lead_mod.bar_index_cache_clear()

    # ---- c) 异常 ----
    def _boom(self: Any, *a: Any, **k: Any) -> List[Any]:
        raise RuntimeError("verify_lead_retrieval: 模拟检索异常")

    try:
        bar_index_mod.BarIndex.nearest = _boom       # type: ignore[assignment]
        lead_mod.bar_index_cache_clear()
        for style, params, seed in _degrade_cases():
            before = baseline_generate(baseline, params, seed)
            after = lead_mod.generate_lead(params, BARS, seed=seed)
            checker.check(
                f"[异常] {style} air={params.airiness:.2f} seed={seed} 逐音一致",
                keyed(before) == keyed(after),
                f"改前 {len(before)} 音 / 改后 {len(after)} 音 / 差异 {diff_count(before, after)}",
            )
    finally:
        bar_index_mod.BarIndex.nearest = orig_nearest   # type: ignore[assignment]
        lead_mod.bar_index_cache_clear()

    # ---- d) 同 seed 可复现（跨调用 / 跨缓存） ----
    params = make_params("jp_club_jazz", 0.45)
    first = lead_mod.generate_lead(params, BARS, seed=99)
    lead_mod.bar_index_cache_clear()                     # 强制重新加载索引
    second = lead_mod.generate_lead(params, BARS, seed=99)
    checker.check("同 seed 可复现（清缓存后重跑逐音一致）", keyed(first) == keyed(second),
                  f"n={len(first)} / 差异 {diff_count(first, second)}")


# --------------------------------------------------------------------------- #
# [3] 用户动机不被抢
# --------------------------------------------------------------------------- #
def check_user_motif(checker: Checker, baseline: Optional[ModuleType]) -> None:
    section("[3] 用户动机不被抢：第 1 小节仍归用户动机")
    mode = motif_bank.active_input_mode()
    theme = motif_bank.get_motif_theme(style="jp_club_jazz")
    print(f"  current.json input_mode = {mode!r} / get_motif_theme = "
          f"{None if theme is None else theme.intervals}")
    checker.check("当前存在用户动机（motif_bank 能取到主题）", theme is not None,
                  f"input_mode={mode!r}")
    if theme is None:
        return

    for style in STYLES:
        params = make_params(style, 0.45)
        before = baseline_generate(baseline, params, 7)
        after = lead_mod.generate_lead(params, BARS, seed=7)
        bar1_before = bar_notes(before, 0.0, 4.0)
        bar1_after = bar_notes(after, 0.0, 4.0)
        checker.check(
            f"{style}: 第 1 小节（beat<4）与改前逐音一致",
            bar1_before == bar1_after,
            f"改前 {bar1_before}\n改后 {bar1_after}",
        )
        # 用户动机的节奏 cell 起点必须是 0.0（动机从第 1 拍起）
        user_cell = lead_mod._theme_cell(theme, 6) or ()
        checker.check(
            f"{style}: 第 1 小节起音落在用户动机 cell 上",
            bool(bar1_after) and float(bar1_after[0][0]) == 0.0,
            f"用户 cell={user_cell} / 第 1 小节起音={[b for b, *_ in bar1_after]}",
        )
        # B 段必须被检索改变（否则等于没接上）
        b_before = bar_notes(before, B_SEGMENT_BEAT, BARS * 4.0)
        b_after = bar_notes(after, B_SEGMENT_BEAT, BARS * 4.0)
        checker.check(
            f"{style}: B 段（beat>={B_SEGMENT_BEAT:.0f}）由检索种子改变",
            b_before != b_after,
            f"B 段差异 {sum(1 for x, y in zip(b_before, b_after) if x != y)} 音"
            f"（{len(b_before)} vs {len(b_after)}）",
        )


# --------------------------------------------------------------------------- #
# [4] 检索种子统计
# --------------------------------------------------------------------------- #
def check_seed_stats(checker: Checker) -> None:
    section(f"[4] 检索种子统计（{SEED_STAT_COUNT} 个不同 seed）")
    params = make_params("jp_club_jazz", 0.45)
    chord = progression_for(params.style, BARS)[0]
    print(f"  query: density={lead_mod.BAR_SEED_DENSITY_LO + lead_mod.BAR_SEED_DENSITY_SPAN * params.density:.2f}"
          f" register={lead_mod.BAR_SEED_REGISTER_LO + lead_mod.BAR_SEED_REGISTER_SPAN * params.airiness:.1f}"
          f" style={params.style} key_pcs={chord.pitch_classes()} k={lead_mod.BAR_SEED_K}"
          f" min_pc_overlap={lead_mod.BAR_SEED_MIN_PC_OVERLAP}"
          f" max_leap={lead_mod.BAR_SEED_MAX_LEAP}")
    print(f"  {'seed':>4s}  {'命中样本':38s} {'音程动机':26s} 轮廓")
    print("  " + "-" * 80)

    sources: Counter = Counter()
    interval_values: Counter = Counter()
    contours: Counter = Counter()
    hits_total = 0
    for seed in range(1, SEED_STAT_COUNT + 1):
        theme = lead_mod._bar_index_theme(params, chord, random.Random(f"bar_index|{seed}"))
        if theme is None:
            print(f"  {seed:>4d}  {'<None：退回模板库>':38s}")
            continue
        hits_total += 1
        sources[theme.name.split("·", 1)[-1]] += 1
        interval_values.update(theme.intervals)
        contours[theme.contour] += 1
        print(f"  {seed:>4d}  {theme.name.split('·', 1)[-1]:38s} {str(theme.intervals):26s} {theme.contour}")

    print(f"\n  命中 {hits_total}/{SEED_STAT_COUNT} 次")
    print("  ---- 样本文件名分布 ----")
    for name, count in sources.most_common():
        print(f"    {count:>3d}×  {name}")
    total = sum(interval_values.values())
    print("  ---- 音程分布（半音） ----")
    for iv in sorted(interval_values, key=lambda x: (-abs(x), x)):
        count = interval_values[iv]
        print(f"    {iv:+3d}  {'#' * count}  {count:>3d}  ({count / max(total, 1) * 100:5.1f}%)")
    if total:
        mean_abs = sum(abs(iv) * c for iv, c in interval_values.items()) / total
        stepwise = sum(c for iv, c in interval_values.items() if abs(iv) <= 2) / total
        leaps = sum(c for iv, c in interval_values.items() if abs(iv) >= 5) / total
        print(f"    平均 |音程| = {mean_abs:.2f} 半音 / 级进(≤2) {stepwise * 100:.1f}%"
              f" / 大跳(≥5) {leaps * 100:.1f}%")
        print(f"    轮廓分布：{dict(contours)}")
        checker.check("检索种子可唱（平均 |音程| ≤ 7 半音）", mean_abs <= 7.0,
                      f"mean |iv| = {mean_abs:.2f}")
    checker.check(f"{SEED_STAT_COUNT} 个 seed 全部命中真实乐句", hits_total == SEED_STAT_COUNT,
                  f"命中 {hits_total}/{SEED_STAT_COUNT}")
    checker.check("命中样本来自 >= 2 个不同文件（不是单一文件）", len(sources) >= 2,
                  f"{len(sources)} 个文件：{list(sources)[:6]}")


# --------------------------------------------------------------------------- #
# [5][6] 回归
# --------------------------------------------------------------------------- #
def run_script(name: str, tail: int = 6) -> Tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / name)],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, "\n".join(out.strip().splitlines()[-tail:])


def check_regressions(checker: Checker) -> None:
    section("[5] 回归：verify_gate2.py 必须 42/42 PASS")
    code, tail = run_script("verify_gate2.py", tail=8)
    print(tail)
    checker.check("verify_gate2.py 42/42 PASS", code == 0 and "42/42" in tail,
                  f"exit={code}")

    section("[6] 回归：verify_bar_index.py 必须 7/7 PASS")
    code, tail = run_script("verify_bar_index.py", tail=10)
    print(tail)
    checker.check("verify_bar_index.py 7/7 PASS", code == 0 and "7/7" in tail,
                  f"exit={code}")


# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser(description="P4 lead 接入真实乐句检索种子验收")
    parser.add_argument("--skip-sub", action="store_true",
                        help="跳过 verify_gate2.py / verify_bar_index.py 回归")
    args = parser.parse_args()

    tmp_dir = Path(tempfile.mkdtemp(prefix="p4_lead_retrieval_"))
    print("=" * 78)
    print("P4 · lead 接入「真实乐句检索种子」验收")
    print("=" * 78)
    print(f"python      : {sys.executable}")
    print(f"project     : {ROOT}")
    print(f"bar index   : {lead_mod._bar_index_path()}")
    print(f"env override: {os.environ.get(lead_mod.BAR_INDEX_ENV, '<未设置>')}")

    baseline = load_head_baseline(tmp_dir)
    print(f"改前基线    : {'git HEAD 源码（独立模块）' if baseline else '等价基线（hook 关闭）'}")

    idx = lead_mod._bar_index()
    print(f"索引        : {idx!r}")
    if idx is None:
        print(f"[FAIL] 索引不可用：{lead_mod._bar_index_path()}")
        return 1

    checker = Checker()
    check_before_after(checker, baseline)
    check_degrade(checker, baseline, tmp_dir)
    check_user_motif(checker, baseline)
    check_seed_stats(checker)
    if not args.skip_sub:
        check_regressions(checker)
    else:
        print("\n[skip] 未跑 verify_gate2.py / verify_bar_index.py 回归")

    print("\n" + "=" * 78)
    print(f"结果：{checker.passed}/{checker.total} PASS")
    if checker.failures:
        print("失败项：" + "，".join(checker.failures))
        print("=" * 78)
        return 1
    print("ALL PASS")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
