# -*- coding: utf-8 -*-
"""JazzAmbient v4.1 事件总线 / BPM 斜坡独立验证。

运行：
    python scripts/verify_event_bus.py

覆盖：
1. 同类型 mood_update 每 100ms 连续到达 → 300ms 去抖后只剩 1 个（合并 2 个）；
2. style_change(priority=1) 与 people_increased(priority=5) 的队列顺序；
3. drain_due(bar=1) 只返回 bar<=1，bar=2 才返回剩余事件；
   以及 next_bar_events() 不跨小节边界；
4. BpmRamp 60→140 逐小节 60, 68, 76 ... 140，步长不超过 8，相位累计拍不重置；
5. 汇总 PASS/FAIL，全部通过输出 ALL PASS。
"""
from __future__ import annotations

import os
import sys
import time
from typing import List, Tuple

# Windows 终端默认 GBK 时保证中文验证输出可读
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except AttributeError:
    pass

# 允许从任意工作目录直接运行
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from jazzamb.contracts import ControlEvent
from jazzamb.core.event_bus import EventBus
from jazzamb.core.transition import BpmRamp


_RESULTS: List[Tuple[str, bool, str]] = []


def check(label: str, passed: bool, detail: str = "") -> None:
    status = "PASS" if passed else "FAIL"
    suffix = f"  ({detail})" if detail else ""
    print(f"  [{status}] {label}{suffix}")
    _RESULTS.append((label, bool(passed), detail))


def _event_ids(events: List[ControlEvent]) -> List[str]:
    return [str(event.payload.get("id", event.event_type)) for event in events]


