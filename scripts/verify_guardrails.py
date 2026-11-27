# -*- coding: utf-8 -*-
"""JazzAmbient v4.1 爵士护栏层自动验收。

覆盖规范 2.1 与任务书要求的 5 个极端输入：
  1. 80 BPM 的 us_swing 重摇摆 -> 提升 BPM 且降低 swing；
  2. airiness=0.95 + density=0.90 -> density 被压到 <= 0.35；
  3. evening_dining + tension=0.95 -> tension <= 0.55；
  4. jp_club_jazz + swing=0.66 -> swing <= 0.15；
  5. BPM 60 -> 140 单次变化 -> 单次步进被限制在 8 BPM 内。

每项打印清洗前/后的参数和完整 adjustments，最后汇总 PASS/FAIL。
运行：python scripts/verify_guardrails.py
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

# 允许从任意工作目录执行
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MusicalParams  # noqa: E402
from jazzamb.mood.guardrails import (  # noqa: E402
    AIRINESS_HIGH_DENSITY_MAX,
    JP_CLUB_SWING_MAX,
    LOW_AROUSAL_TENSION_MAX,
    MAX_BPM_STEP,
    US_SWING_BPM_RAISED,
    apply_jazz_guardrails,
)

RESULTS: List[Tuple[str, bool, str]] = []


def _summary(params: MusicalParams) -> Dict[str, Any]:
    """输出用的精简参数字典。"""
    return {
        "style": params.style,
        "bpm": params.bpm,
        "swing": round(params.swing, 4),
        "density": round(params.density, 4),
        "airiness": round(params.airiness, 4),
        "warmth": round(params.warmth, 4),
        "tension": round(params.tension, 4),
    }


def _fields(result) -> List[str]:
    return [item.get("field", "") for item in result.adjustments]


def _print_case(
    index: int,
    title: str,
    before: MusicalParams,
    context: dict,
    result,
    checks: List[Tuple[str, bool, str]],
) -> None:
    """打印单个用例的 before/after/adjustments 与断言行。"""
    print("\n" + "=" * 82)
    print(f"[{index}] {title}")
    print(f"  context : {json.dumps(context, ensure_ascii=False)}")
    print(f"  before  : {json.dumps(_summary(before), ensure_ascii=False)}")
    print(f"  after   : {json.dumps(_summary(result.params), ensure_ascii=False)}")
    print(f"  valid   : {result.valid}")
    print(f"  adjustments ({len(result.adjustments)}):")
    if result.adjustments:
        for adjustment in result.adjustments:
            print(
                "    - {field}: {before!r} -> {after!r} | {reason}".format(
                    **adjustment
                )
            )
    else:
        print("    (无)")

    case_ok = bool(result.valid)
    print("  checks:")
    for label, ok, detail in checks:
        print(f"    [{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
        case_ok = case_ok and ok
    print(f"  本项结果: {'PASS' if case_ok else 'FAIL'}")
    RESULTS.append((title, case_ok, "; ".join(label for label, ok, _ in checks if not ok)))


def case_1_us_swing_low_bpm_heavy_swing() -> None:
    before = MusicalParams(
        style="us_swing", bpm=80, swing=0.72, density=0.55,
        airiness=0.45, warmth=0.65, tension=0.40,
    )
    context = {"scenario": "gathering_lively", "source": "verify_guardrails"}
    result = apply_jazz_guardrails(before, context)
    checks = [
        ("BPM 提升到 >= 115", result.params.bpm >= US_SWING_BPM_RAISED,
         f"after={result.params.bpm}"),
        ("swing 从 0.72 降低", result.params.swing < before.swing,
         f"after={result.params.swing:.2f}"),
        ("adjustments 同时记录 bpm 与 swing",
         "bpm" in _fields(result) and "swing" in _fields(result),
         f"fields={_fields(result)}"),
    ]
    _print_case(1, "超低 BPM us_swing 重摇摆 -> 提升 BPM + 降低 Swing",
                before, context, result, checks)


def case_2_high_airiness_high_density() -> None:
    before = MusicalParams(
        style="jp_club_jazz", bpm=112, swing=0.0, density=0.90,
        airiness=0.95, warmth=0.60, tension=0.30,
    )
    context = {"source": "verify_guardrails"}
    result = apply_jazz_guardrails(before, context)
    linear_cap = max(0.15, 1.0 - before.airiness)
    checks = [
        ("density <= 0.35", result.params.density <= AIRINESS_HIGH_DENSITY_MAX,
         f"after={result.params.density:.4f}"),
        ("density 同时满足 max(0.15, 1-airiness)",
         result.params.density <= linear_cap,
         f"cap={linear_cap:.4f}, after={result.params.density:.4f}"),
        ("adjustments 记录 density", "density" in _fields(result),
         f"fields={_fields(result)}"),
    ]
    _print_case(2, "超高留白 0.95 + 超高密度 0.90 -> density 被压到 <= 0.35",
                before, context, result, checks)


def case_3_evening_dining_high_tension() -> None:
    before = MusicalParams(
        style="jp_club_jazz", bpm=112, swing=0.0, density=0.90,
        airiness=0.40, warmth=0.75, tension=0.95,
    )
    context = {"scenario": "evening_dining", "source": "preset_apply"}
    result = apply_jazz_guardrails(before, context)
    checks = [
        ("tension <= 0.55", result.params.tension <= LOW_AROUSAL_TENSION_MAX,
         f"after={result.params.tension:.4f}"),
        ("density <= 0.70", result.params.density <= 0.70,
         f"after={result.params.density:.4f}"),
        ("adjustments 记录 tension 与 density",
         "tension" in _fields(result) and "density" in _fields(result),
         f"fields={_fields(result)}"),
    ]
    _print_case(3, "夜间用餐 + 高张力 0.95 -> tension 被压到 <= 0.55",
                before, context, result, checks)


def case_4_jp_club_heavy_swing() -> None:
    before = MusicalParams(
        style="jp_club_jazz", bpm=112, swing=0.66, density=0.50,
        airiness=0.55, warmth=0.60, tension=0.30,
    )
    context = {"scenario": "evening_dining", "source": "manual_slider"}
    result = apply_jazz_guardrails(before, context)
    checks = [
        ("swing <= 0.15", result.params.swing <= JP_CLUB_SWING_MAX,
         f"after={result.params.swing:.4f}"),
        ("adjustments 记录 swing", "swing" in _fields(result),
         f"fields={_fields(result)}"),
    ]
    _print_case(4, "jp_club_jazz + swing 0.66 -> swing 被压到 <= 0.15",
                before, context, result, checks)


def case_5_bpm_step_limit() -> None:
    before = MusicalParams(
        style="jp_club_jazz", bpm=140, swing=0.0, density=0.50,
        airiness=0.55, warmth=0.60, tension=0.30,
    )
    context = {"previous_bpm": 60, "source": "bpm_change_event"}
    result = apply_jazz_guardrails(before, context)
    step = abs(result.params.bpm - context["previous_bpm"])
    checks = [
        ("单次 BPM 步进 <= 8", step <= MAX_BPM_STEP,
         f"60 -> {result.params.bpm}, step={step}"),
        ("adjustments 记录 bpm 步进", "bpm" in _fields(result),
         f"fields={_fields(result)}"),
        ("步进修正原因包含 BpmRamp",
         any(item.get("field") == "bpm" and "BpmRamp" in item.get("reason", "")
             for item in result.adjustments),
         "reason 已写明由 BpmRamp 继续逼近目标"),
    ]
    _print_case(5, "BPM 60 -> 140 单次变化 -> 限制步进",
                before, context, result, checks)


def main() -> int:
    print("=" * 82)
    print("JazzAmbient v4.1 爵士护栏验收 (jazzamb.mood.guardrails)")
    print("=" * 82)

    case_1_us_swing_low_bpm_heavy_swing()
    case_2_high_airiness_high_density()
    case_3_evening_dining_high_tension()
    case_4_jp_club_heavy_swing()
    case_5_bpm_step_limit()

    print("\n" + "=" * 82)
    print("验收汇总")
    print("=" * 82)
    for title, ok, failed_checks in RESULTS:
        suffix = "" if ok else f"  <- 失败项: {failed_checks}"
        print(f"  [{'PASS' if ok else 'FAIL'}] {title}{suffix}")

    all_pass = all(ok for _, ok, _ in RESULTS)
    print("\n" + ("ALL PASS" if all_pass else "FAIL: 存在未通过项"))
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
