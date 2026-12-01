# -*- coding: utf-8 -*-
"""P1-2 验收：段落复用（AABA）—— 采样次数 / 四项变换 / 复读相似度 / WAV 导出。

做七件事：

  1. **审计表**：72 小节 plan 的 6 段各自 ``source`` + ``transforms`` + 事件数变化；
  2. **采样次数**：断言 ``generate_full`` 调用 = 4（不是 6），并打印节省的采样量与时间；
  3. **变换有效性**（逐个验证，不允许空操作）：
       3.1 ``transpose``      音高集合整体平移，音程序列完全不变；
       3.2 ``sparsify``       事件数下降 30%~60%，强拍保留率 >= 80%；
       3.3 ``add_ghost_note`` 新增事件 velocity <= 60 且落在弱拍；
       3.4 ``change_timbre``  program 确实变了；
  4. **不可听出复读**：``build``（A）vs ``build2``（B 变奏）音高+节奏联合指纹相似度 < 0.5；
     同时给出 ``peak``（B 原样）vs ``build2`` 的相似度，证明变奏确实改写了原段；
  5. **WAV 导出**：``data/segments/reuse/`` 下 4 个唯一素材（intro / A / B / outro）
     + build2 变奏 + 两组对比（build↔build2、peak↔build2），可直接双击听。

**不加载 Transformer 模型**：本脚本把 ``jazzamb.engine.transformer_backend`` 整个
换成假模块（确定性假数据，按小节号产出五声部），因此只验证**复用逻辑本身**，
不占用 GPU / 内存（另一个 Agent 正在测 GPU，机器只剩 ~1.3 GB 可用内存）。

运行：
  python scripts\\verify_section_reuse.py
  python scripts\\verify_section_reuse.py --no-wav     # 跳过 WAV 导出（只做统计）
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import types
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

# --------------------------------------------------------------------------- #
# 0) 假 Transformer 后端（绝不 import 真模型）
# --------------------------------------------------------------------------- #
CALLS: List[dict] = []


def _make_voices(params, bars: int) -> Dict[str, list]:
    """按**小节号**确定性产出五声部事件（模拟真实模型的产出，不加载权重）。

    内容只由「小节号 + 采样请求长度」决定，与「这是第几段」无关——所以
    ``breath`` 拿到的 A 素材与 ``build`` 完全相同、``build2`` 拿到的 B 素材与
    ``peak`` 完全相同。**唯一的差别只有变换本身**，这是最苛刻的复读测试：
    相似度低就只能是变换真的改了音高/节奏。

    旋律走自然小调（可听、不刺耳），每小节 16 个事件（鼓 6 / comp 4 / lead 3 /
    bass 2 / pad 1），鼓点密度落在 Gate2 的 5.9~11.2 个/小节区间内。
    """
    from jazzamb.contracts import NoteEvent
    scale = (0, 2, 3, 5, 7, 8, 10)            # 自然小调
    # 采样请求长度不同 → 调中心不同（真实模型对不同长度请求产出也不同）
    req_shift = (int(bars) * 5) % 12

    def deg(bar: int, slot: int) -> int:
        h = int(hashlib.sha1(f"{bar}:{slot}".encode()).hexdigest()[:6], 16)
        return h % 14

    def pitch(root: int, bar: int, slot: int) -> int:
        d = deg(bar, slot) + req_shift
        return root + 12 * (d // 7) + scale[d % 7]

    voices = {v: [] for v in ("drums", "bass", "comp", "pad", "lead")}
    for bar in range(int(bars)):
        base = bar * 4.0
        # comp：4 个和声点（强拍 0/2 + 后半拍 1.5/2.5）
        for i, off in enumerate((0.0, 1.5, 2.0, 2.5)):
            voices["comp"].append(NoteEvent(base + off, pitch(48, bar, i), 0.5,
                                            78 + (i % 3) * 4, "harmony", "comp"))
        # pad：每小节一个长音
        voices["pad"].append(NoteEvent(base, pitch(60, bar, 10), 4.0, 62, "harmony", "pad"))
        # bass：根音 + 五度
        voices["bass"].append(NoteEvent(base, pitch(36, bar, 20), 1.5, 84, "rhythm", "bass"))
        voices["bass"].append(NoteEvent(base + 2.0, pitch(36, bar, 21), 1.0, 76,
                                        "rhythm", "bass"))
        # drums：ride 四分（spang-a-lang）+ 踩镲 2/4 拍，共 6 个/小节
        hat = (42, 44, 46)[deg(bar, 40) % 3]
        for k in range(4):
            voices["drums"].append(NoteEvent(base + k * 1.0, hat, 0.25, 70, "rhythm", "drums"))
        voices["drums"].append(NoteEvent(base + 1.0, 38, 0.25, 58, "rhythm", "drums"))
        voices["drums"].append(NoteEvent(base + 3.0, 38, 0.25, 58, "rhythm", "drums"))
        # lead：每小节 3 个音
        for i, off in enumerate((0.0, 1.0, 3.0)):
            voices["lead"].append(NoteEvent(base + off, pitch(72, bar, 30 + i), 0.75, 86,
                                            "lead", "lead"))
    for v in voices.values():
        v.sort(key=lambda e: (e.beat, e.pitch))
    return voices


class _FakeBackend:
    """替身：只记录调用次数，不加载任何权重。"""

    _inst = None

    @classmethod
    def instance(cls) -> "_FakeBackend":
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def generate_full(self, params, bars: int = 4, temperature=None) -> Dict[str, list]:
        CALLS.append(dict(bars=int(bars), bpm=float(getattr(params, "bpm", 0))))
        return _make_voices(params, bars)


def install_fake_backend() -> None:
    mod = types.ModuleType("jazzamb.engine.transformer_backend")
    mod.TransformerBackend = _FakeBackend
    mod.__doc__ = "P1-2 验收用替身（不加载模型）"
    sys.modules["jazzamb.engine.transformer_backend"] = mod


install_fake_backend()

# --------------------------------------------------------------------------- #
import numpy as np                                                        # noqa: E402

import jazzamb.engine.section_reuse as sr                                 # noqa: E402
from jazzamb.contracts import MusicalParams, NoteEvent                    # noqa: E402
from jazzamb.engine.arrangement import (                                  # noqa: E402
    ArrangementGenerator,
    build_arrangement,
)
from jazzamb.core.stem_rack import read_wav, render_stem                  # noqa: E402
from jazzamb.output.render import write_wav                               # noqa: E402
from jazzamb.output.timbre_orchestrator import TimbreOrchestrator         # noqa: E402

TOTAL_BARS = 72
SEED = 20261201
STYLE = "jp_club_jazz"
WAV_DIR = ROOT / "data" / "segments" / "reuse"
LANES = ("lead", "comp", "bass", "drums", "pad")
RESULTS: List[Tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"：{detail}" if detail else ""))
    RESULTS.append((name, bool(ok), detail))
    return bool(ok)


def section(title: str) -> None:
    print()
    print("=" * 100)
    print(title)
    print("=" * 100)


def _params() -> MusicalParams:
    return MusicalParams(style=STYLE, bpm=114, swing=0.0, density=0.50,
                         airiness=0.55, warmth=0.60, tension=0.30, bars_per_segment=4)


# --------------------------------------------------------------------------- #
# 1) 跑一遍 72 小节 plan（假后端），收集每段每声部事件
# --------------------------------------------------------------------------- #
def collect() -> dict:
    params = _params()
    plan = build_arrangement(STYLE, params, TOTAL_BARS)
    gen = ArrangementGenerator(plan, seed=SEED, backend="transformer")
    events: Dict[Tuple[int, str], List[NoteEvent]] = {}
    for sec in plan.sections:
        for role in sec.active_roles:
            events[(sec.index, role)] = gen._events_for(sec, role)
    return dict(params=params, plan=plan, gen=gen, events=events)


def flat_events(events: Dict[Tuple[int, str], List[NoteEvent]], index: int) -> List[NoteEvent]:
    out: List[NoteEvent] = []
    for (i, _role), evs in events.items():
        if i == index:
            out.extend(evs)
    out.sort(key=lambda e: (e.beat, e.pitch))
    return out


# --------------------------------------------------------------------------- #
# 3) 变换有效性
# --------------------------------------------------------------------------- #
def verify_transpose(info: dict) -> None:
    """3.1 音高集合整体平移，音程不变（取 build2 的 comp 声部）。"""
    gen, plan = info["gen"], info["plan"]
    rp = plan.reuse_for(4)
    material = gen._material_events[("B", "comp")]
    before = sr.slice_material(material, rp.bars, rp.bar_offset)
    after = sr.apply_transform(before, "transpose+3", info["params"], rp.bars, role="comp")

    pb = [e.pitch for e in before]
    pa = [e.pitch for e in after]
    shift = {a - b for a, b in zip(pa, pb)}
    intervals_before = [pb[i + 1] - pb[i] for i in range(len(pb) - 1)]
    intervals_after = [pa[i + 1] - pa[i] for i in range(len(pa) - 1)]
    folded = sum(1 for a, b in zip(pa, pb) if a - b != 3)
    print(f"  comp 声部 {len(before)} 音：音高 {min(pb)}..{max(pb)} → "
          f"{min(pa)}..{max(pa)}；位移集合={sorted(shift)}；八度折叠 {folded} 音")
    print(f"  音程序列前 8 个：before={intervals_before[:8]}  after={intervals_after[:8]}")
    check("transpose｜音高整体 +3（无八度折叠时位移唯一）", shift == {3},
          f"位移集合={sorted(shift)}")
    check("transpose｜音程序列完全不变（只是整体平移）",
          intervals_before == intervals_after,
          f"{len(intervals_before)} 个音程逐个相等")

    # 超音域折叠：把最高音顶到 120 再折回合法域
    hi = [NoteEvent(0.0, 120, 1.0, 80, "harmony", "comp"),
          NoteEvent(1.0, 20, 1.0, 80, "harmony", "comp")]
    folded_ev = sr.transpose(hi, 3)
    check("transpose｜超音域用八度折叠拉回 21..108",
          all(sr.PITCH_LO <= e.pitch <= sr.PITCH_HI for e in folded_ev),
          f"{[e.pitch for e in hi]} +3 → {[e.pitch for e in folded_ev]}")

    # 鼓组不移调（鼓键是乐器编号）
    drum_before = [e for e in gen._material_events[("B", "drums")] if e.voice == "drums"][:8]
    drum_after = sr.transpose(drum_before, 3)
    check("transpose｜鼓组不移调（鼓键不是音高）",
          [e.pitch for e in drum_before] == [e.pitch for e in drum_after],
          f"pitch={[e.pitch for e in drum_after]}")


def verify_sparsify(info: dict) -> None:
    """3.2 事件数下降 30%~60%，强拍保留率 >= 80%（取 breath 的 comp 声部）。"""
    gen, plan = info["gen"], info["plan"]
    rp = plan.reuse_for(3)
    material = gen._material_events[("A", "comp")]
    before = sr.slice_material(material, rp.bars, rp.bar_offset)
    keep = float(sr.parse_transform(rp.transforms[0])[1])
    after = sr.apply_transform(before, rp.transforms[0], info["params"], rp.bars, role="comp")

    drop = 1.0 - len(after) / max(1, len(before))
    strong = [e for e in before if sr.is_strong_beat(e.beat)]
    kept = {(round(e.beat, 4), int(e.pitch)) for e in after}
    strong_kept = [e for e in strong if (round(e.beat, 4), int(e.pitch)) in kept]
    retain = len(strong_kept) / max(1, len(strong))
    # 和弦音：长音（>= 1 拍）视为和声骨架
    longs = [e for e in before if e.duration >= 1.0]
    longs_kept = [e for e in longs if (round(e.beat, 4), int(e.pitch)) in kept]
    print(f"  comp 声部事件 {len(before)} → {len(after)}（下降 {drop * 100:.1f}%，"
          f"keep_weak={keep}）")
    print(f"  强拍 {len(strong)} 个，保留 {len(strong_kept)} 个（{retain * 100:.1f}%）；"
          f"长音 {len(longs)} 个，保留 {len(longs_kept)} 个"
          f"（{len(longs_kept) / max(1, len(longs)) * 100:.1f}%）")
    check("sparsify｜事件数下降 30%~60%", 0.30 <= drop <= 0.60, f"{drop * 100:.1f}%")
    check("sparsify｜强拍/和弦音保留率 >= 80%", retain >= 0.80, f"{retain * 100:.1f}%")
    check("sparsify｜确实删掉了事件（不是空操作）", len(after) < len(before),
          f"{len(before)} → {len(after)}")


def verify_ghost(info: dict) -> None:
    """3.3 新增事件 velocity <= 60 且落在弱拍（取 build2 的 drums 声部）。"""
    gen, plan = info["gen"], info["plan"]
    rp = plan.reuse_for(4)
    material = gen._material_events[("B", "drums")]
    before = sr.slice_material(material, rp.bars, rp.bar_offset)
    after = sr.apply_transform(before, "add_ghost_note", info["params"], rp.bars, role="drums")

    before_tokens = {(round(e.beat, 4), int(e.pitch), int(e.velocity)) for e in before}
    added = [e for e in after if (round(e.beat, 4), int(e.pitch), int(e.velocity))
             not in before_tokens]
    weak = [e for e in added if not sr.is_strong_beat(e.beat)]
    vel_ok = [e for e in added if e.velocity <= 60]
    pairs = max(1, (rp.bars + 1) // 2)
    print(f"  drums 声部 {len(before)} → {len(after)}；新增 {len(added)} 个 ghost note"
          f"（{rp.bars} 小节 / {pairs} 对，每 2 小节 1~2 个 → 期望 "
          f"{pairs}~{pairs * 2} 个）")
    print(f"  新增落点：{[(round(e.beat, 2), e.pitch, e.velocity) for e in added]}")
    print(f"  落点拍位（%4）：{[round(e.beat % 4.0, 2) for e in added]}")
    check("add_ghost_note｜确实新增了事件", len(added) >= pairs,
          f"{len(added)} 个（>= {pairs}）")
    check("add_ghost_note｜新增事件 velocity <= 60", len(vel_ok) == len(added),
          f"velocity={sorted({e.velocity for e in added})}")
    check("add_ghost_note｜新增事件全部落在弱拍（非 1/3 拍）", len(weak) == len(added),
          f"弱拍 {len(weak)}/{len(added)}")
    check("add_ghost_note｜数量落在 1~2 个/2 小节", pairs <= len(added) <= pairs * 2,
          f"{len(added)} 个 / {pairs} 对")


def verify_timbre(info: dict) -> None:
    """3.4 program 确实变了（build2 通过 TimbreOrchestrator 换同风格候选）。"""
    gen, plan = info["gen"], info["plan"]
    sec = plan.sections[4]
    orch = TimbreOrchestrator(seed=SEED)
    timbres = orch.assign_all(plan.style, info["params"].warmth,
                              info["params"].airiness, 0.5)
    changed = 0
    for role in sec.active_roles:
        base = timbres.get(role)
        new = gen._timbre_for(sec, role, timbres)
        ok = base is not None and new is not None and new.program != base.program
        changed += int(ok)
        print(f"  {role:<6}: {base.name}(prog {base.program}) → "
              f"{new.name}(prog {new.program})  {'换' if ok else '未换'}")
    check("change_timbre｜build2 段 program 确实变了", changed == len(sec.active_roles),
          f"{changed}/{len(sec.active_roles)} 个声部换了音色")
    # 非变奏段不应被换（peak 保持原音色）
    peak = plan.sections[2]
    same = all(gen._timbre_for(peak, role, timbres) is timbres.get(role)
               for role in peak.active_roles)
    check("change_timbre｜peak（B 基准段）音色保持不变", same,
          "只有 build2 段换音色")


# --------------------------------------------------------------------------- #
# 5) WAV 导出
# --------------------------------------------------------------------------- #
def _pad_add(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    n = max(len(a), len(b))
    width = a.shape[1] if a.ndim > 1 else 1
    out = np.zeros((n, width), dtype=np.float32)
    out[:len(a)] += a[:, :width]
    out[:len(b)] += b[:, :width]
    return out


def mix_section(info: dict, index: int, timbres: dict, tag: str) -> Tuple[np.ndarray, int]:
    """把一段的所有声部渲染成一份混音（每个声部一个 wav）。"""
    gen, plan = info["gen"], info["plan"]
    sec = plan.sections[index]
    sub = WAV_DIR / "stems" / tag
    sub.mkdir(parents=True, exist_ok=True)
    mixed = None
    sr = 44100
    for role in sec.active_roles:
        events = gen._events_for(sec, role)
        if not events:
            continue
        path = str(sub / f"{role}.wav")
        render_stem(role, events, sec.bars, plan.params.bpm, path,
                    timbre=gen._timbre_for(sec, role, timbres))
        audio, sr = read_wav(path)
        mixed = audio if mixed is None else _pad_add(mixed, audio)
    if mixed is None:
        return np.zeros((0, 2), dtype=np.float32), sr
    return mixed, sr


def _norm(audio: np.ndarray, peak: float = 0.92) -> np.ndarray:
    p = float(np.max(np.abs(audio))) or 1.0
    return (audio / p) * peak


def export_wavs(info: dict) -> dict:
    plan, params = info["plan"], info["params"]
    WAV_DIR.mkdir(parents=True, exist_ok=True)
    orch = TimbreOrchestrator(seed=SEED)
    timbres = orch.assign_all(plan.style, params.warmth, params.airiness, 0.5)
    spb = 60.0 / params.bpm

    # 素材 → 基准段（source == "self" 的那一段；复用段不是素材本体）
    material_sec = {rp.material: rp.section_index for rp in plan.reuse_of if not rp.reuses}
    variation_sec = next((rp.section_index for rp in plan.reuse_of if rp.source == "B"), None)

    out: Dict[str, str] = {}
    rendered: Dict[int, np.ndarray] = {}
    # 4 个唯一素材（intro / A / B / outro）
    for material in ("intro", "A", "B", "outro"):
        idx = material_sec[material]
        audio, srate = mix_section(info, idx, timbres, material)
        rendered[idx] = _norm(audio)
        path = str(WAV_DIR / f"{material}.wav")
        write_wav(path, rendered[idx], srate)
        sec = plan.sections[idx]
        print(f"  {material:<6} sec{idx} {sec.stage:<7} {sec.bars:>2} 小节 "
              f"→ {path}  ({len(rendered[idx]) / srate:.1f}s)")
        out[material] = path

    # build2 变奏（复用 B 素材 + 变换）
    b2_idx = variation_sec
    audio, srate = mix_section(info, b2_idx, timbres, "build2")
    rendered[b2_idx] = _norm(audio)
    path = str(WAV_DIR / "build2_variation.wav")
    write_wav(path, rendered[b2_idx], srate)
    print(f"  build2 sec{b2_idx} 变奏    {plan.sections[b2_idx].bars:>2} 小节 "
          f"→ {path}  ({len(rendered[b2_idx]) / srate:.1f}s)")
    out["build2"] = path

    # 两组对比：中间留 0.6s 静音
    gap = np.zeros((int(0.6 * srate), 2), dtype=np.float32)
    for name, a_idx in (("compare_build_vs_build2", material_sec["A"]),
                        ("compare_peak_vs_build2", material_sec["B"])):
        a, b = rendered.get(a_idx), rendered.get(b2_idx)
        if a is None or b is None:
            continue
        n = max(len(a), len(b))
        left = np.zeros((n, 2), dtype=np.float32)
        left[:len(a)] = a
        right = np.zeros((n, 2), dtype=np.float32)
        right[:len(b)] = b
        path = str(WAV_DIR / f"{name}.wav")
        write_wav(path, _norm(np.vstack([left, gap, right])), srate)
        print(f"  对比 {name}: sec{a_idx}({plan.sections[a_idx].stage}) → "
              f"sec{b2_idx}(build2)  → {path}")
        out[name] = path
    return out


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-wav", action="store_true", help="跳过 WAV 导出")
    args = ap.parse_args()

    print("=" * 100)
    print(f"P1-2 验收：段落复用（AABA）· {TOTAL_BARS} 小节 · style={STYLE} · seed={SEED}")
    print("=" * 100)
    print(f"Python: {sys.version.split()[0]}   ROOT={ROOT}")
    print("后端：假 TransformerBackend（确定性假数据，不加载 446MB 模型 / 不占显存）")

    section("[1] 段落复用审计（source + transforms + 事件数变化）")
    info = collect()
    plan, gen = info["plan"], info["gen"]
    print(sr.audit(plan, gen._reuse_counts()))
    print()
    for rp in plan.reuse_of:
        sec = plan.sections[rp.section_index]
        print(f"  sec{rp.section_index} {rp.stage:<7} 小节 {sec.bar_start:>2}-{sec.bar_end:<2} "
              f"({rp.bars:>2}b) 素材={rp.material:<5} source={rp.source:<5} "
              f"offset={rp.bar_offset} density×{rp.density_scale:.2f} "
              f"transforms={rp.transforms or ['—']}")

    section("[2] 采样次数证明：generate_full = 4（不是 6）")
    savings = sr.reuse_savings(plan.reuse_of)
    print(f"  假后端收到的 generate_full 调用：{len(CALLS)} 次 → "
          f"{[(c['bars'], c['bpm']) for c in CALLS]}")
    print(f"  gen.full_sample_count={gen.full_sample_count}  段数={len(plan.sections)}  "
          f"唯一素材={savings['unique_materials']}")
    print(f"  采样小节 {savings['sampled_bars']} / 原 {savings['total_bars']}"
          f"（省 {savings['saved_bars']} 小节 = {savings['saved_ratio'] * 100:.1f}%）")
    print(f"  估算生成时间 {savings['baseline_sec']}s → {savings['actual_sec']}s"
          f"（省 {savings['saved_sec']}s，按 1.25s/小节）")
    check("采样次数｜generate_full 调用 == 4", len(CALLS) == 4, f"{len(CALLS)} 次")
    check("采样次数｜full_sample_count == 4", gen.full_sample_count == 4,
          f"{gen.full_sample_count} 次")
    check("采样次数｜少于段数 6（确实复用了）", len(CALLS) < len(plan.sections),
          f"{len(CALLS)} < {len(plan.sections)}")
    check("采样次数｜采样小节数 50 < 72（省 30%）",
          savings["sampled_bars"] == 50 and savings["saved_bars"] == 22,
          f"{savings['sampled_bars']} 小节 / 省 {savings['saved_ratio'] * 100:.1f}%")

    section("[3] 变换有效性（逐个验证，不能是空操作）")
    print("  ---- 3.1 transpose+3")
    verify_transpose(info)
    print("  ---- 3.2 sparsify")
    verify_sparsify(info)
    print("  ---- 3.3 add_ghost_note")
    verify_ghost(info)
    print("  ---- 3.4 change_timbre")
    verify_timbre(info)

    section("[4] 不可听出复读：音高 + 节奏联合指纹相似度")
    build_flat = flat_events(info["events"], 1)      # build（A 素材）
    b2_flat = flat_events(info["events"], 4)         # build2（B 素材变奏）
    peak_flat = flat_events(info["events"], 2)       # peak（B 素材原样）

    # 控制组：同素材「原样 vs 原样」必须是 1.0（证明度量本身没坏）
    ctrl = sr.fingerprint_similarity(peak_flat, peak_flat)
    # 控制组：素材层（还未套变换）A 窗口 vs B 窗口
    rp3, rp4 = plan.reuse_for(3), plan.reuse_for(4)
    raw_a = sorted((e for role in plan.sections[1].active_roles
                    for e in sr.slice_material(gen._material_events[("A", role)],
                                               rp3.bars, rp3.bar_offset)),
                   key=lambda e: (e.beat, e.pitch))
    raw_b = sorted((e for role in plan.sections[2].active_roles
                    for e in sr.slice_material(gen._material_events[("B", role)],
                                               rp4.bars, rp4.bar_offset)),
                   key=lambda e: (e.beat, e.pitch))
    rep_raw = sr.similarity_report(raw_a, raw_b)
    rep_ab = sr.similarity_report(build_flat, b2_flat)
    rep_pb = sr.similarity_report(peak_flat, b2_flat)

    print(f"  {'对比':<34}{'联合':<10}{'纯音高':<10}{'纯节奏':<10}{'事件数'}")
    print(f"  {'peak vs peak（自比控制组）':<30}{ctrl:<10.4f}{'-':<10}{'-':<10}"
          f"{len(peak_flat)}/{len(peak_flat)}")
    print(f"  {'A 窗口 vs B 窗口（素材层）':<30}{rep_raw['joint']:<10.4f}"
          f"{rep_raw['pitch']:<10.4f}{rep_raw['rhythm']:<10.4f}"
          f"{rep_raw['events_a']}/{rep_raw['events_b']}")
    print(f"  {'peak vs build2（源段 vs 变奏）':<30}{rep_pb['joint']:<10.4f}"
          f"{rep_pb['pitch']:<10.4f}{rep_pb['rhythm']:<10.4f}"
          f"{rep_pb['events_a']}/{rep_pb['events_b']}")
    print(f"  {'build vs build2（验收口径）':<30}{rep_ab['joint']:<10.4f}"
          f"{rep_ab['pitch']:<10.4f}{rep_ab['rhythm']:<10.4f}"
          f"{rep_ab['events_a']}/{rep_ab['events_b']}")
    print("  说明：假后端对同一小节号产出同一内容，A / B 素材的差别只来自「采样请求"
          "长度」与「窗口偏移」；再叠加移调 / ghost note / 换音色。")
    low = 0.5
    check("复读｜度量自比 = 1.0（指纹本身有效）", abs(ctrl - 1.0) < 1e-9, f"{ctrl:.4f}")
    check(f"复读｜build vs build2 联合相似度 < {low}", rep_ab["joint"] < low,
          f"{rep_ab['joint']:.4f}")
    check(f"复读｜peak vs build2 联合相似度 < {low}（变奏改写了源段）",
          rep_pb["joint"] < low, f"{rep_pb['joint']:.4f}")

    # 移调是否可听：有音高声部的平均音高整体上移 ≈ +3 半音
    def _pitched_mean(events: Sequence[NoteEvent]) -> float:
        ps = [e.pitch for e in events if e.voice != "drums"]
        return sum(ps) / len(ps) if ps else 0.0

    shift = _pitched_mean(b2_flat) - _pitched_mean(peak_flat)
    print(f"  有音高声部平均音高：peak {_pitched_mean(peak_flat):.2f} → "
          f"build2 {_pitched_mean(b2_flat):.2f}（差 {shift:+.2f} 半音，"
          f"期望 ≈ +{sr.BUILD2_TRANSPOSE}）")
    check("复读｜变奏段整体移调 ≈ +3 半音（听得出换了调）", 2.0 <= shift <= 4.0,
          f"{shift:+.2f} 半音")

    if not args.no_wav:
        section(f"[5] WAV 导出 → {WAV_DIR}")
        export_wavs(info)

    section("验收汇总")
    fails = [n for n, ok, _ in RESULTS if not ok]
    for name, ok, _ in RESULTS:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print("-" * 100)
    print(f"通过项：{len(RESULTS) - len(fails)}/{len(RESULTS)}")
    print("ALL PASS" if not fails else "FAIL：" + "；".join(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
