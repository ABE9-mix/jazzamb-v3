# -*- coding: utf-8 -*-
"""Agent-ProgressionDirections 验收：同风格、不同方向的 72 小节和声变化。

验收项：
  1. 8 风格：available_progressions(style) 长度 >= 2；alt_progression_id(style) != "core"；
     progression_for(style,16,alt) 与 core 逐和弦 name 不同；
  2. ArrangementGenerator._section_params：8 风格 × peak → alt，build → core；
  3. 端到端：bossa_lounge / jp_club_jazz 的 build_arrangement(style, params, 72) +
     ArrangementGenerator(plan, seed=7, backend="rag") 事件生成（只事件，不渲染），
     确认 peak 段 lead/rhythm 用的是 alt 和声；
  4. 旧默认不变：MusicalParams(...) 不传 progression_id → "core"，generate_lead /
     generate_rhythm_harmony 的结果与 git HEAD 版本逐事件一致；
  5. 旧回归：verify_gate2 42/42、verify_song_arc ALL PASS、verify_style_pack 102/102、
     verify_style_rhythm 104/104、verify_style_wiring 79/79；
  6. 打印方向审计：每个风格 core → alt 的池名 + 一小段 chord 名对比。

运行：
  py -3.10 scripts\\verify_style_directions.py
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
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
from jazzamb.engine.arrangement import ArrangementGenerator, build_arrangement  # noqa: E402
from jazzamb.engine.harmony import (  # noqa: E402
    alt_progression_id,
    available_progressions,
    progression_for,
)


@contextmanager
def _local_check_env():
    """本地检查期间的隔离环境：无用户动机、bar_index 指回项目默认路径。

    退出后恢复原值，避免污染 [5] 的旧回归 subprocess（verify_lead_retrieval 会检查
    用户动机文件存在性，verify_style_pack 会连带跑它）。
    """
    keys = ("JAZZAMB_MOTIF_FILE", "JAZZAMB_BAR_INDEX")
    prev = {k: os.environ.get(k) for k in keys}
    os.environ["JAZZAMB_MOTIF_FILE"] = str(
        Path(tempfile.gettempdir()) / "jazzamb-style-directions" / "no-motif.json")
    os.environ["JAZZAMB_BAR_INDEX"] = str(ROOT / "data" / "midi_library" / "bar_index.npz")
    try:
        yield
    finally:
        for k, v in prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

STYLES = (
    "jp_club_jazz",
    "us_swing",
    "bossa_lounge",
    "modal_nocturne",
    "blues_shuffle",
    "lofi_chill",
    "latin_jazz",
    "soul_jazz",
)
E2E_STYLES = ("bossa_lounge", "jp_club_jazz")
BARS = 16
TOTAL_BARS = 72
SEED = 7


class Checker:
    def __init__(self) -> None:
        self.total = 0
        self.passed = 0
        self.failures = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.total += 1
        if ok:
            self.passed += 1
            print(f"  [PASS] {name}" + (f"：{detail}" if detail else ""))
        else:
            self.failures.append(name)
            print(f"  [FAIL] {name}" + (f"：{detail}" if detail else ""))
        return bool(ok)

    def summary(self) -> bool:
        print("-" * 80)
        print(f"通过项：{self.passed}/{self.total}")
        if self.failures:
            print("未通过：" + "；".join(self.failures))
            print("STYLE DIRECTIONS: FAIL")
            return False
        print("STYLE DIRECTIONS: PASS")
        return True


def make_params(style: str) -> MusicalParams:
    return MusicalParams(
        style=style, bpm=110, swing=0.0, density=0.50,
        airiness=0.50, warmth=0.50, tension=0.30,
    )


def names(style: str, bars: int, pid: str) -> list:
    return [c.name for c in progression_for(style, bars, pid)]


# --------------------------------------------------------------------------- #
# [1] 数据层：8 风格都有 alt 池，且与 core 的 chord name 序列不同
# --------------------------------------------------------------------------- #
def check_pools(checker: Checker) -> None:
    print("\n[1] 8 风格进行池：available_progressions / alt_progression_id / core vs alt")
    print(f"  {'style':<16}{'pools':<34}{'alt':<16}{'diff':>6}")
    for style in STYLES:
        pools = available_progressions(style)
        alt = alt_progression_id(style)
        core_names = names(style, BARS, "core")
        alt_names = names(style, BARS, alt) if alt != "core" else core_names
        diff = sum(1 for a, b in zip(core_names, alt_names) if a != b)
        print(f"  {style:<16}{','.join(pools):<34}{alt:<16}{diff:>4}/{BARS}")
        checker.check(f"{style}: available_progressions 长度 >= 2", len(pools) >= 2,
                      f"pools={list(pools)}")
        checker.check(f"{style}: alt_progression_id != core 且属于可用池",
                      alt != "core" and alt in pools, f"alt={alt}")
        checker.check(f"{style}: progression_for(16,alt) 与 core 逐和弦 name 不同",
                      bool(alt_names) and alt_names != core_names, f"diff={diff}/{BARS}")


# --------------------------------------------------------------------------- #
# [2] ArrangementGenerator._section_params：peak → alt，build → core
# --------------------------------------------------------------------------- #
def check_section_params(checker: Checker) -> None:
    print("\n[2] ArrangementGenerator._section_params：8 风格 × peak → alt / build → core")
    for style in STYLES:
        plan = build_arrangement(style, make_params(style), TOTAL_BARS)
        gen = ArrangementGenerator(plan, seed=SEED, backend="rag")
        got = {sec.stage: gen._section_params(sec).progression_id for sec in plan.sections}
        alt = alt_progression_id(style)
        checker.check(f"{style}: peak 段 _section_params.progression_id == alt（{alt}）",
                      got.get("peak") == alt, f"got={got.get('peak')}")
        checker.check(f"{style}: build 段 _section_params.progression_id == core",
                      got.get("build") == "core", f"got={got.get('build')}")
        others = [k for k, v in got.items() if k != "peak"]
        checker.check(f"{style}: 其余 5 段保持 core",
                      all(got[k] == "core" for k in others),
                      f"{ {k: got[k] for k in others} }")
        # density scale 原逻辑保住：breath 0.60 / build2 1.05 仍生效
        scale_ok = True
        detail = []
        for sec in plan.sections:
            rp = gen._reuse_by_index.get(int(sec.index))
            scale = float(getattr(rp, "density_scale", 1.0) or 1.0) if rp is not None else 1.0
            expect = max(0.05, min(1.0, float(plan.params.density) * scale))
            actual = gen._section_params(sec).density
            if abs(actual - expect) > 1e-9:
                scale_ok = False
                detail.append(f"{sec.stage}:{actual}≠{expect}")
        checker.check(f"{style}: density_scale 逻辑保持", scale_ok, ";".join(detail) or "OK")


# --------------------------------------------------------------------------- #
# [3] 端到端：build_arrangement(72) + ArrangementGenerator(rag) 只生成事件
# --------------------------------------------------------------------------- #
class _ProgressionSpy:
    """把 lead / rhythm / melody_polish 三个模块的 progression_for 包一层记录调用参数。"""

    def __init__(self):
        import jazzamb.engine.lead as lead_mod
        import jazzamb.engine.melody_polish as melody_mod
        import jazzamb.engine.rhythm as rhythm_mod

        self.mods = (lead_mod, rhythm_mod, melody_mod)
        self.calls = []
        self._orig = {}

    def __enter__(self):
        for mod in self.mods:
            orig = mod.progression_for
            self._orig[mod] = orig

            def spy(style, bars, progression_id="core", _orig=orig):
                self.calls.append((style, bars, progression_id))
                return _orig(style, bars, progression_id)

            mod.progression_for = spy
        return self

    def __exit__(self, *exc):
        for mod in self.mods:
            mod.progression_for = self._orig[mod]
        return False


def check_e2e(checker: Checker) -> None:
    print("\n[3] 端到端：build_arrangement(72) + ArrangementGenerator(seed=7, backend='rag') 事件")
    for style in E2E_STYLES:
        plan = build_arrangement(style, make_params(style), TOTAL_BARS)
        gen = ArrangementGenerator(plan, seed=SEED, backend="rag")
        peak = next(sec for sec in plan.sections if sec.stage == "peak")
        alt = alt_progression_id(style)

        with _ProgressionSpy() as spy:
            lead_ev = gen._events_for(peak, "lead")
            lead_calls = [c[2] for c in spy.calls]
        with _ProgressionSpy() as spy2:
            comp_ev = gen._events_for(peak, "comp")
            rhythm_calls = [c[2] for c in spy2.calls]

        print(f"  {style}: peak={peak.index} bars={peak.bars}  "
              f"lead_events={len(lead_ev)} comp_events={len(comp_ev)}  "
              f"lead_calls={lead_calls} rhythm_calls={rhythm_calls}")
        checker.check(f"{style}: 端到端 peak _section_params.progression_id == alt",
                      gen._section_params(peak).progression_id == alt,
                      f"got={gen._section_params(peak).progression_id}")
        checker.check(f"{style}: peak lead 事件链的 progression_for 调用全是 alt",
                      bool(lead_calls) and all(x == alt for x in lead_calls),
                      f"{lead_calls}")
        checker.check(f"{style}: peak rhythm 事件链的 progression_for 调用全是 alt",
                      bool(rhythm_calls) and all(x == alt for x in rhythm_calls),
                      f"{rhythm_calls}")
        alt_seq = names(style, peak.bars, alt)
        core_seq = names(style, peak.bars, "core")
        diff = sum(1 for a, b in zip(alt_seq, core_seq) if a != b)
        checker.check(f"{style}: peak chord 序列来自 alt（与 core 有 {diff} 位不同）",
                      alt_seq != core_seq and diff > 0, f"diff={diff}/{peak.bars}")


# --------------------------------------------------------------------------- #
# [4] 旧默认不变：不传 progression_id → core；与 git HEAD 的 lead/rhythm 逐事件一致
# --------------------------------------------------------------------------- #
def _load_head_module(rel_path: str):
    """从 git HEAD 读旧版源码并在隔离 module 里加载（代码对象同进程，模块名独立）。"""
    src = subprocess.check_output(["git", "-C", str(ROOT), "show", f"HEAD:{rel_path}"])
    path = Path(tempfile.mkdtemp(prefix="jazzamb_style_directions_")) / Path(rel_path).name
    path.write_bytes(src)
    spec = importlib.util.spec_from_file_location("_jazzamb_head_" + Path(rel_path).stem, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _event_key(events) -> list:
    return [(round(float(e.beat), 4), int(e.pitch), round(float(e.duration), 4),
             int(e.velocity), str(e.bus), str(e.voice)) for e in events]


def check_old_default(checker: Checker) -> None:
    print("\n[4] 旧默认不变：MusicalParams().progression_id == 'core' 且与 git HEAD 逐事件一致")
    p = MusicalParams()
    checker.check("MusicalParams() 无参构造 progression_id == 'core'", p.progression_id == "core",
                  f"got={p.progression_id!r}")
    p2 = MusicalParams(style="bossa_lounge", bpm=100)
    checker.check("MusicalParams(style=...) 不传 progression_id → 'core'",
                  p2.progression_id == "core", f"got={p2.progression_id!r}")

    try:
        old_lead = _load_head_module("jazzamb/engine/lead.py")
        old_rhythm = _load_head_module("jazzamb/engine/rhythm.py")
        loaded = True
    except Exception as exc:  # noqa: BLE001
        old_lead = old_rhythm = None
        loaded = False
        print(f"    ! 读取 HEAD 旧版失败: {exc!r}")
    checker.check("git HEAD 旧版 lead.py / rhythm.py 可加载", loaded)

    from jazzamb.engine.lead import generate_lead
    from jazzamb.engine.rhythm import generate_rhythm_harmony

    if loaded:
        lead_same = 0
        rhythm_same = 0
        for style in STYLES:
            pp = make_params(style)
            new_lead = _event_key(generate_lead(pp, BARS, seed=42))
            old_l = _event_key(old_lead.generate_lead(pp, BARS, seed=42))
            new_rh = _event_key(generate_rhythm_harmony(pp, BARS))
            old_r = _event_key(old_rhythm.generate_rhythm_harmony(pp, BARS))
            lead_same += int(new_lead == old_l)
            rhythm_same += int(new_rh == old_r)
            if new_lead != old_l:
                checker.check(f"{style}: generate_lead 默认与 HEAD 一致", False, "mismatch")
            if new_rh != old_r:
                checker.check(f"{style}: generate_rhythm_harmony 默认与 HEAD 一致", False, "mismatch")
        checker.check("8 风格 generate_lead 默认输出与 HEAD 逐事件一致", lead_same == len(STYLES),
                      f"{lead_same}/{len(STYLES)}")
        checker.check("8 风格 generate_rhythm_harmony 默认输出与 HEAD 逐事件一致",
                      rhythm_same == len(STYLES), f"{rhythm_same}/{len(STYLES)}")


# --------------------------------------------------------------------------- #
# [5] 旧回归（subprocess）
# --------------------------------------------------------------------------- #
def _run_regression(script_name: str, markers: tuple):
    script = ROOT / "scripts" / script_name
    candidates = [sys.executable]
    py310 = Path(r"C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe")
    if py310.exists():
        candidates.append(str(py310))
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    last = ""
    for exe in candidates:
        try:
            cp = subprocess.run([exe, str(script)], cwd=str(ROOT), capture_output=True,
                                text=True, encoding="utf-8", errors="replace",
                                timeout=900, env=env)
            out = (cp.stdout or "") + (cp.stderr or "")
            last = out[-400:]
            if all(m in out for m in markers):
                lines = [x.strip() for x in out.splitlines() if any(m in x for m in markers)]
                return True, " | ".join(lines[-2:])
        except Exception as exc:  # noqa: BLE001
            last = repr(exc)
    return False, last


def check_regressions(checker: Checker) -> None:
    print("\n[5] 旧回归（subprocess 真跑）")
    cases = [
        ("verify_gate2.py", ("42/42", "GATE 2: PASS"), "42/42"),
        ("verify_song_arc.py", ("RESULT: ALL PASS",), "ALL PASS"),
        ("verify_style_pack.py", ("102/102", "STYLE PACK: PASS"), "102/102"),
        ("verify_style_rhythm.py", ("104/104", "STYLE RHYTHM: PASS"), "104/104"),
        ("verify_style_wiring.py", ("79/79", "STYLE WIRING: ALL PASS"), "79/79"),
    ]
    for script_name, markers, label in cases:
        ok, line = _run_regression(script_name, markers)
        checker.check(f"{script_name} → {label}", ok, line[:240])


# --------------------------------------------------------------------------- #
# [6] 方向审计
# --------------------------------------------------------------------------- #
def print_direction_audit() -> None:
    print("\n[6] 方向审计：each style core → alt 的池名 + chord 名对比")
    print(f"  {'style':<16}{'core → alt':<26}{'bar0-3 core':<40}{'bar0-3 alt'}")
    for style in STYLES:
        alt = alt_progression_id(style)
        core = [c.name for c in progression_for(style, BARS, "core")][:4]
        altn = [c.name for c in progression_for(style, BARS, alt)][:4]
        print(f"  {style:<16}{'core → ' + alt:<26}{' · '.join(core):<40}{' · '.join(altn)}")


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--skip-regression", action="store_true", help="跳过 [5] 旧回归子进程")
    args = ap.parse_args()

    checker = Checker()
    print("JazzAmbient v3 · Agent-ProgressionDirections 验收（同风格、不同方向的和声变化）")
    with _local_check_env():
        check_pools(checker)
        check_section_params(checker)
        check_e2e(checker)
        check_old_default(checker)
    if not args.skip_regression:
        check_regressions(checker)
    print_direction_audit()
    print()
    return 0 if checker.summary() else 1


if __name__ == "__main__":
    raise SystemExit(main())
