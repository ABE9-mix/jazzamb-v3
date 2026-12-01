# -*- coding: utf-8 -*-
"""P0-1 验收：爵士护栏与场景预设是否真的接在 serve 的参数路径上。

护栏（``jazzamb/mood/guardrails.py``）与场景预设（``jazzamb/mood/scenarios.py``）
历史上只在 scripts/ 里出现过，运行时从未接线。本脚本走 **serve 的真实参数
路径**（``serve.params_from_state()`` —— 整曲构建 / 目标参数展示的唯一入口）
验证四件事：

  1. ``MusicalParams(style="us_swing", bpm=80, swing=0.72)`` 进 → 出
     ``bpm >= 115 且 swing <= 0.55``，并打印完整修正记录；
  2. 修正日志格式与验收要求一致：``[serve] guardrails: [bpm:80->115, swing:0.72->0.55]``；
  3. 护栏幂等 + ``previous_bpm`` 单次步进约束（±8 BPM）在 serve 路径上生效；
  4. WebUI 的 5 个场景按钮（晨/日/黄昏/夜/空房）走
     ``POST /api/simulator {preset}`` → ``DebugState.apply_sensors()`` →
     ``serve.scenario_for_mood()``，落到 5 个场景预设，并把场景喂进护栏
     ``context["scenario"]``（低唤醒场景的 tension/density 上限因此生效）。

运行：python scripts\\verify_guardrails_wired.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

# WebUI 状态文件指向临时目录：本脚本会调用 apply_sensors()（/api/simulator 的真实
# 处理函数），它会写 state.json —— 绝不能覆盖用户正在用的 WebUI 状态。
_TMP = Path(tempfile.mkdtemp(prefix="jazzamb-guard-wired-"))
os.environ["JAZZAMB_STATE_FILE"] = str(_TMP / "state.json")

from jazzamb.contracts import MoodState, MusicalParams            # noqa: E402
import serve                                                      # noqa: E402
import web.app as webapp                                           # noqa: E402
from jazzamb.mood.guardrails import (                              # noqa: E402
    JP_CLUB_BPM_MAX,
    JP_CLUB_BPM_MIN,
    LOW_AROUSAL_DENSITY_MAX,
    LOW_AROUSAL_TENSION_MAX,
    MAX_BPM_STEP,
    US_SWING_BPM_RAISED,
    US_SWING_LOW_BPM_SWING_CAP,
)
from jazzamb.mood.scenarios import SCENARIOS, scenario_names       # noqa: E402

TITLE = "P0-1 护栏接线验收（serve 真实参数路径）"
RESULTS: List[Tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"：{detail}" if detail else ""))
    RESULTS.append((name, bool(ok), detail))
    return bool(ok)


def section(title: str) -> None:
    print()
    print("=" * 84)
    print(title)
    print("=" * 84)


class _FakeState:
    """最小化「WebUI 状态」：mood=None 时 serve 走 state.params 兜底分支。"""

    def __init__(self, params: Dict[str, object], mood=None) -> None:
        self.lock = threading.RLock()
        self.params = dict(params)
        self.mood = mood


def _summary(p: MusicalParams) -> dict:
    return dict(style=p.style, bpm=p.bpm, swing=round(p.swing, 4),
                density=round(p.density, 4), airiness=round(p.airiness, 4),
                warmth=round(p.warmth, 4), tension=round(p.tension, 4))


def _print_adjustments(adjustments) -> None:
    if not adjustments:
        print("    修正记录: (无)")
        return
    print(f"    修正记录 ({len(adjustments)} 条):")
    for item in adjustments:
        print(f"      - {item['field']}: {item['before']!r} -> {item['after']!r} | {item['reason']}")


# --------------------------------------------------------------------------- #
# [1] 核心用例：非法参数进 serve 的真实参数路径
# --------------------------------------------------------------------------- #
def case_bad_params_through_serve():
    section("[1] us_swing + 80 BPM + swing 0.72 走 serve.params_from_state()")
    raw = MusicalParams(style="us_swing", bpm=80, swing=0.72, density=0.55,
                        airiness=0.45, warmth=0.65, tension=0.40, bars_per_segment=4)
    state = _FakeState(dict(style=raw.style, bpm=raw.bpm, swing=raw.swing,
                            density=raw.density, airiness=raw.airiness,
                            warmth=raw.warmth, tension=raw.tension, bars_per_segment=4))
    serve._GUARD_STATE["previous_bpm"] = None    # 全新的进程：没有「上一次生效的 bpm」
    serve._GUARD_STATE["log_key"] = None
    print(f"  入口参数(raw): {json.dumps(_summary(raw), ensure_ascii=False)}")

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out = serve.params_from_state(state)
    captured = buf.getvalue()

    print(f"  出口参数(guarded): {json.dumps(_summary(out), ensure_ascii=False)}")
    status = serve.guardrail_status()
    _print_adjustments(status["adjustments"])
    print(f"  场景 context.scenario={status['scenario']}  "
          f"previous_bpm={status['previous_bpm']}")

    check("输出 bpm >= 115", out.bpm >= US_SWING_BPM_RAISED, f"after={out.bpm}")
    check("输出 swing <= 0.55", out.swing <= US_SWING_LOW_BPM_SWING_CAP,
          f"after={out.swing:.2f}")
    check("调整记录含 bpm 与 swing",
          {a["field"] for a in status["adjustments"]} >= {"bpm", "swing"},
          f"fields={sorted({a['field'] for a in status['adjustments']})}")
    check("同一个 params 对象未被就地修改（护栏只返回新对象）",
          raw.bpm == 80 and abs(raw.swing - 0.72) < 1e-9, f"raw={_summary(raw)}")

    # 整曲构建入口拿到的就是护栏后的参数
    plan = serve.build_arrangement(out.style, out, 32)
    print(f"  build_arrangement 收到的 plan.params.bpm={plan.params.bpm} "
          f"swing={plan.params.swing:.2f}（{len(plan.sections)} 段 / {plan.total_bars} 小节）")
    check("build_arrangement 收到的是护栏后的 bpm", plan.params.bpm >= US_SWING_BPM_RAISED,
          f"plan.bpm={plan.params.bpm}")
    return captured, out


# --------------------------------------------------------------------------- #
# [2] 日志格式（验收要求的字面格式）
# --------------------------------------------------------------------------- #
def case_log_format(captured: str):
    section("[2] 修正日志格式")
    lines = [ln for ln in captured.splitlines() if "[serve] guardrails:" in ln]
    for line in lines:
        print(f"  {line}")
    want = "[serve] guardrails: [bpm:80->115, swing:0.72->0.55]"
    check("日志含验收要求的修正串", any(want in ln for ln in lines),
          f"期望包含 {want!r}")
    check("日志带场景名 scenario=", any("scenario=" in ln for ln in lines),
          f"{len(lines)} 行")


# --------------------------------------------------------------------------- #
# [3] 幂等 + BPM 单次步进
# --------------------------------------------------------------------------- #
def case_idempotent_and_step_limit():
    section("[3] 幂等性 / previous_bpm 单次步进（同一条 serve 路径）")
    state = _FakeState(dict(style="us_swing", bpm=115, swing=0.55, density=0.55,
                            airiness=0.45, warmth=0.65, tension=0.40, bars_per_segment=4))
    before = serve.guardrail_status()["applied"]
    again = serve.params_from_state(state)
    status = serve.guardrail_status()
    print(f"  已护栏化参数再进一次: {json.dumps(_summary(again), ensure_ascii=False)}"
          f"  修正条数={len(status['adjustments'])}")
    check("护栏幂等（合法参数不再产生修正）", len(status["adjustments"]) == 0,
          f"adjustments={status['adjustments']}")
    check("护栏确实被调用", status["applied"] > before, f"applied={status['applied']}")

    # BPM 60 -> 140：单次只能迈 8 BPM
    serve._set_previous_bpm(60)
    fast = _FakeState(dict(style="us_swing", bpm=140, swing=0.5, density=0.55,
                           airiness=0.45, warmth=0.65, tension=0.40, bars_per_segment=4))
    jumped = serve.params_from_state(fast)
    step = abs(jumped.bpm - 60)
    print(f"  previous_bpm=60，目标 140 → serve 输出 bpm={jumped.bpm}（步进 {step}）")
    _print_adjustments(serve.guardrail_status()["adjustments"])
    check(f"单次 BPM 步进 <= {MAX_BPM_STEP}", step <= MAX_BPM_STEP,
          f"60 -> {jumped.bpm}")
    serve._GUARD_STATE["previous_bpm"] = None    # 复位：后续用例从「无基准」开始


# --------------------------------------------------------------------------- #
# [4] WebUI 5 个场景按钮 → 场景预设（走 /api/simulator 的真实处理函数）
# --------------------------------------------------------------------------- #
#: WebUI 按钮 preset → 期望的场景预设名
EXPECT_BY_PRESET = {
    "morning": "morning_light",        # 晨
    "day": "gathering_lively",         # 日
    "evening": "evening_dining",       # 黄昏
    "night": "late_night_unwinding",   # 夜
    "empty": "rainy_focus",            # 空房
}


def case_scenario_presets():
    section("[4] WebUI 场景按钮 → scenarios.py 的 5 个预设（apply_sensors 真实路径）")
    print(f"  WebUI SENSOR_PRESETS = {json.dumps(webapp.SENSOR_PRESETS, ensure_ascii=False)}")
    print(f"  scenarios.py 可用预设 = {scenario_names()}")
    state = webapp.state
    ok_map = True
    for preset, expect in EXPECT_BY_PRESET.items():
        state.apply_sensors({"preset": preset}, source="verify_guardrails_wired")
        scenario = serve.scenario_for_mood(state.mood)
        ok_map = ok_map and (scenario == expect)
        print(f"    preset={preset:<8} → time_of_day={state.mood.time_of_day:<8} "
              f"occupancy={state.mood.occupancy!s:<5} → scenario={scenario}")
        check(f"按钮 {preset} → 场景 {expect}", scenario == expect, f"got={scenario}")
    check("5 个按钮全部映射到 scenarios.py 的预设", ok_map, f"{len(EXPECT_BY_PRESET)}/5")
    check("场景名都在 scenarios.py 的表里",
          set(EXPECT_BY_PRESET.values()) <= set(SCENARIOS),
          f"{sorted(set(EXPECT_BY_PRESET.values()))}")


# --------------------------------------------------------------------------- #
# [5] 场景 → 护栏上下文 → 低唤醒/留白约束真的生效
# --------------------------------------------------------------------------- #
def case_scenario_feeds_guardrails():
    section("[5] 场景进了护栏 context（低唤醒场景的 tension/density 上限）")
    state = webapp.state
    for preset in ("evening", "night", "empty", "morning", "day"):
        state.apply_sensors({"preset": preset}, source="verify_guardrails_wired")
        scenario = serve.scenario_for_mood(state.mood)
        # 先把情绪拉满，确认护栏会把它们压回场景允许的上限
        with state.lock:
            state.mood.tension = 0.95
            state.mood.airiness = 0.90
        state._stage_params()
        params = serve.params_from_state(state)
        status = serve.guardrail_status()
        print(f"    {preset:<8} scenario={scenario:<20} → bpm={params.bpm:<4} "
              f"swing={params.swing:.3f} density={params.density:.3f} "
              f"tension={params.tension:.3f} airiness={params.airiness:.3f} "
              f"修正={len(status['adjustments'])} 条")
        low_arousal = scenario in ("evening_dining", "late_night_unwinding")
        if scenario == "evening_dining":
            check("evening_dining: tension <= 0.55", params.tension <= LOW_AROUSAL_TENSION_MAX,
                  f"{params.tension:.3f}")
            check("evening_dining: density <= 0.70", params.density <= LOW_AROUSAL_DENSITY_MAX,
                  f"{params.density:.3f}")
        if scenario == "late_night_unwinding":
            check("late_night: tension <= 0.55", params.tension <= LOW_AROUSAL_TENSION_MAX,
                  f"{params.tension:.3f}")
            check("late_night: density <= 0.70", params.density <= LOW_AROUSAL_DENSITY_MAX,
                  f"{params.density:.3f}")
        if scenario in ("rainy_focus", "morning_light", "gathering_lively"):
            # airiness 0.90 >= 0.80：留白-密度自洽 → density <= 0.35
            check(f"{scenario}: airiness>=0.80 时 density <= 0.35（留白自洽）",
                  params.density <= 0.35, f"{params.density:.3f}")
        if low_arousal:
            check(f"{scenario}: 低唤醒场景修正记录存在",
                  {"tension", "density"} <= {a["field"] for a in status["adjustments"]},
                  f"fields={sorted({a['field'] for a in status['adjustments']})}")
    # BPM 合法区间（场景不应把 bpm 推出风格区间）
    for style, lo, hi in (("jp_club_jazz", JP_CLUB_BPM_MIN, JP_CLUB_BPM_MAX),
                          ("us_swing", US_SWING_BPM_RAISED, 155)):
        push = _FakeState(dict(style=style, bpm=20, swing=0.7, density=0.9,
                              airiness=0.9, warmth=0.6, tension=0.9, bars_per_segment=4))
        serve._GUARD_STATE["previous_bpm"] = None
        p = serve.params_from_state(push)
        print(f"    极端输入 {style} 20BPM/swing0.7/airiness0.9 → bpm={p.bpm} swing={p.swing:.2f} "
              f"density={p.density:.2f}")
        check(f"{style} 极端输入被夹到 [{lo}, {hi}]", lo <= p.bpm <= hi, f"{p.bpm}")
        check(f"{style} 极端输入 swing <= 0.55", p.swing <= 0.55, f"{p.swing:.2f}")


# --------------------------------------------------------------------------- #
# [6] 场景预设可被 --scenario 钉住（serve.main 的 argparse 选项存在且可用）
# --------------------------------------------------------------------------- #
def case_cli_scenario():
    section("[6] --scenario 场景预设钉住（serve 启动参数）")
    state = _FakeState({}, mood=MoodState())
    for name in ("morning", "day", "evening", "night", "empty",
                 "morning_light", "gathering_lively", "evening_dining",
                 "late_night_unwinding", "rainy_focus"):
        before = serve._SCENARIO_OVERRIDE["name"]
        serve._SCENARIO_OVERRIDE["name"] = None
        got = serve._apply_scenario_preset(state, name)
        serve._SCENARIO_OVERRIDE["name"] = before
        ok = got in SCENARIOS
        print(f"    --scenario {name:<20} → {got}")
        check(f"--scenario {name} 落到真实预设", ok, f"{got}")
    serve._SCENARIO_OVERRIDE["name"] = None
    print("    （进程默认不钉住：scenario 跟随 WebUI 的 time_of_day / occupancy）")


def main() -> int:
    print("=" * 84)
    print(TITLE)
    print("=" * 84)
    print(f"Python: {sys.version.split()[0]}")
    print(f"serve: {Path(serve.__file__).resolve()}")
    print(f"临时状态文件: {os.environ['JAZZAMB_STATE_FILE']}（不碰用户 WebUI 状态）")

    captured, _ = case_bad_params_through_serve()
    case_log_format(captured)
    case_idempotent_and_step_limit()
    case_scenario_presets()
    case_scenario_feeds_guardrails()
    case_cli_scenario()

    print()
    print("=" * 84)
    print("验收汇总")
    print("=" * 84)
    fails = [n for n, ok, _ in RESULTS if not ok]
    for name, ok, _ in RESULTS:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print("-" * 84)
    print(f"通过项：{len(RESULTS) - len(fails)}/{len(RESULTS)}")
    all_pass = not fails
    print("ALL PASS" if all_pass else "FAIL：" + "；".join(fails))
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
