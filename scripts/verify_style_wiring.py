# -*- coding: utf-8 -*-
"""RAG 多风格扩展 v8.0 · 护栏 / 映射 / 音色 / 场景 style wiring 验收。

覆盖六新风格的接线：
  1. style_registry：ALL_STYLES 8 个 + 中文名 + BPM 范围表 + 默认 swing；
  2. mapper._style_step 接受全部新风格（连续 2 次切换生效）、未知回退 jp_club_jazz；
  3. mapper.map 的 BPM / swing 逐风格公式（含旧 jp/us 数值不变）；
  4. guardrails：新风格 BPM 夹紧 + swing 上限；
  5. timbre_orchestrator.validate_palettes() 通过 + 8 个 PALETTES 五 role 齐全；
  6. 旧回归：verify_guardrails.py / verify_guardrails_wired.py / verify_gate2.py。

运行：python scripts\\verify_style_wiring.py
"""
from __future__ import annotations

import subprocess
import sys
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

from jazzamb.contracts import MoodState, MusicalParams  # noqa: E402
from jazzamb.mood.guardrails import apply_jazz_guardrails  # noqa: E402
from jazzamb.mood.mapper import MoodMapper  # noqa: E402
from jazzamb.mood.style_registry import (  # noqa: E402
    ALL_STYLES,
    STYLE_BPM,
    STYLE_LABELS,
    STYLE_SWING,
)

try:  # 直接 import 会触发 jazzamb.output.__init__（依赖 sounddevice），无该库时按文件加载
    from jazzamb.output.timbre_orchestrator import PALETTES, ROLES, TimbreOrchestrator  # noqa: E402
except ModuleNotFoundError:  # pragma: no cover - 精简 Python 环境下走文件加载
    import importlib.util

    _spec = importlib.util.spec_from_file_location(
        "jazzamb_timbre_orchestrator", ROOT / "jazzamb" / "output" / "timbre_orchestrator.py"
    )
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name] = _mod
    _spec.loader.exec_module(_mod)
    PALETTES, ROLES, TimbreOrchestrator = _mod.PALETTES, _mod.ROLES, _mod.TimbreOrchestrator

RESULTS: List[Tuple[str, bool, str]] = []

NEW_STYLES = ("bossa_lounge", "modal_nocturne", "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz")

# 规格表给出的新风格 BPM 范围 / 默认 swing / 公式基数（bpm = round(base + span*e)）
EXPECTED_BPM = {
    "bossa_lounge": (88, 100, 112, 118),
    "modal_nocturne": (66, 72, 88, 96),
    "blues_shuffle": (92, 104, 124, 132),
    "lofi_chill": (68, 76, 88, 92),
    "latin_jazz": (96, 106, 122, 130),
    "soul_jazz": (92, 100, 120, 128),
}
EXPECTED_SWING = {
    "jp_club_jazz": 0.0,
    "us_swing": 0.66,
    "bossa_lounge": 0.0,
    "modal_nocturne": 0.0,
    "blues_shuffle": 0.66,
    "lofi_chill": 0.0,
    "latin_jazz": 0.0,
    "soul_jazz": 0.15,
}
EXPECTED_FORMULA = {
    "bossa_lounge": (96, 14),
    "modal_nocturne": (70, 16),
    "blues_shuffle": (96, 24),
    "lofi_chill": (72, 16),
    "latin_jazz": (102, 20),
    "soul_jazz": (98, 20),
}
EXPECTED_SWING_MAX = {
    "bossa_lounge": 0.10,
    "modal_nocturne": 0.10,
    "blues_shuffle": 0.72,
    "lofi_chill": 0.10,
    "latin_jazz": 0.10,
    "soul_jazz": 0.35,
}
EXPECTED_LABELS = {
    "jp_club_jazz": "日系俱乐部爵士",
    "us_swing": "美式摇摆",
    "bossa_lounge": "波萨诺瓦",
    "modal_nocturne": "调式夜曲",
    "blues_shuffle": "蓝调摇摆",
    "lofi_chill": "慵懒 Lo-fi",
    "latin_jazz": "拉丁爵士",
    "soul_jazz": "灵魂爵士",
}


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"：{detail}" if detail else ""))
    RESULTS.append((name, bool(ok), detail))
    return bool(ok)


