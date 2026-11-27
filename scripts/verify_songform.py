# -*- coding: utf-8 -*-
"""JazzAmbient v4.1 · 曲式状态机 + 多角色缓存池验证脚本。

验收项（对应规范 2.2 与任务书）：
  1. 连续编排 32 小节，逐段打印 state / role / bars / bar_start-bar_end，
     必须出现 INTRO → GROOVE_LOOP → VARIATION_IMPROV → GROOVE_LOOP，总长度 >= 24 小节；
  2. 打印 RoleCache 各 (style, role, mood_bucket) 的变体数，每个角色每桶 >= 2；
  3. 模拟 trigger_improv / spotlight 事件 → 下一段进入 VARIATION_IMPROV；
     模拟 style_change 事件 → 下一段进入 TRANSITION 并切换风格；
  4. 全部通过打印 ALL PASS，否则打印 FAIL 并以非零码退出。

用法：
    python scripts/verify_songform.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:  # Windows 控制台统一 UTF-8，避免中文输出乱码
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from jazzamb.contracts import MusicalParams, Role, SongformState  # noqa: E402
from jazzamb.engine.role_cache import RoleCache  # noqa: E402
from jazzamb.engine.songform import SongformFSM  # noqa: E402

CHECKS: List[Dict[str, Any]] = []


def say(text: str = "") -> None:
    print(text, flush=True)


def check(name: str, ok: bool, detail: str = "") -> bool:
    CHECKS.append({"name": name, "ok": bool(ok), "detail": detail})
    mark = "PASS" if ok else "FAIL"
    say(f"  [{mark}] {name}" + (f"  ·  {detail}" if detail else ""))
    return bool(ok)


def section(title: str) -> None:
    say("")
    say("=" * 96)
    say(title)
    say("=" * 96)


def contains_subsequence(sequence: Sequence[Any], target: Sequence[Any]) -> bool:
    """判断 target 是否为 sequence 的子序列（保持顺序，不要求连续）。"""
    iterator = iter(sequence)
    return all(any(item == wanted for item in iterator) for wanted in target)


def make_params(style: str = "jp_club_jazz") -> MusicalParams:
    return MusicalParams(
        style=style,
        bpm=112 if style == "jp_club_jazz" else 126,
        swing=0.0 if style == "jp_club_jazz" else 0.66,
        density=0.50,
        airiness=0.55,
        warmth=0.62,
        tension=0.32,
    )


def fmt_bar_range(plan) -> str:
    return f"{plan.bar_start}-{plan.bar_end}"


# --------------------------------------------------------------------------- #
# 1. 连续 32 小节曲式流转
# --------------------------------------------------------------------------- #
def verify_songform_run() -> None:
    section("[1] 连续 32 小节曲式流转（4/4 拍，每小节 4 拍）")
    fsm = SongformFSM(make_params("jp_club_jazz"), seed=42)
    plans = []
    while fsm.bar_cursor < 32 and len(plans) < 40:
        plans.append(fsm.next_plan())

    say(f"  {'#':<3}{'小节范围':<12}{'bars':<6}{'state':<22}{'role':<16}reason")
    say("  " + "-" * 88)
    for i, plan in enumerate(plans, 1):
        say(
            f"  {i:<3}{fmt_bar_range(plan):<12}{plan.bars:<6}"
            f"{plan.state.value:<22}{plan.role.value:<16}{plan.meta.get('reason', '')}"
        )

    states = [plan.state for plan in plans]
    chain = " → ".join(state.value for state in states)
    say("")
    say(f"  流转序列: {chain}")
    say(f"  总编排长度: {fsm.bar_cursor} 小节（最后一段 {plans[-1].bar_start}-{plans[-1].bar_end}）")

    check("首段为 INTRO", plans[0].state == SongformState.INTRO, plans[0].state.value)
    check(
        "出现 INTRO → GROOVE_LOOP → VARIATION_IMPROV → GROOVE_LOOP 完整链路",
        contains_subsequence(
            states,
            [
                SongformState.INTRO,
                SongformState.GROOVE_LOOP,
                SongformState.VARIATION_IMPROV,
                SongformState.GROOVE_LOOP,
            ],
        ),
        "子序列匹配",
    )
    check("总长度 >= 24 小节", fsm.bar_cursor >= 24, f"{fsm.bar_cursor} 小节")

    contiguous = all(
        plans[i].bar_start == plans[i - 1].bar_end + 1 for i in range(1, len(plans))
    )
    check("小节计数连续无空洞", contiguous, "bar_start = 上一段 bar_end + 1")
    check(
        "各段 bars 与 bar_start/bar_end 自洽",
        all(plan.bars == plan.bar_end - plan.bar_start + 1 for plan in plans),
        "bars = bar_end - bar_start + 1",
    )
    check(
        "每段 state 与 role 匹配",
        all(
            {
                SongformState.INTRO: Role.INTRO,
                SongformState.GROOVE_LOOP: Role.GROOVE_BASE,
                SongformState.VARIATION_IMPROV: Role.IMPROV_FILL,
                SongformState.TRANSITION: Role.TRANSITION,
                SongformState.OUTRO: Role.OUTRO,
            }[plan.state]
            == plan.role
            for plan in plans
        ),
        "INTRO/GROOVE_LOOP/VARIATION_IMPROV/TRANSITION/OUTRO 映射",
    )


# --------------------------------------------------------------------------- #
# 2. RoleCache 全部桶的变体数
# --------------------------------------------------------------------------- #
def verify_role_cache() -> None:
    section("[2] 多角色缓存池 RoleCache：各 (style, role, mood_bucket) 变体数")
    cache = RoleCache()
    stats = cache.stats()

    header = f"  {'style':<16}{'role':<18}" + "".join(f"{b:<8}" for b in ("low", "mid", "high"))
    say(header)
    say("  " + "-" * 72)
    all_counts: List[int] = []
    for style in cache.styles:
        for role in cache.roles:
            counts = [stats[(style, role, bucket)] for bucket in ("low", "mid", "high")]
            all_counts.extend(counts)
            say(f"  {style:<16}{role:<18}" + "".join(f"{count:<8}" for count in counts))

    total_buckets = len(all_counts)
    total_variants = sum(all_counts)
    say("")
    say(f"  桶数量: {total_buckets}  总变体数: {total_variants}")
    check("每个桶变体数 >= 2", min(all_counts) >= 2, f"最小值 {min(all_counts)}")
    check(
        "6 个角色全部覆盖",
        set(cache.roles) == {role.value for role in Role},
        "、".join(cache.roles),
    )
    problems = cache.validate()
    check("变体结构自检（非空事件流 / 结构指纹唯一 / 多声部）", not problems, "; ".join(problems) or "无问题")

    # 结构示例：证明变体不是空壳
    say("")
    say("  结构示例（jp_club_jazz / mid）：")
    for role in cache.roles:
        samples = cache.get("jp_club_jazz", role, "mid")
        desc = ", ".join(f"#{v.index}[{v.signature} | {v.note_count}音符/{v.bars}小节]" for v in samples)
        say(f"    {role:<16}{desc}")

    rotation_ids = [cache.get_variant("jp_club_jazz", Role.GROOVE_BASE, "mid").variant_id for _ in range(3)]
    check("get_variant 自动轮换（3 次取到不同变体）", len(set(rotation_ids)) == 3, " → ".join(rotation_ids))


# --------------------------------------------------------------------------- #
# 3. 事件驱动
# --------------------------------------------------------------------------- #
def _drive_to_groove(seed: int = 7) -> SongformFSM:
    """新 FSM 连跑两段：INTRO → GROOVE_LOOP，返回停在 GROOVE_LOOP 的状态机。"""
    fsm = SongformFSM(
        make_params("jp_club_jazz"),
        seed=seed,
        improv_probability=0.0,
        transition_probability=0.0,
        max_groove_loops_before_improv=99,
    )
    first = fsm.next_plan()
    second = fsm.next_plan()
    assert first.state == SongformState.INTRO
    assert second.state == SongformState.GROOVE_LOOP
    return fsm


def verify_events() -> None:
    section("[3] 事件驱动：trigger_improv / spotlight / style_change")

    # --- 3.1 trigger_improv ---
    fsm = _drive_to_groove()
    before = fsm.state.value
    fsm.push_event("trigger_improv", intensity=0.9, ttl_bars=3)
    plan = fsm.next_plan()
    say(
        f"  trigger_improv: 触发前 state={before} → 下一段 state={plan.state.value} "
        f"role={plan.role.value} bars={plan.bars} 小节={fmt_bar_range(plan)}"
    )
    check(
        "trigger_improv 后下一段进入 VARIATION_IMPROV",
        plan.state == SongformState.VARIATION_IMPROV,
        plan.state.value,
    )
    check("VARIATION_IMPROV 段角色为 improv_fill", plan.role == Role.IMPROV_FILL, plan.role.value)
    check("事件 ttl_bars=3 被采用（2~4 区间内）", plan.bars == 3, f"bars={plan.bars}")
    check("即兴段标记节奏发挥", bool(plan.meta.get("rhythm_flourish")), str(plan.meta.get("rhythm_flourish")))

    # --- 3.2 spotlight ---
    fsm = _drive_to_groove(seed=11)
    fsm.push_event("spotlight", intensity=0.95, ttl_bars=2, role="improv_fill")
    plan = fsm.next_plan()
    say(f"  spotlight:       下一段 state={plan.state.value} role={plan.role.value} bars={plan.bars}")
    check(
        "spotlight 后下一段进入 VARIATION_IMPROV",
        plan.state == SongformState.VARIATION_IMPROV,
        plan.state.value,
    )
    check("spotlight 段记录聚光灯标记", bool(plan.meta.get("spotlight")), "meta['spotlight']=True")

    # --- 3.3 style_change ---
    fsm = _drive_to_groove(seed=13)
    fsm.style_change("us_swing")
    transition = fsm.next_plan()
    groove = fsm.next_plan()
    say(
        f"  style_change:    下一段 state={transition.state.value} style={transition.style} "
        f"({transition.meta.get('from_style')} → {transition.meta.get('to_style')})，"
        f"再下一段 state={groove.state.value} style={groove.style}"
    )
    check(
        "style_change 后下一段进入 TRANSITION",
        transition.state == SongformState.TRANSITION,
        transition.state.value,
    )
    check("TRANSITION 段切换为新风格 us_swing", transition.style == "us_swing", transition.style)
    check(
        "TRANSITION 完成后进入新风格 GROOVE_LOOP",
        groove.state == SongformState.GROOVE_LOOP and groove.style == "us_swing",
        f"{groove.state.value}/{groove.style}",
    )


# --------------------------------------------------------------------------- #
# 4. 汇总
# --------------------------------------------------------------------------- #
def main() -> int:
    say("=" * 96)
    say("JazzAmbient v4.1 · 曲式状态机（Songform FSM）+ 多角色缓存池（Role Cache）验证")
    say("=" * 96)
    verify_songform_run()
    verify_role_cache()
    verify_events()

    section("[4] 汇总")
    failed = [item for item in CHECKS if not item["ok"]]
    say(f"  检查项: {len(CHECKS)}  通过: {len(CHECKS) - len(failed)}  失败: {len(failed)}")
    for item in failed:
        say(f"    [FAIL] {item['name']}  ·  {item['detail']}")
    if failed:
        say("")
        say("FAIL")
        return 1
    say("")
    say("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
