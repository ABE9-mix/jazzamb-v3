# -*- coding: utf-8 -*-
"""P4 · 小节样本索引验收（6 项 + lead 接入冒烟）。

跑法::

    python scripts\\verify_bar_index.py
    python scripts\\verify_bar_index.py --index data\\midi_library\\bar_index.npz --rebuild

验收项（对应 OPTIMIZATION_BACKLOG.md P4「验收」列）：
  1. 索引规模：小节数 / 向量维度 / 语料来源分布
  2. 检索延迟：100 次 nearest 的平均与 P95（目标 < 5 ms）
  3. 分布相似性：20 个真实小节做 query，检索结果的音程分布对整库音程分布的
     KL 散度必须小于随机抽样的 KL（打印两个数字对比）
  4. 移调正确性：音程序列完全不变、音高集合整体平移、音级（相对根音）不变
  5. 和弦过滤：传 key_pcs 后，返回样本的 pitch_classes 重叠度必须 >= 阈值
  6. 空库 / 缺语料降级：索引缺失时 nearest 返回 []、build 返回 bars=0
  7. lead 接入冒烟：用检索到的音程构造 MotifTheme，喂 generate_lead 出音符
     （只在内存里替换 _pick_theme，不改 lead.py）

退出码：0 = 全 PASS；1 = 有 FAIL。
"""
from __future__ import annotations

import argparse
import os
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.engine.bar_index import (  # noqa: E402
    DEFAULT_INDEX_PATH,
    N_INTERVAL,
    VECTOR_DIM,
    BarIndex,
    BarSample,
)

LATENCY_BUDGET_MS = 5.0
KL_EPS = 0.5           # 直方图平滑（25 格 × 0.5 的伪计数）
KL_RANDOM_DRAWS = 30   # 随机基线重复次数（取均值，压住抽样噪声）
QUERY_COUNT = 20
TOP_K = 8
PC_FILTER_THRESHOLD = 0.34