def section(title: str) -> None:
    print()
    print("=" * 88)
    print(title)
    print("=" * 88)


# --------------------------------------------------------------------------- #
# [1] 注册表
# --------------------------------------------------------------------------- #
def check_registry() -> None:
    section("[1] style_registry：ALL_STYLES 8 个 + 中文名 + BPM 表 + 默认 swing")
    print(f"  ALL_STYLES = {ALL_STYLES}")
    check("ALL_STYLES 恰好 8 个且无重复", len(ALL_STYLES) == 8 and len(set(ALL_STYLES)) == 8, str(len(ALL_STYLES)))
    check("ALL_STYLES 顺序与规定一致", tuple(ALL_STYLES) == (
        "jp_club_jazz", "us_swing", "bossa_lounge", "modal_nocturne",
        "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz"))
    check("STYLE_LABELS 覆盖 8 个且中文名正确", STYLE_LABELS == EXPECTED_LABELS)
    check("STYLE_BPM 覆盖 8 个且为 4 元组", set(STYLE_BPM) == set(ALL_STYLES)
          and all(len(v) == 4 for v in STYLE_BPM.values()))
    for style in NEW_STYLES:
        check(f"STYLE_BPM[{style}] 与规格表一致", STYLE_BPM.get(style) == EXPECTED_BPM[style],
              f"{STYLE_BPM.get(style)}")
    check("STYLE_SWING 8 个值全部正确", STYLE_SWING == EXPECTED_SWING, str(STYLE_SWING))


# --------------------------------------------------------------------------- #
# [2] _style_step 接受新风格（连续两次后生效）
# --------------------------------------------------------------------------- #
def check_style_step() -> None:
    section("[2] mapper._style_step：8 风格白名单，连续 2 次后生效")
    for style in NEW_STYLES:
        m = MoodMapper()
        first_current = m._style_step("jp_club_jazz")
        once = m._style_step(style)
        twice = m._style_step(style)
        ok = first_current == "jp_club_jazz" and once == "jp_club_jazz" and twice == style
        check(f"_style_step（{style}）第一次不切、连续两次生效", ok,
              f"0:{first_current} 1:{once} 2:{twice}")
    m = MoodMapper()
    check("未知 style 回退 jp_club_jazz", m._style_step("not_a_style") == "jp_club_jazz")
    # 走公开 map 路径同样生效
    mm = MoodMapper()
    mm.map(MoodState(style="jp_club_jazz"))
    mm.map(MoodState(style="soul_jazz"))
    got = mm.map(MoodState(style="soul_jazz")).style
    check("map() 走两次后 style 为 soul_jazz", got == "soul_jazz", got)


# --------------------------------------------------------------------------- #
# [3] mapper.map 的 BPM / swing 公式
# --------------------------------------------------------------------------- #
def check_mapper_formula() -> None:
    section("[3] mapper.map：逐风格 BPM 公式（e=clamp((energy-0.2)/0.6)）与 swing")
    for style in NEW_STYLES:
        base, span = EXPECTED_FORMULA[style]
        vals = []
        okay = True
        for energy in (0.2, 0.5, 0.8):
            m = MoodMapper()
            p = m.map(MoodState(style=style, energy=energy))
            e = max(0.0, min(1.0, (energy - 0.2) / 0.6))
            expected = round(base + span * e)
            vals.append(p.bpm)
            okay = okay and p.bpm == expected and p.swing == EXPECTED_SWING[style] and p.style == style
        check(f"{style}：bpm/ swing 公式正确", okay, f"energy .2/.5/.8 -> {vals}")
        # 全能量段都在规格范围
        lo, _, _, hi = EXPECTED_BPM[style]
        inrange = all(
            lo <= MoodMapper().map(MoodState(style=style, energy=round(i / 10, 1))).bpm <= hi
            for i in range(0, 11)
        )
        check(f"{style}：全能量段 bpm 落在 {lo}~{hi}", inrange)
    # 旧两风格公式数值不变
    old = []
    for style, exp in (("jp_club_jazz", (105, 124)), ("us_swing", (130, 145))):
        low = MoodMapper().map(MoodState(style=style, energy=0.2)).bpm
        high = MoodMapper().map(MoodState(style=style, energy=0.8)).bpm
        old.append((style, low, high))
        check(f"旧公式不变 {style}: .2->{exp[0]}, .8->{exp[1]}", (low, high) == exp,
              f"got {low},{high}")
    print(f"  旧公式：{old}")