def main() -> int:
    print("=" * 68)
    print("JazzAmbient v4.1 统一事件总线 / BPM 自然切换验证")
    print("=" * 68)

    # ------------------------------------------------------------------
    # 1. 300ms 去抖/合并
    # ------------------------------------------------------------------
    print("\n[1] 同类型事件 300ms 去抖/合并")
    bus1 = EventBus(debounce_ms=300.0)
    started = time.monotonic()
    for i in range(3):
        event = ControlEvent(
            event_type="mood_update",
            source="verify",
            intensity=0.30 + i * 0.20,
            payload={"seq": i, "id": f"mood_{i}"},
        )
        bus1.push(event)
        elapsed_ms = (time.monotonic() - started) * 1000.0
        print(f"  push mood_update #{i}: t={elapsed_ms:.0f}ms, "
              f"intensity={event.intensity:.2f}")
        if i < 2:
            time.sleep(0.10)  # 真实间隔 100ms

    stats1 = bus1.stats()
    pending1 = bus1.pending()
    queued1 = bus1.drain_due(bar=1)
    print(f"  stats: enqueued={stats1['enqueued']}, merged={stats1['merged']}, "
          f"dropped={stats1['dropped']}, pending={pending1}")
    print(f"  去抖后待分发事件数={pending1}, 实际取出={len(queued1)}, "
          f"intensity={queued1[0].intensity if queued1 else 'N/A'}")
    check(
        "连续 3 个 mood_update（间隔 100ms）只保留 1 个",
        stats1["enqueued"] == 3
        and stats1["merged"] == 2
        and stats1["dropped"] == 0
        and pending1 == 1
        and len(queued1) == 1,
        f"enqueued=3, merged={stats1['merged']}, queue=1",
    )

    # ------------------------------------------------------------------
    # 2. priority 队列顺序
    # ------------------------------------------------------------------
    print("\n[2] priority 队列顺序（1 最高）")
    bus2 = EventBus()
    bus2.push(
        ControlEvent(
            event_type="people_increased",
            source="sensor",
            intensity=0.7,
            priority=5,
            payload={"id": "people_increased"},
        ),
        now=0.00,
    )
    bus2.push(
        ControlEvent(
            event_type="style_change",
            source="user",
            intensity=0.9,
            priority=1,
            payload={"id": "style_change", "style": "us_swing"},
        ),
        now=0.01,
    )
    ordered = bus2.drain_due(bar=1)
    print("  drain 顺序: " + " -> ".join(
        f"{event.event_type}(p{event.priority})" for event in ordered
    ))
    check(
        "style_change(priority=1) 排在 people_increased(priority=5) 前",
        [event.event_type for event in ordered] == ["style_change", "people_increased"],
        "priority 1 优先",
    )

    # ------------------------------------------------------------------
    # 3. 小节边界分发
    # ------------------------------------------------------------------
    print("\n[3] 小节边界分发（不跨边界）")
    bus3 = EventBus()
    bus3.push(
        ControlEvent(event_type="trigger_improv", payload={"id": "bar1_improv"}),
        bar=1,
    )
    bus3.push(
        ControlEvent(event_type="rhythm_flourish", payload={"id": "bar2_flourish"}),
        bar=2,
    )
    due1 = bus3.drain_due(bar=1)
    print(f"  drain_due(bar=1): {_event_ids(due1)}")
    due2 = bus3.drain_due(bar=2)
    print(f"  drain_due(bar=2): {_event_ids(due2)}")
    check(
        "drain_due(bar=1) 只返回 bar<=1 的事件",
        _event_ids(due1) == ["bar1_improv"] and len(due1) == 1,
        f"实际 {_event_ids(due1)}",
    )
    check(
        "drain_due(bar=2) 返回 bar=2 的剩余事件",
        _event_ids(due2) == ["bar2_flourish"] and len(due2) == 1,
        f"实际 {_event_ids(due2)}",
    )

    # next_bar_events 必须逐小节推进，不一次跨到 bar=2
    bus4 = EventBus()
    bus4.push(
        ControlEvent(event_type="spotlight", payload={"id": "next_bar1"}),
        bar=1,
    )
    bus4.push(
        ControlEvent(event_type="preset_apply", payload={"id": "next_bar2"}),
        bar=2,
    )
    next1 = bus4.next_bar_events()
    print(f"  next_bar_events() #1: {_event_ids(next1)}, pending={bus4.pending()}")
    next2 = bus4.next_bar_events()
    print(f"  next_bar_events() #2: {_event_ids(next2)}, pending={bus4.pending()}")
    check(
        "next_bar_events() 不跨边界（先 bar1，后 bar2）",
        _event_ids(next1) == ["next_bar1"]
        and _event_ids(next2) == ["next_bar2"]
        and bus4.pending() == 0,
        "逐小节释放",
    )

    # ------------------------------------------------------------------
    # 4. BpmRamp 60 -> 140
    # ------------------------------------------------------------------
    print("\n[4] BpmRamp 60→140（max_step=8.0, bars=2）")
    ramp = BpmRamp(current=60, target=140, max_step=8.0, bars=2)
    print(f"  计算斜坡时长: duration_bars={ramp.duration_bars}, "
          f"step_size={ramp.step_size:.2f} BPM/bar")
    bpm_values: List[float] = []
    beat_counts: List[float] = []
    phases: List[float] = []
    for bar in range(0, ramp.duration_bars + 1):
        bpm = ramp.step(bar)
        snap = ramp.phase_continuous()
        bpm_values.append(bpm)
        beat_counts.append(snap.beat_count)
        phases.append(snap.bar_phase)
        print(f"  bar {bar:02d}: bpm={bpm:6.1f}  "
              f"累计拍={snap.beat_count:5.1f}  小节相位={snap.bar_phase:.2f}")

    deltas = [bpm_values[i + 1] - bpm_values[i] for i in range(len(bpm_values) - 1)]
    expected = [60.0, 68.0, 76.0, 84.0, 92.0, 100.0, 108.0, 116.0, 124.0, 132.0, 140.0]
    print("  BPM 序列: " + ", ".join(f"{value:g}" for value in bpm_values))
    print("  每小节步进: " + ", ".join(f"{delta:g}" for delta in deltas))
    print("  累计拍序列: " + ", ".join(f"{beat:g}" for beat in beat_counts))

    mid = ramp.phase_continuous(bar_index=4, beat_in_bar=2.0)
    print(f"  小节中途快照 bar=4, beat_in_bar=2: beat_count={mid.beat_count:g}, "
          f"bar_phase={mid.bar_phase:.2f}, beat_phase={mid.beat_phase:.2f}")

    check(
        "60→140 不是一步跳，首值 60、末值 140",
        abs(bpm_values[0] - 60.0) < 1e-9 and abs(bpm_values[-1] - 140.0) < 1e-9,
        f"{bpm_values[0]:g} -> {bpm_values[-1]:g}",
    )
    check(
        "每个小节步进均不超过 max_step=8",
        all(0.0 < delta <= 8.0 + 1e-9 for delta in deltas),
        f"最大步进={max(deltas):g}",
    )
    check(
        "逐小节线性逼近（60, 68, 76 ... 140）",
        all(abs(actual - want) < 1e-9 for actual, want in zip(bpm_values, expected)),
        "序列完全匹配",
    )
    check(
        "相位连续：累计拍 0→4→...→40，无归零",
        all(abs(actual - want) < 1e-9 for actual, want in zip(
            beat_counts, [float(bar * 4) for bar in range(len(beat_counts))]
        )) and all(abs(phase) < 1e-9 for phase in phases),
        "beat_count 单调累计",
    )
    check(
        "小节中途相位保持（bar=4 + 2 拍 → beat_count=18, bar_phase=0.50）",
        abs(mid.beat_count - 18.0) < 1e-9 and abs(mid.bar_phase - 0.5) < 1e-9,
        "transport 不重置",
    )

    # ------------------------------------------------------------------
    # 5. 汇总
    # ------------------------------------------------------------------
    total = len(_RESULTS)
    passed = sum(1 for _, ok, _ in _RESULTS if ok)
    print("\n" + "=" * 68)
    print(f"验证汇总: {passed}/{total} PASS")
    for label, ok, _ in _RESULTS:
        print(f"  {'PASS' if ok else 'FAIL'} - {label}")
    if passed == total:
        print("\nALL PASS")
        return 0
    print(f"\nFAIL: {total - passed} 项未通过")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
