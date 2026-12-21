# -*- coding: utf-8 -*-
"""RAG 多风格扩展 · rhythm.py 验收脚本（style-rhythm 的专属验收）。

验收项：
  1. 6 个新风格 × energy 0.25/0.5/0.8 三档：generate_rhythm_harmony(params, 16)
     返回 events；统计 drums/bass/comp/pad 每小节事件数；drums 非空、低音非空、
     鼓点覆盖拍位 >= 90%、事件按 beat 升序；
  2. 每个风格至少两档鼓型可区分（event 数或 beat 分布不同）；
  3. 风格互异：6 风格 drums 的 beat-position 指纹（16 分格 occupancy）两两不同，
     打印 6 行 fingerprint 摘要；
  4. 没有相邻 2 小节完全一样的 block（结构签名，不含力度）；
  5. 旧回归：verify_gate2.py → 42/42 PASS；verify_song_arc.py → ALL PASS。

运行：
  python scripts\\verify_style_rhythm.py
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

# 隔离真机上的用户动机文件（否则 user_groove 分支会进来，改掉无输入基线）。
os.environ.setdefault(
    "JAZZAMB_MOTIF_FILE",
    str(Path(tempfile.gettempdir()) / "jazzamb-style-rhythm" / "no-motif.json"),
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MusicalParams, NoteEvent  # noqa: E402
from jazzamb.engine.rhythm import generate_rhythm_harmony  # noqa: E402

STYLES = ("bossa_lounge", "modal_nocturne", "blues_shuffle", "lofi_chill", "latin_jazz", "soul_jazz")
ENERGIES = (0.25, 0.5, 0.8)
BARS = 16
VOICES = ("drums", "bass", "comp", "pad")
SWING_BY_STYLE = {
    "bossa_lounge": 0.0,
    "modal_nocturne": 0.0,
    "blues_shuffle": 0.66,
    "lofi_chill": 0.0,
    "latin_jazz": 0.0,
    "soul_jazz": 0.15,
}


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
        return ok

    def summary(self) -> bool:
        print("-" * 80)
        print(f"通过项：{self.passed}/{self.total}")
        if self.failures:
            print("未通过：" + "；".join(self.failures))
            print("STYLE RHYTHM: FAIL")
            return False
        print("STYLE RHYTHM: PASS")
        return True


def make_params(style: str, energy: float) -> MusicalParams:
    """energy 档 = 映射层投影到 MusicalParams.density 的取值。"""
    return MusicalParams(
        style=style,
        bpm=110,
        swing=SWING_BY_STYLE.get(style, 0.0),
        density=energy,
        airiness=0.50,
        warmth=0.60,
        tension=0.30,
    )


def voice_counts(events, bars: int = BARS) -> dict:
    """drums/bass/comp/pad 每小节事件数。"""
    c = Counter(e.voice for e in events)
    return {v: round(c.get(v, 0) / bars, 2) for v in VOICES}


def drum_beat_coverage(events, bars: int = BARS) -> float:
    """四分拍位覆盖：有鼓（含 shaker）的 beat 位置 / 全部 beat 位置。"""
    total = bars * 4
    covered = {int(math.floor(e.beat + 1e-9)) for e in events
               if e.voice == "drums" and 0 <= e.beat < total}
    return len(covered) / total if total else 0.0


def drum_occupancy(events, bars: int = BARS) -> str:
    """16 分格 occupancy 指纹：每个 16 分格是否被任一鼓事件占用（16 位 0/1 串）。"""
    slots = [0] * 16
    for e in events:
        if e.voice == "drums" and 0 <= e.beat < bars * 4:
            idx = int(round((e.beat % 4.0) / 0.25)) % 16
            slots[idx] = 1
    return "".join(str(x) for x in slots)


def block_sig(events, start_bar: int, n_bars: int):
    """块的结构签名（不含力度微扰）：voice / 相对 beat / pitch / duration 排序。"""
    lo, hi = start_bar * 4.0, (start_bar + n_bars) * 4.0
    return tuple(sorted(
        (e.voice, round(e.beat - lo, 4), e.pitch, round(e.duration, 4))
        for e in events if lo <= e.beat < hi
    ))


def block_dupes(events, bars: int = BARS) -> dict:
    """统计相邻 block 完全一样的次数：相邻 1 小节 / 滑动 2 小节窗 / 相邻不重叠 2 小节。"""
    one = sum(1 for i in range(bars - 1) if block_sig(events, i, 1) == block_sig(events, i + 1, 1))
    slide2 = sum(1 for i in range(bars - 3)
                 if block_sig(events, i, 2) == block_sig(events, i + 1, 2))
    pair2 = sum(1 for i in range(0, bars - 3, 2)
                if block_sig(events, i, 2) == block_sig(events, i + 2, 2))
    return {"adj1": one, "slide2": slide2, "pair2": pair2}


def _run_regression(script_name: str, success_marker: str):
    """用当前解释器（必要时换 Python 3.10）跑旧回归脚本，返回 (ok, 摘要)。"""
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
                                text=True, encoding="utf-8", errors="replace", timeout=600, env=env)
            out = (cp.stdout or "") + (cp.stderr or "")
            last = out[-500:]
            if success_marker in out:
                lines = [x.strip() for x in out.splitlines()
                         if ("通过项" in x or success_marker in x or "ALL PASS" in x)]
                return True, " | ".join(lines[-2:])
        except Exception as exc:  # noqa: BLE001
            last = repr(exc)
            continue
    return False, last


def main() -> int:
    checker = Checker()
    print("JazzAmbient v3 · RAG 多风格扩展 · 节奏声部（rhythm.py）验收")

    all_events = {}
    crashed = []
    for style in STYLES:
        for energy in ENERGIES:
            try:
                ev = generate_rhythm_harmony(make_params(style, energy), BARS)
                all_events[(style, energy)] = ev
            except Exception as exc:  # noqa: BLE001
                crashed.append(f"{style}@{energy}: {exc!r}")
                all_events[(style, energy)] = []
    checker.check("6 风格 × 3 档全部生成，无异常（无 crash / ZeroDivisionError）",
                  not crashed, f"{len(all_events)} 组" if not crashed else "; ".join(crashed))

    print("\n[1] 三档 × 六风格：每小节事件数 / 鼓点拍位覆盖")
    print(f"  {'style':<15}{'energy':<8}{'drums':>8}{'bass':>8}{'comp':>8}{'pad':>8}{'cover':>9}")
    for style in STYLES:
        for energy in ENERGIES:
            ev = all_events[(style, energy)]
            vc = voice_counts(ev)
            cov = drum_beat_coverage(ev)
            print(f"  {style:<15}{energy:<8.2f}{vc['drums']:>8.2f}{vc['bass']:>8.2f}"
                  f"{vc['comp']:>8.2f}{vc['pad']:>8.2f}{cov * 100:>8.1f}%")
            if ev:
                checker.check(f"{style}@{energy} drums 非空", vc["drums"] > 0, f"{vc['drums']:.2f}/bar")
                checker.check(f"{style}@{energy} bass 非空", vc["bass"] > 0, f"{vc['bass']:.2f}/bar")
                checker.check(f"{style}@{energy} comp/pad 非空",
                              vc["comp"] > 0 and vc["pad"] > 0, f"comp={vc['comp']:.2f} pad={vc['pad']:.2f}")
                checker.check(f"{style}@{energy} 鼓点覆盖拍位 >= 90%", cov >= 0.90, f"{cov * 100:.1f}%")
                ordered = all(ev[i].beat <= ev[i + 1].beat for i in range(len(ev) - 1))
                checker.check(f"{style}@{energy} events 按 beat 升序", ordered, f"n={len(ev)}")

    print("\n[2] 鼓型分档可区分（event 数 / beat 分布）")
    for style in STYLES:
        counts = [sum(1 for e in all_events[(style, e)] if e.voice == "drums") for e in ENERGIES]
        fps = [drum_occupancy(all_events[(style, e)]) for e in ENERGIES]
        distinguishable = len(set(counts)) >= 2 or len(set(fps)) >= 2
        checker.check(f"{style} 至少两档鼓型可区分", distinguishable,
                      f"drums 总数 {counts} / 指纹种类 {len(set(fps))}")

    print("\n[3] 6 风格 drums beat-position 指纹（16 分格 occupancy，density=0.5）")
    fp_map = {s: drum_occupancy(all_events[(s, 0.5)]) for s in STYLES}
    for s in STYLES:
        print(f"  {s:<15} {fp_map[s]}  ({fp_map[s].count('1')}/16 格)")
    pairs = [(a, b) for i, a in enumerate(STYLES) for b in STYLES[i + 1:] if fp_map[a] == fp_map[b]]
    checker.check("6 风格指纹两两不同（density=0.5）", not pairs, f"collisions={pairs}")
    for energy in ENERGIES:
        fps = {s: drum_occupancy(all_events[(s, energy)]) for s in STYLES}
        same = len(set(fps.values())) < len(STYLES)
        checker.check(f"6 风格指纹两两不同（density={energy}）", not same,
                      f"{len(set(fps.values()))}/6 唯一")

    print("\n[4] 相邻 2 小节 block 完全一样检查（结构签名，不含力度）")
    dup_total = 0
    for style in STYLES:
        for energy in ENERGIES:
            d = block_dupes(all_events[(style, energy)])
            dup_total += d["adj1"] + d["slide2"] + d["pair2"]
            if any(d.values()):
                print(f"    ! {style}@{energy}: {d}")
    checker.check("无相邻 2 小节完全一样 block", dup_total == 0, f"dupes={dup_total}")

    print("\n[5] 旧回归")
    ok2, line2 = _run_regression("verify_gate2.py", "GATE 2: PASS")
    checker.check("verify_gate2.py → 42/42 PASS", ok2 and "42/42" in line2, line2[:160])
    ok3, line3 = _run_regression("verify_song_arc.py", "RESULT: ALL PASS")
    checker.check("verify_song_arc.py → ALL PASS", ok3, line3[:160])

    print()
    return 0 if checker.summary() else 1


if __name__ == "__main__":
    raise SystemExit(main())
