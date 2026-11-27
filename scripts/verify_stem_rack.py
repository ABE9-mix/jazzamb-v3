# -*- coding: utf-8 -*-
"""v5.0 验收：多通道机架 + 整曲结构批量生成 + 指挥调度 + 尾音稳定性。"""
import sys

sys.path.insert(0, r"F:\Audio\jazzamb-v3")

import numpy as np

from jazzamb.mood.scenarios import scenario_to_params
from jazzamb.engine.arrangement import build_arrangement, ArrangementGenerator
from jazzamb.core.stem_rack import StemRack, ROLES, read_wav
from jazzamb.core.conductor import Conductor

TOTAL_BARS = 72
SEED = 2026
FAILS = []


def check(name, ok, detail=""):
    print(f"    [{'PASS' if ok else 'FAIL'}] {name}  {detail}")
    if not ok:
        FAILS.append(name)


def main():
    params = scenario_to_params("evening_dining", style="jp_club_jazz")
    print("=" * 88)
    print(f"JazzAmbient v5.0 多通道机架验收：{TOTAL_BARS} 小节 / seed={SEED}")
    print("=" * 88)

    # ---------- 1) 整曲演奏结构 ----------
    print("\n[1] 整曲演奏结构（Arrangement Plan）")
    plan = build_arrangement("jp_club_jazz", params, TOTAL_BARS)
    for s in plan.sections:
        print(f"  sec{s.index} {s.stage:<8} 小节 {s.bar_start:>2}-{s.bar_end:<2} ({s.bars}b) "
              f"roles={','.join(s.active_roles):<32} spotlight={s.spotlight_role or '-':<5} "
              f"density={s.density:.2f} lead_in={s.lead_intro_bars}")
    print(f"  所需片段清单: {len(plan.stems_needed)} 个 stem")
    check("6 阶段全覆盖", len({s.stage for s in plan.sections}) >= 6)
    check("intro 不含 lead（句法引入）", "lead" not in plan.sections[0].active_roles)
    check("peak 有 spotlight (lead)", plan.sections[2].spotlight_role == "lead")
    check("breath 只有 pad/comp（做减法）", set(plan.sections[3].active_roles) <= {"pad", "comp"})

    # ---------- 2) 批量生成 ----------
    print("\n[2] 批量生成 stems（先结构、后生成）")
    gen = ArrangementGenerator(plan, seed=SEED, backend="rag")
    stems = gen.batch_generate()
    print(f"  合计 {len(stems)} 个 stem，全部渲染完成")
    tails = []
    for s in stems:
        if s["path"]:
            audio, sr = read_wav(s["path"])
            nominal = s.get("nominal", 0)
            tail = len(audio) / sr - nominal
            tails.append(tail)
    print(f"  stem 尾音: min={min(tails):.2f}s max={max(tails):.2f}s")
    check("所有 stem 带 1.8s 尾音", all(abs(t - 1.8) <= 0.05 for t in tails), f"n={len(tails)}")
    check("stem 数量与清单一致", len(stems) == len(plan.stems_needed))

    # ---------- 3) 指挥调度（多通道启停/高光） ----------
    print("\n[3] 指挥调度（Conductor 逐小节）")
    rack = StemRack()
    cond = Conductor(plan, rack, params.bpm)
    by_sec = {}
    for s in stems:
        by_sec.setdefault(s["section"], {})[s["role"]] = s

    blocks = []
    spb = 60.0 / params.bpm
    for sec in plan.sections:
        rack.reset()
        for role, s in by_sec.get(sec.index, {}).items():
            audio, sr = read_wav(s["path"])
            rack.load(role, audio, gain=1.0)
        for bar in range(sec.bar_start, sec.bar_end + 1):
            cond.on_bar(bar)
            blocks.append(rack.render(4.0 * spb))
    mix = np.concatenate(blocks, axis=0)
    peak = float(np.max(np.abs(mix)))
    print(f"  混音总长={len(mix)/44100:.1f}s 峰值={peak:.3f}")
    check("混音无削波（峰值 <= 0.99）", peak <= 0.99, f"peak={peak:.3f}")

    # 打印调度摘要
    summary = cond.summary()
    print("  调度摘要（压缩连续段）：")
    for row in summary["schedule"]:
        print(f"    小节 {row['bar_start']:>2}-{row['bar_end']:<2} {row['stage']:<8} "
              f"active={','.join(row['active']):<34} spotlight={row['spotlight'] or '-':<5} "
              f"density={row['density']:.2f}")
    check("lead 在 intro 段被延迟引入", all("lead" not in r["active"]
          for r in summary["schedule"] if r["stage"] == "intro"))
    check("peak 段存在 spotlight", any(r["spotlight"] for r in summary["schedule"]))
    check("breath 段通道数量减少", any(len(r["active"]) <= 2 for r in summary["schedule"]))

    # ---------- 4) 事件接管 ----------
    print("\n[4] 指挥事件（spotlight 覆盖）")
    cond2 = Conductor(plan, StemRack(), params.bpm)
    cond2.push_event("spotlight", {"role": "lead"})
    e = cond2.on_bar(plan.sections[4].bar_start)   # build2 段（有 lead），事件强制接管
    print(f"  build 段事件 spotlight -> active={e['active']} spotlight={e['spotlight']}")
    check("外部 spotlight 事件可在非高光段接管", e["spotlight"] == "lead")

    print("\n" + "=" * 88)
    print(f"RESULT: {'ALL PASS' if not FAILS else 'FAIL -> ' + ', '.join(FAILS)}")
    print("=" * 88)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