# --------------------------------------------------------------------------- #
# [4] guardrails 新风格夹紧
# --------------------------------------------------------------------------- #
def check_guardrails() -> None:
    section("[4] guardrails：新风格 BPM 夹紧 + swing 上限")
    for style in NEW_STYLES:
        max_bpm = EXPECTED_BPM[style][3]
        max_swing = EXPECTED_SWING_MAX[style]
        bad = MusicalParams(style=style, bpm=999, swing=0.99, density=0.50,
                            airiness=0.30, warmth=0.50, tension=0.30)
        r = apply_jazz_guardrails(bad, {})
        fields = {a["field"] for a in r.adjustments}
        check(f"{style} bpm=999 -> 夹回 {max_bpm}", r.valid and r.params.bpm == max_bpm,
              f"valid={r.valid} bpm={r.params.bpm}")
        check(f"{style} swing=0.99 -> 夹到 {max_swing:.2f}", r.params.swing == max_swing,
              f"swing={r.params.swing:.4f}")
        check(f"{style} 修正记录含 bpm+swing", {"bpm", "swing"} <= fields, str(sorted(fields)))
        low = apply_jazz_guardrails(MusicalParams(style=style, bpm=1, swing=0.0,
                                                  density=0.50, airiness=0.30,
                                                  warmth=0.50, tension=0.30), {})
        check(f"{style} bpm=1 -> 夹回 {EXPECTED_BPM[style][0]}",
              low.params.bpm == EXPECTED_BPM[style][0], f"bpm={low.params.bpm}")
    # 合法值不产生修正
    legal = apply_jazz_guardrails(MusicalParams(style="bossa_lounge", bpm=105, swing=0.05,
                                                density=0.50, airiness=0.30, warmth=0.50,
                                                tension=0.30), {})
    check("合法参数无修正（幂等）", legal.adjustments == [] and legal.valid,
          f"adjustments={legal.adjustments}")


# --------------------------------------------------------------------------- #
# [5] 音色 palette
# --------------------------------------------------------------------------- #
def check_palettes() -> None:
    section("[5] timbre_orchestrator：validate_palettes + 8 个 PALETTES 五 role 齐全")
    orch = TimbreOrchestrator()
    bad = orch.validate_palettes()
    print(f"  validate_palettes() -> {bad}")
    check("validate_palettes() 通过", bad == [])
    check("validate_programs() 通过", orch.validate_programs() == [])
    check("PALETTES 共 8 个风格", set(PALETTES) == set(ALL_STYLES), str(sorted(PALETTES)))
    for style in ALL_STYLES:
        missing = [r for r in ROLES if r not in PALETTES.get(style, {})]
        sizes = [len(PALETTES.get(style, {}).get(r, [])) for r in ROLES]
        check(f"{style} 五 role 齐全且 2~4 个候选", not missing and all(2 <= n <= 4 for n in sizes),
              f"missing={missing} sizes={sizes}")
    print()
    print("  新风格音色名：")
    for style in NEW_STYLES:
        print(f"    {style}（{STYLE_LABELS[style]}）")
        for role in ROLES:
            names = " / ".join(t.name for t in PALETTES[style][role])
            print(f"      {role}: {names}")
    # 新风格之间不能雷同
    same_pairs = []
    for i, a in enumerate(NEW_STYLES):
        for b in NEW_STYLES[i + 1:]:
            same = (tuple(t.name for t in PALETTES[a]["lead"]) == tuple(t.name for t in PALETTES[b]["lead"])
                    and tuple(t.name for t in PALETTES[a]["comp"]) == tuple(t.name for t in PALETTES[b]["comp"])
                    and tuple(t.name for t in PALETTES[a]["drums"]) == tuple(t.name for t in PALETTES[b]["drums"]))
            if same:
                same_pairs.append((a, b))
    check("四个新 palette 互不雷同", not same_pairs, str(same_pairs))