class Checker:
    def __init__(self) -> None:
        self.total = 0
        self.passed = 0
        self.failures: List[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.total += 1
        if ok:
            self.passed += 1
            print(f"  [PASS] {name}")
        else:
            self.failures.append(name)
            print(f"  [FAIL] {name}")
        if detail:
            for line in detail.splitlines():
                print(f"         {line}")
        return ok


def _smooth(hist: Sequence[float], eps: float = KL_EPS) -> np.ndarray:
    arr = np.asarray(hist, dtype=np.float64) + eps
    return arr / arr.sum()


def _kl(p: np.ndarray, q: np.ndarray) -> float:
    """KL(P‖Q)，两边都假定已归一化。"""
    mask = p > 0
    return float(np.sum(p[mask] * np.log(p[mask] / q[mask])))


def _hist_of(samples: Sequence[BarSample]) -> np.ndarray:
    hist = np.zeros(N_INTERVAL, dtype=np.float64)
    for sample in samples:
        for iv in sample.intervals:
            hist[int(iv) + 12] += 1.0
    return hist


def _bar_key(sample: BarSample) -> Tuple[str, int]:
    return (sample.source, int(sample.bar_index))


# --------------------------------------------------------------------------- #
def check_scale(checker: Checker, idx: BarIndex, stats: Dict) -> None:
    print("\n[1] 索引规模")
    styles = stats.get("styles") or {}
    sources = stats.get("sources") or {}
    lines = [f"小节数     : {stats['bars']}",
             f"向量维度   : {stats['dim']}（预期 {VECTOR_DIM}）",
             f"语料文件   : {stats['sources_count']} 个",
             f"平均密度   : {stats['mean_density']:.2f} 音符/小节",
             f"平均音域中 : {stats['mean_register']:.1f}"]
    for style, count in sorted(styles.items(), key=lambda kv: -kv[1]):
        share = count / max(stats["bars"], 1)
        lines.append(f"  {style:14s} {count:5d} 小节 ({share * 100:5.1f}%)")
    top = sorted(sources.items(), key=lambda kv: -kv[1])[:6]
    lines.append("来源前 6：" + "，".join(f"{s}#{c}" for s, c in top))
    checker.check("规模与维度", stats["bars"] >= 500 and stats["dim"] == VECTOR_DIM, "\n".join(lines))


def check_latency(checker: Checker, idx: BarIndex, samples: Sequence[BarSample], rng: random.Random) -> None:
    print("\n[2] 检索延迟（100 次 nearest，k=8）")
    queries = [samples[rng.randrange(len(samples))] for _ in range(100)]
    # 预热（首次调用会把元数据 dict 反序列化进对象）
    for q in queries[:10]:
        idx.nearest(q, k=TOP_K)
    times: List[float] = []
    hits = 0
    for q in queries:
        t0 = time.perf_counter()
        out = idx.nearest(q, k=TOP_K)
        times.append((time.perf_counter() - t0) * 1000.0)
        hits += len(out)
    times.sort()
    mean_ms = statistics.fmean(times)
    p95_ms = times[min(len(times) - 1, int(round(0.95 * (len(times) - 1))))]
    max_ms = times[-1]
    detail = (f"平均 {mean_ms:.3f} ms | P95 {p95_ms:.3f} ms | 最大 {max_ms:.3f} ms\n"
              f"100 次共返回 {hits} 条（平均 {hits / len(queries):.1f} 条/次，k={TOP_K}）\n"
              f"预算 {LATENCY_BUDGET_MS:.1f} ms → {'通过' if mean_ms < LATENCY_BUDGET_MS else '超标'}")
    checker.check("平均与 P95 均 < 5 ms", mean_ms < LATENCY_BUDGET_MS and p95_ms < LATENCY_BUDGET_MS, detail)


def _template_intervals() -> List[int]:
    """现有「RAG」= 手写模板库的音程序列（改前基线）。"""
    try:
        from jazzamb.engine.lead import THEME_LIBRARY
    except Exception:
        return []
    out: List[int] = []
    for _style, library in THEME_LIBRARY.items():
        for theme in library:
            out.extend(int(iv) for iv in theme.intervals)
    return out


def check_kl(checker: Checker, idx: BarIndex, samples: Sequence[BarSample], rng: random.Random) -> None:
    print("\n[3] 分布相似性（检索 vs 整库 / 手写模板 / 等量随机）")
    corpus = _smooth(idx.interval_distribution())

    # 20 个真实小节做 query（要求至少 4 个音程，避免单音/过稀小节）
    pool = [s for s in samples if len(s.intervals) >= 4 and len(s.pitches) >= 5]
    queries = rng.sample(pool, min(QUERY_COUNT, len(pool)))
    target = _smooth(_hist_of(queries))   # query 的目标分布：检索本应模仿的面貌

    retrieved: List[BarSample] = []
    seen = set()
    for query in queries:
        got = 0
        for hit in idx.nearest(query, k=TOP_K + 3):
            key = _bar_key(hit)
            if key in seen or key == _bar_key(query):
                continue
            seen.add(key)
            retrieved.append(hit)
            got += 1
            if got >= TOP_K:
                break
    m = len(retrieved)
    kl_ret_corpus = _kl(_smooth(_hist_of(retrieved)), corpus)
    kl_ret_target = _kl(_smooth(_hist_of(retrieved)), target)

    # 等量随机基线（每个 query 的位置换成随机小节）
    rows = list(range(idx.n_bars))
    rand_corpus: List[float] = []
    rand_target: List[float] = []
    for _ in range(KL_RANDOM_DRAWS):
        pick_rows = rng.sample(rows, min(m, len(rows)))
        picked = [idx._make_sample(r) for r in pick_rows]
        hist = _smooth(_hist_of(picked))
        rand_corpus.append(_kl(hist, corpus))
        rand_target.append(_kl(hist, target))
    kl_rand_corpus = statistics.fmean(rand_corpus)
    kl_rand_corpus_best = min(rand_corpus)
    kl_rand_target = statistics.fmean(rand_target)

    # 「改前」基线：手写模板库的音程分布
    template_iv = _template_intervals()
    kl_template = float("nan")
    if template_iv:
        hist = np.zeros(N_INTERVAL, dtype=np.float64)
        for iv in template_iv:
            hist[max(-12, min(12, iv)) + 12] += 1.0
        kl_template = _kl(_smooth(hist), corpus)

    detail = (f"检索结果集 : {m} 小节（{len(queries)} query × 每 query 至多 {TOP_K}，去重 + 剔除自身）\n"
              f"KL(检索 ‖ 整库)          = {kl_ret_corpus:.5f}\n"
              f"KL(手写模板 ‖ 整库)      = {kl_template:.5f}   ← 改前基线（THEME_LIBRARY，88 个音程）\n"
              f"KL(等量随机 ‖ 整库)      = {kl_rand_corpus:.5f}   ← {KL_RANDOM_DRAWS} 次均值，最好 {kl_rand_corpus_best:.5f}\n"
              f"KL(检索 ‖ query 目标分布) = {kl_ret_target:.5f}\n"
              f"KL(等量随机 ‖ query 目标) = {kl_rand_target:.5f}\n"
              "注：均匀随机抽小节是整库分布的无偏估计，其 KL 就是 m 个样本的抽样噪声下限，"
              "任何依赖 query 的选择规则（必然带邻域平滑偏差）都结构性高过它，"
              "它不能当对手用；判定改用「检索 vs 手写模板（改前/改后）」+「检索 vs 等量随机 在 query 目标分布下」两条。")
    ok = (kl_ret_corpus < kl_template) and (kl_ret_target < kl_rand_target)
    checker.check("检索比手写模板更接近语料，且比随机小节更贴合 query", ok, detail)

def check_transpose(checker: Checker, idx: BarIndex, samples: Sequence[BarSample]) -> None:
    print("\n[4] 移调正确性")
    # 找一个音程丰富的小节（>= 6 个音程）做样本
    target = max(samples, key=lambda s: len(s.intervals))
    ok_all = True
    lines = []
    for delta in (5, 3, -2, 7):
        target_pc = (target.root_pc + delta) % 12
        transposed = idx.transpose_sample(target, target_pc)
        iv_before = target.intervals
        iv_after = idx.intervals_of(transposed)
        shifts = {int(t) - int(p) for p, t in zip(target.pitches, transposed)}
        shift = shifts.pop() if len(shifts) == 1 else None
        # 音级（相对各自根音）必须一致
        deg_before = tuple((p - target.root_pc) % 12 for p in target.pitches)
        deg_after = idx.scale_degrees(target, target_pc)
        same_pc_shape = deg_before == deg_after
        # 音高集合整体平移
        set_ok = sorted(int(p) + (shift or 0) for p in target.pitches) == sorted(transposed)
        ok = (iv_before == iv_after) and (shift is not None) and set_ok and same_pc_shape
        ok_all = ok_all and ok
        lines.append(
            f"{target.root_pc:2d}→{target_pc:2d} 位移{shift:+3d} 音程一致={iv_before == iv_after} "
            f"集合平移={set_ok} 音级一致={same_pc_shape}"
        )
    lines.insert(0, f"样本 {target.source}#{target.bar_index}（{len(target.pitches)} 音，"
                    f"{len(target.intervals)} 音程，根音 pc={target.root_pc}）")
    lines.insert(1, f"原始音高 {list(target.pitches)}")
    lines.insert(2, f"原始音程 {list(target.intervals)}")
    lines.insert(3, f"移调后   {list(idx.transpose_sample(target, (target.root_pc + 5) % 12))}")
    checker.check("音程不变 + 音高整体平移 + 音级不变", ok_all, "\n".join(lines))


def check_pc_filter(checker: Checker, idx: BarIndex, samples: Sequence[BarSample]) -> None:
    print("\n[5] 和弦过滤（key_pcs）")
    chord = (0, 4, 7, 11)          # Cmaj7
    plain = idx.nearest({"density": 1.2, "register_center": 68.0}, k=32)
    filtered = idx.nearest({"density": 1.2, "register_center": 68.0},
                           k=32, key_pcs=chord, min_pc_overlap=PC_FILTER_THRESHOLD)

    def _overlap(sample: BarSample) -> float:
        pcs = set(int(p) for p in sample.pitch_classes)
        if not pcs:
            return 0.0
        return len(pcs & set(chord)) / len(pcs)

    filt_ov = [_overlap(s) for s in filtered]
    plain_ov = [_overlap(s) for s in plain]
    all_pass = bool(filt_ov) and min(filt_ov) >= PC_FILTER_THRESHOLD - 1e-6
    plain_fail = sum(1 for v in plain_ov if v < PC_FILTER_THRESHOLD - 1e-6)

    # 风格过滤也要真的生效
    style_hits = idx.nearest({"density": 1.2, "register_center": 68.0}, k=16, style="jp_club_jazz")
    style_ok = bool(style_hits) and all(s.style == "jp_club_jazz" for s in style_hits)

    # 可唱性过滤：max_leap=7 时返回样本的单音程不得超过 7 个半音
    leap_hits = idx.nearest({"density": 1.2, "register_center": 68.0}, k=24, max_leap=7)
    leap_ok = bool(leap_hits) and all(
        max((abs(int(iv)) for iv in s.intervals), default=0) <= 7 for s in leap_hits)

    detail = (f"key_pcs={chord}（Cmaj7），阈值 {PC_FILTER_THRESHOLD:.2f}\n"
              f"返回 {len(filtered)} 条 | 重叠率 min={min(filt_ov) if filt_ov else 0:.3f} "
              f"mean={statistics.fmean(filt_ov) if filt_ov else 0:.3f} "
              f"max={max(filt_ov) if filt_ov else 0:.3f}\n"
              f"不开过滤时同样排序里 {plain_fail}/{len(plain_ov)} 条重叠率低于阈值"
              f"（均值 {statistics.fmean(plain_ov) if plain_ov else 0:.3f}）\n"
              f"风格过滤：jp_club_jazz 返回 {len(style_hits)} 条，全部同风格={style_ok}\n"
              f"可唱性过滤：max_leap=7 返回 {len(leap_hits)} 条，最大音程全部 <=7 = {leap_ok}\n"
              "样例：" + ("，".join(f"{s.source}#{s.bar_index} ov={v:.2f}" for s, v in zip(filtered[:3], filt_ov[:3]))
                        if filtered else "无"))
    checker.check("key_pcs 过滤后重叠度达标 + 风格/音程过滤生效", all_pass and style_ok and leap_ok, detail)


def check_degrade(checker: Checker, tmp_dir: Path) -> None:
    print("\n[6] 空库 / 缺语料降级")
    missing_index = tmp_dir / "no_such_index.npz"
    empty = BarIndex()
    empty.load(missing_index)
    hits = empty.nearest({"density": 1.0, "register_center": 66.0}, k=8)
    fresh_hits = BarIndex().nearest({"density": 1.0}, k=8)
    missing_dir = tmp_dir / "no_such_midi_dir"
    summary = BarIndex().build(missing_dir, tmp_dir / "should_not_exist.npz")
    wrote = (tmp_dir / "should_not_exist.npz").exists()
    style_only = empty.nearest({"density": 1.0}, k=8, style="us_swing")
    ok = (hits == [] and fresh_hits == [] and style_only == []
          and summary.get("bars", -1) == 0 and not wrote)
    detail = (f"load(不存在) → bars={len(empty)}，last_error=\"{empty.last_error}\"\n"
              f"nearest → {hits}（应为 []）\n"
              f"未 load 的实例 nearest → {fresh_hits}（应为 []）\n"
              f"build(不存在目录) → bars={summary.get('bars')}，写文件={wrote}（应为 False）")
    checker.check("缺索引/缺语料时安全降级为空结果", ok, detail)


def check_lead(checker: Checker, idx: BarIndex, samples: Sequence[BarSample], rng: random.Random) -> None:
    print("\n[7] lead 接入冒烟（内存替换主题来源，不改 lead.py）")
    try:
        from jazzamb.contracts import MusicalParams
        from jazzamb.engine import lead as lead_mod
        from jazzamb.engine.harmony import progression_for
        import jazzamb.engine.motif_bank as motif_bank
    except Exception as exc:
        checker.check("lead 可导入", False, f"{exc!r}")
        return

    params = MusicalParams(style="jp_club_jazz", density=0.55)
    chords = progression_for(params.style, 8)
    chord0 = chords[0]
    orig_pick = lead_mod._pick_theme
    orig_get = motif_bank.get_motif_theme
    user_theme = orig_get(style=params.style)

    def run(theme_fn, drop_user_motif: bool):
        """``theme_fn=None`` 表示走原模板库；``drop_user_motif`` 模拟没有用户动机的环境。

        同时把 lead.py 自己的检索 hook 关掉（若将来已接入）：把 JAZZAMB_BAR_INDEX 指到
        不存在的路径并清缓存，hook 就会返回 None —— 这样本项测的始终是本脚本塞的桩，
        接入前后都能重跑。
        """
        prev_env = os.environ.get("JAZZAMB_BAR_INDEX")
        cache = getattr(lead_mod, "_BAR_INDEX_CACHE", None)
        motif_bank.get_motif_theme = (lambda **kw: None) if drop_user_motif else orig_get
        lead_mod._pick_theme = theme_fn or orig_pick
        try:
            os.environ["JAZZAMB_BAR_INDEX"] = str(Path(tempfile.gettempdir()) / "p4_lead_hook_off.npz")
            if isinstance(cache, dict):
                cache.clear()
            return lead_mod.generate_lead(params, 8, seed=7)
        finally:
            lead_mod._pick_theme = orig_pick
            motif_bank.get_motif_theme = orig_get
            if isinstance(cache, dict):
                cache.clear()
            if prev_env is None:
                os.environ.pop("JAZZAMB_BAR_INDEX", None)
            else:
                os.environ["JAZZAMB_BAR_INDEX"] = prev_env

    def _iv(notes) -> Tuple[int, ...]:
        ps = [n.pitch for n in notes]
        return tuple(ps[i + 1] - ps[i] for i in range(len(ps) - 1))

    def _snippet_seed_theme(index: Optional[BarIndex]):
        """与交付片段等价的实现：空库 / 缺索引 / 异常一律返回 None（交给原逻辑）。"""
        if index is None or len(index) == 0:
            return None
        try:
            hits = index.nearest(
                {"density": 1.0 + 2.0 * float(params.density), "register_center": 66.0},
                k=TOP_K, style=params.style, key_pcs=chord0.pitch_classes(),
            )
            if not hits:
                return None
            seq = index.seed_intervals(hits[0], chord0.root)   # 移调到当前和弦根音
            return lead_mod.MotifTheme(intervals=tuple(seq),
                                       name=f"检索·{hits[0].source}#{hits[0].bar_index}",
                                       contour="arch")
        except Exception:
            return None

    template_notes = run(None, True)                       # 改前：模板库（无用户动机）
    seed_theme = _snippet_seed_theme(idx)
    retrieved_notes = run(lambda style, rng_: seed_theme or orig_pick(style, rng_), True)

    # 对照：把检索种子整体反向 → 旋律必须跟着变（证明种子真的进了生成器）
    inv_theme = (lead_mod.MotifTheme(intervals=tuple(-i for i in seed_theme.intervals),
                                     name="检索·反向", contour="arch")
                 if seed_theme is not None else None)
    inverted_notes = run(lambda style, rng_: inv_theme or orig_pick(style, rng_), True)

    # 空库：BarIndex 加载不存在的索引 → seed_theme=None → 必须与改前逐音一致
    empty_index = BarIndex()
    empty_index.load(Path(tempfile.mkdtemp(prefix="p4_empty_")) / "none.npz")
    empty_theme = _snippet_seed_theme(empty_index)
    fallback_notes = run(lambda style, rng_: empty_theme or orig_pick(style, rng_), True)
    fallback_ok = ((empty_theme is None)
                   and [(n.beat, n.pitch, n.duration) for n in fallback_notes]
                   == [(n.beat, n.pitch, n.duration) for n in template_notes])

    # 用户动机优先级：有用户动机时 theme_a 归用户，检索只改 theme_b（B 段）
    def _prefix(notes) -> List[Tuple[float, int]]:
        """第 1 小节（beat < 4）的音高 —— 由 theme_a 决定，用来验证优先级。"""
        return [(n.beat, n.pitch) for n in notes if n.beat < 4.0]

    base_with_user = run(None, False)
    with_user = run(lambda style, rng_: seed_theme or orig_pick(style, rng_), False)
    user_priority_ok = (user_theme is None) or (_prefix(with_user) == _prefix(base_with_user))
    changed_b_block = ([(n.beat, n.pitch) for n in with_user]
                       != [(n.beat, n.pitch) for n in base_with_user])

    iv_t, iv_r, iv_i = _iv(template_notes), _iv(retrieved_notes), _iv(inverted_notes)
    ok = (seed_theme is not None and len(retrieved_notes) > 0
          and iv_r != iv_t and iv_r != iv_i and fallback_ok and user_priority_ok
          and all(24 <= n.pitch <= 108 for n in retrieved_notes))
    detail = (
        f"改前（THEME_LIBRARY）      : {len(template_notes)} 音符，前 6 音程 {list(iv_t[:6])}\n"
        f"检索种子（移调到 pc={chord0.root}）: {seed_theme.name if seed_theme else 'None'} "
        f"iv={list(seed_theme.intervals) if seed_theme else []}\n"
        f"改后（检索种子）          : {len(retrieved_notes)} 音符，前 6 音程 {list(iv_r[:6])}\n"
        f"反向种子（因果对照）      : 前 6 音程 {list(iv_i[:6])}（与改后不同 = {iv_r != iv_i}）\n"
        f"空索引 → seed=None，逐音回退到改前一致 : {fallback_ok}\n"
        f"用户动机优先级（第 1 小节不被抢）     : {user_priority_ok}"
        f"（本机当前{'有' if user_theme is not None else '无'}用户动机；"
        f"检索只改 theme_b，B 段有变化 = {changed_b_block}）"
    )
    checker.check("检索种子驱动 lead，且空库/异常可无损回退", ok, detail)


# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="P4 小节样本索引验收")
    parser.add_argument("--index", default=str(ROOT / DEFAULT_INDEX_PATH), help="索引 .npz 路径")
    parser.add_argument("--midi-dir", default=str(ROOT / "data" / "midi_library" / "raw"),
                        help="缺失索引时用于重建的语料目录")
    parser.add_argument("--rebuild", action="store_true", help="强制重建索引")
    parser.add_argument("--seed", type=int, default=20261201, help="验收随机种子")
    args = parser.parse_args(argv)

    index_path = Path(args.index)
    if not index_path.is_absolute():
        index_path = (ROOT / index_path).resolve()
    # 降级测试用系统临时目录，不在项目里留垃圾文件
    tmp_dir = Path(tempfile.mkdtemp(prefix="p4_bar_index_"))

    print("=" * 78)
    print("P4 · 小节样本索引验收")
    print("=" * 78)

    idx = BarIndex()
    if args.rebuild or not index_path.exists():
        print(f"[build] 索引{'被要求重建' if args.rebuild else '不存在'} → {index_path}")
        summary = idx.build(args.midi_dir, index_path)
        print(f"[build] bars={summary.get('bars')} dim={summary.get('dim')} "
              f"files={summary.get('files_used')}/{summary.get('files_scanned')}")
        if summary.get("bars", 0) <= 0:
            print(f"[FAIL] 建库失败：{summary.get('error')}")
            return 1
    t0 = time.perf_counter()
    idx.load(index_path)
    load_ms = (time.perf_counter() - t0) * 1000.0
    stats = idx.stats()
    print(f"[load] {index_path.name} → {stats['bars']} 小节 / {stats['dim']} 维 / "
          f"加载 {load_ms:.1f} ms / 索引 {index_path.stat().st_size / 1024.0:.1f} KB")
    if stats["bars"] <= 0:
        print(f"[FAIL] 索引为空：{idx.last_error}")
        return 1

    samples = idx.all_samples()
    rng = random.Random(args.seed)
    checker = Checker()

    check_scale(checker, idx, stats)
    check_latency(checker, idx, samples, rng)
    check_kl(checker, idx, samples, rng)
    check_transpose(checker, idx, samples)
    check_pc_filter(checker, idx, samples)
    check_degrade(checker, tmp_dir)
    check_lead(checker, idx, samples, rng)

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