def check_scenarios_and_web() -> None:
    section("[5b] scenarios.style_options 与 web.app 的 style 白名单")
    from jazzamb.mood.scenarios import SCENARIOS

    for name, scenario in SCENARIOS.items():
        missing = set(NEW_STYLES) - set(scenario.style_options)
        check(f"scenario {name} style_options 含六新风格", not missing, f"missing={sorted(missing)}")

    import ast

    src = (ROOT / "web" / "app.py").read_text(encoding="utf-8")
    hits = [ln.strip() for ln in src.splitlines() if 'if "style" in payload' in ln]
    allowed = None
    for line in hits:
        try:
            # 取 `in (...)` 的元组字面量
            allowed = ast.literal_eval(line[line.index("in (") + 3: line.rindex("):") + 1])
        except Exception:
            allowed = None
    check("web.app style 白名单只改一处且含 8 个风格",
          len(hits) == 1 and allowed is not None and set(allowed) == set(ALL_STYLES), str(allowed))


# --------------------------------------------------------------------------- #
# [6] 打印速览
# --------------------------------------------------------------------------- #
def print_summary_table() -> None:
    section("[6] 新风格速览（BPM 区间 / 典型 / 默认 swing / 音色名）")
    for style in NEW_STYLES:
        lo, tlo, thi, hi = STYLE_BPM[style]
        lead_names = ", ".join(t.name for t in PALETTES[style]["lead"])
        print(f"  {style:<14} {STYLE_LABELS[style]:<8} BPM {lo}-{hi}（典型 {tlo}-{thi}）"
              f"  swing {STYLE_SWING[style]:.2f}  高音色: {lead_names}")


# --------------------------------------------------------------------------- #
# [7] 旧回归
# --------------------------------------------------------------------------- #
def _numpy_python() -> str:
    """找能 import numpy 的 Python（verify_guardrails_wired 依赖 serve/numpy）。"""
    candidates = [
        sys.executable,
        r"C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe",
    ]
    for exe in dict.fromkeys(candidates):
        try:
            r = subprocess.run([exe, "-c", "import numpy"], capture_output=True, timeout=30)
            if r.returncode == 0:
                return exe
        except Exception:
            continue
    return sys.executable


def check_old_regressions() -> None:
    section("[7] 旧回归（subprocess）")
    exe = _numpy_python()
    print(f"  解释器: {exe}")
    jobs = [
        ("verify_guardrails.py", lambda out: "ALL PASS" in out),
        ("verify_guardrails_wired.py", lambda out: "ALL PASS" in out),
        ("verify_gate2.py", lambda out: "42/42" in out and "GATE 2: PASS" in out),
    ]
    for script, ok_fn in jobs:
        try:
            p = subprocess.run([exe, str(ROOT / "scripts" / script)], cwd=str(ROOT),
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=600)
            out = p.stdout or ""
            tail = "\n".join(out.strip().splitlines()[-3:])
            print(f"  --- {script} (rc={p.returncode}) ---")
            print("  " + tail.replace("\n", "\n  "))
            check(f"{script} 回归通过", p.returncode == 0 and ok_fn(out), f"rc={p.returncode}")
        except Exception as exc:  # noqa: BLE001
            check(f"{script} 回归通过", False, f"异常 {exc!r}")


def main() -> int:
    print("=" * 88)
    print("RAG 多风格扩展 v8.0 · style wiring 验收（style_registry / mapper / guardrails / timbre / scenarios / web）")
    print("=" * 88)

    check_registry()
    check_style_step()
    check_mapper_formula()
    check_guardrails()
    check_palettes()
    check_scenarios_and_web()
    print_summary_table()
    check_old_regressions()

    failed = [name for name, ok, _ in RESULTS if not ok]
    print()
    print("=" * 88)
    print(f"汇总：{len(RESULTS) - len(failed)}/{len(RESULTS)} PASS")
    if failed:
        print("FAIL: " + "；".join(failed))
        print("STYLE WIRING: FAIL")
        return 1
    print("STYLE WIRING: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
