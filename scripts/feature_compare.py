# -*- coding: utf-8 -*-
"""旋律特征提取与对比：Transformer 参考样本 vs 当前 RAG。

用法：
  python scripts\feature_compare.py before     # 用当前 lead.py 抓一份快照
  python scripts\feature_compare.py after      # 改写后再抓
  python scripts\feature_compare.py show       # 只打印三列（before/after 已存在）

特征家族（对应任务步骤2）：
  1) 相邻音程直方图（-12..+12）
  2) 时值分布（0.25/0.5/0.75/1.0/1.5/2.0 拍占比）
  3) 起音位置 mod 1.0 相位（正拍 / 0.5 反拍 / 2/3 摇摆）
  4) 密度（音符/小节）、音域（min/max/中位）
  5) 强拍和弦契合度（harmony.progression_for）
  6) 句长分布（连续音符之间的间隔）
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.harmony import progression_for

REF_DIR = ROOT / "data" / "ref_samples" / "melody"
BARS = 8

DUR_BUCKETS = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0]
PHASE_BINS = 12  # 每 1/12 拍一个 bin

# 与 gen_ref_samples.py 保持一致的 6 组参数（用于生成同口径 RAG 样本）
JOBS = [
    ("jp_seed101", "jp_club_jazz", 101,
     MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0, density=0.50,
                   airiness=0.55, warmth=0.60, tension=0.30)),
    ("jp_seed202", "jp_club_jazz", 202,
     MusicalParams(style="jp_club_jazz", bpm=116, swing=0.0, density=0.58,
                   airiness=0.45, warmth=0.62, tension=0.42)),
    ("jp_seed303", "jp_club_jazz", 303,
     MusicalParams(style="jp_club_jazz", bpm=110, swing=0.0, density=0.42,
                   airiness=0.62, warmth=0.58, tension=0.26)),
    ("us_seed404", "us_swing", 404,
     MusicalParams(style="us_swing", bpm=138, swing=0.66, density=0.55,
                   airiness=0.50, warmth=0.60, tension=0.30)),
    ("us_seed505", "us_swing", 505,
     MusicalParams(style="us_swing", bpm=142, swing=0.66, density=0.62,
                   airiness=0.42, warmth=0.62, tension=0.38)),
    ("us_seed606", "us_swing", 606,
     MusicalParams(style="us_swing", bpm=132, swing=0.66, density=0.48,
                   airiness=0.58, warmth=0.58, tension=0.24)),
]


def _chord_at(style: str, bars: int, beat: float):
    prog = progression_for(style, bars)
    bar = min(len(prog) - 1, max(0, int(beat // 4)))
    return prog[bar]


def compute_features(events: Sequence[NoteEvent], style: str, bars: int = BARS) -> Dict:
    ev = sorted(events, key=lambda e: (e.beat, e.pitch))
    n = len(ev)
    feat: Dict = {"n_notes": n, "bars": bars}
    if n == 0:
        return feat

    # ---- 密度 / 音域 ----
    pitches = [e.pitch for e in ev]
    feat["density_per_bar"] = n / bars
    feat["pitch_min"] = min(pitches)
    feat["pitch_max"] = max(pitches)
    feat["pitch_median"] = statistics.median(pitches)
    feat["pitch_mean"] = round(statistics.fmean(pitches), 2)
    feat["pitch_range"] = max(pitches) - min(pitches)

    # ---- 相邻音程直方图 ----
    intervals = [pitches[i + 1] - pitches[i] for i in range(n - 1)]
    hist = {k: 0 for k in range(-12, 13)}
    over = 0
    for iv in intervals:
        if -12 <= iv <= 12:
            hist[iv] += 1
        else:
            over += 1
    m = max(1, len(intervals))
    feat["interval_hist"] = hist
    feat["interval_hist_pct"] = {k: round(100.0 * v / m, 1) for k, v in hist.items()}
    feat["interval_over12_pct"] = round(100.0 * over / m, 1)
    feat["mean_abs_interval"] = round(statistics.fmean([abs(x) for x in intervals]), 2) if intervals else 0.0
    feat["stepwise_pct"] = round(100.0 * sum(1 for x in intervals if abs(x) <= 2) / m, 1)
    feat["leap_pct"] = round(100.0 * sum(1 for x in intervals if abs(x) >= 5) / m, 1)
    feat["unison_pct"] = round(100.0 * sum(1 for x in intervals if x == 0) / m, 1)
    feat["repeat_ratio"] = round(sum(1 for x in intervals if x == 0) / m, 3)

    # ---- 时值分布 ----
    durs = [round(e.duration, 3) for e in ev]
    feat["dur_pct"] = {}
    for b in DUR_BUCKETS:
        cnt = sum(1 for d in durs if abs(d - b) < 0.13)
        feat["dur_pct"][b] = round(100.0 * cnt / n, 1)
    matched = sum(sum(1 for d in durs if abs(d - b) < 0.13) for b in DUR_BUCKETS)
    feat["dur_other_pct"] = round(100.0 * (n - matched) / n, 1)
    feat["mean_duration"] = round(statistics.fmean(durs), 3)
    feat["median_duration"] = round(statistics.median(durs), 3)

    # ---- 起音相位 mod 1.0 ----
    phases = [e.beat - int(e.beat // 1) for e in ev]  # frac in [0,1)
    bins = [0] * PHASE_BINS
    for p in phases:
        idx = min(PHASE_BINS - 1, int(p * PHASE_BINS))
        bins[idx] += 1
    feat["phase_bins"] = [round(100.0 * b / n, 1) for b in bins]
    feat["onbeat_pct"] = round(100.0 * sum(1 for p in phases if p < 0.05 or p > 0.95) / n, 1)
    feat["offbeat_05_pct"] = round(100.0 * sum(1 for p in phases if abs(p - 0.5) < 0.05) / n, 1)
    feat["swing_23_pct"] = round(100.0 * sum(1 for p in phases if abs(p - 2.0 / 3.0) < 0.05) / n, 1)
    feat["offgrid_pct"] = round(100.0 * sum(
        1 for p in phases
        if min(p, abs(p - 0.25), abs(p - 0.5), abs(p - 0.75), abs(p - 1.0),
               abs(p - 1.0 / 3.0), abs(p - 2.0 / 3.0)) > 0.04) / n, 1)

    # ---- 强拍和弦契合度 ----
    # 强拍：小节内第 1、3 拍（beat % 4 in {0,2}）；四分音符落点另算。
    strong_total = strong_fit = 0
    quarter_total = quarter_fit = 0
    for e in ev:
        frac = e.beat - int(e.beat // 1)
        if frac > 0.06 and frac < 0.94:
            continue  # 非整拍不计入强拍契合
        chord = _chord_at(style, bars, e.beat)
        pcs = set(chord.pitch_classes())
        in_chord = (e.pitch % 12) in pcs
        quarter_total += 1
        quarter_fit += int(in_chord)
        if int(round(e.beat)) % 4 in (0, 2):
            strong_total += 1
            strong_fit += int(in_chord)
    feat["chord_fit_strong_pct"] = round(100.0 * strong_fit / strong_total, 1) if strong_total else 0.0
    feat["chord_fit_quarter_pct"] = round(100.0 * quarter_fit / quarter_total, 1) if quarter_total else 0.0
    feat["strong_beat_n"] = strong_total

    # ---- 句长分布（连续音符之间的间隔）----
    gaps = []
    for i in range(n - 1):
        gap = ev[i + 1].beat - (ev[i].beat + ev[i].duration)
        gaps.append(max(0.0, gap))
    feat["mean_gap"] = round(statistics.fmean(gaps), 3) if gaps else 0.0
    feat["legato_pct"] = round(100.0 * sum(1 for g in gaps if g <= 0.25) / max(1, len(gaps)), 1)
    feat["rest_gap_pct"] = round(100.0 * sum(1 for g in gaps if g > 0.75) / max(1, len(gaps)), 1)
    # 以 0.75 拍休止切句，统计每句音符数
    phrase_sizes: List[int] = []
    if ev:
        cur = 1
        prev_end = ev[0].beat + ev[0].duration
        for i in range(1, n):
            if ev[i].beat - prev_end > 0.75:
                phrase_sizes.append(cur)
                cur = 1
            else:
                cur += 1
            prev_end = max(prev_end, ev[i].beat + ev[i].duration)
        phrase_sizes.append(cur)
    feat["phrase_sizes"] = phrase_sizes
    feat["n_phrases"] = len(phrase_sizes)
    feat["mean_phrase_len"] = round(statistics.fmean(phrase_sizes), 2) if phrase_sizes else 0.0
    feat["phrase_size_hist"] = dict(sorted(Counter(phrase_sizes).items()))

    return feat


def aggregate(features_list: Sequence[Dict]) -> Dict:
    """多段样本按均值聚合（直方图取占比均值）。"""
    feats = [f for f in features_list if f.get("n_notes", 0) > 0]
    if not feats:
        return {}
    agg: Dict = {}
    scalar_keys = [
        "density_per_bar", "pitch_min", "pitch_max", "pitch_median", "pitch_mean",
        "pitch_range", "mean_abs_interval", "stepwise_pct", "leap_pct", "unison_pct",
        "mean_duration", "median_duration", "onbeat_pct", "offbeat_05_pct",
        "swing_23_pct", "offgrid_pct", "chord_fit_strong_pct", "chord_fit_quarter_pct",
        "mean_gap", "legato_pct", "rest_gap_pct", "mean_phrase_len", "n_phrases",
    ]
    for k in scalar_keys:
        vals = [f[k] for f in feats if k in f]
        agg[k] = round(statistics.fmean(vals), 2) if vals else 0.0
    # 音程直方图
    agg["interval_hist_pct"] = {}
    for iv in range(-12, 13):
        vals = [f["interval_hist_pct"][str(iv)] if str(iv) in f["interval_hist_pct"]
                else f["interval_hist_pct"][iv] for f in feats]
        agg["interval_hist_pct"][iv] = round(statistics.fmean(vals), 1)
    # 时值占比
    agg["dur_pct"] = {}
    for b in DUR_BUCKETS:
        vals = [f["dur_pct"][str(b)] if str(b) in f["dur_pct"] else f["dur_pct"][b] for f in feats]
        agg["dur_pct"][b] = round(statistics.fmean(vals), 1)
    agg["dur_other_pct"] = round(statistics.fmean([f["dur_other_pct"] for f in feats]), 1)
    # 相位 bins
    agg["phase_bins"] = [round(statistics.fmean([f["phase_bins"][i] for f in feats]), 1)
                         for i in range(PHASE_BINS)]
    return agg


def load_transformer_events():
    out = []
    for name, style, seed, params in JOBS:
        p = REF_DIR / f"{name}.json"
        if not p.exists():
            raise SystemExit(f"缺少参考样本 {p}，先跑 gen_ref_samples.py")
        data = json.loads(p.read_text(encoding="utf-8"))
        evs = [NoteEvent(beat=e["beat"], pitch=e["pitch"], duration=e["duration"],
                         velocity=e["velocity"], bus="lead", voice="lead")
               for e in data["events"]]
        out.append((name, style, evs))
    return out


def gen_rag_events(label: str):
    from jazzamb.engine.lead import generate_lead
    out = []
    for name, style, seed, params in JOBS:
        evs = generate_lead(params, BARS, seed=seed)
        out.append((name, style, evs))
    return out


def feature_set(events_by_sample):
    return [compute_features(evs, style, BARS) for _, style, evs in events_by_sample]


def dump_events(path: Path, events_by_sample):
    payload = {}
    for name, style, evs in events_by_sample:
        payload[name] = {
            "style": style,
            "events": [{"beat": e.beat, "pitch": e.pitch, "duration": e.duration,
                        "velocity": e.velocity} for e in evs],
        }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def fmt_phase_bins(feats: Dict) -> str:
    bins = feats.get("phase_bins", [])
    if not bins:
        return "-"
    # 打印 0, 1/4, 1/2, 2/3, 3/4 附近的关键 bin
    def near(t):
        idx = min(PHASE_BINS - 1, int(round(t * PHASE_BINS)) % PHASE_BINS)
        return bins[idx]
    return f"正拍{near(0):.0f}% 1/4={near(0.25):.0f}% 1/2={near(0.5):.0f}% 2/3={near(2/3):.0f}% 3/4={near(0.75):.0f}%"


def _gv(container, key):
    """取值：兼容内存 dict（int/float 键）与 JSON 回读（字符串键）。"""
    if key in container:
        return container[key]
    return container.get(str(key), 0)


def print_table(rows: Dict[str, Dict]):
    order = ["Transformer", "RAG(前)", "RAG(后)"]
    label_w = 26
    col_w = 16

    def prow(label, getter):
        cells = []
        for key in order:
            d = rows.get(key)
            cells.append(getter(d) if d else "-")
        print(f"{label:<{label_w}}" + "".join(f"{c:>{col_w}}" for c in cells))

    print(f"{'指标':<{label_w}}" + "".join(f"{k:>{col_w}}" for k in order if k in rows))
    print("-" * (label_w + col_w * len([k for k in order if k in rows])))
    prow("音符数/小节", lambda d: f"{d.get('density_per_bar',0):.2f}")
    prow("音域 min-max(中位)", lambda d: f"{d.get('pitch_min',0):.0f}-{d.get('pitch_max',0):.0f}({d.get('pitch_median',0):.0f})")
    prow("音域跨度(半音)", lambda d: f"{d.get('pitch_range',0):.0f}")
    prow("平均|音程|(半音)", lambda d: f"{d.get('mean_abs_interval',0):.2f}")
    prow("级进占比 |i|<=2", lambda d: f"{d.get('stepwise_pct',0):.1f}%")
    prow("大跳占比 |i|>=5", lambda d: f"{d.get('leap_pct',0):.1f}%")
    prow("同音重复占比", lambda d: f"{d.get('unison_pct',0):.1f}%")
    prow("音程 -2/-1/0/+1/+2 %", lambda d: "/".join(
        f"{_gv(d.get('interval_hist_pct',{}), k):.0f}" for k in (-2, -1, 0, 1, 2)))
    prow("时值 0.25/0.5/0.75", lambda d: "/".join(
        f"{_gv(d.get('dur_pct',{}), k):.0f}" for k in (0.25, 0.5, 0.75)) + "%")
    prow("时值 1.0/1.5/2.0", lambda d: "/".join(
        f"{_gv(d.get('dur_pct',{}), k):.0f}" for k in (1.0, 1.5, 2.0)) + "%")
    prow("平均时值(拍)", lambda d: f"{d.get('mean_duration',0):.2f}")
    prow("起音相位", lambda d: fmt_phase_bins(d))
    prow("强拍和弦契合", lambda d: f"{d.get('chord_fit_strong_pct',0):.1f}%")
    prow("整拍和弦契合", lambda d: f"{d.get('chord_fit_quarter_pct',0):.1f}%")
    prow("平均句长(音)", lambda d: f"{d.get('mean_phrase_len',0):.2f}")
    prow("平均音符间隔(拍)", lambda d: f"{d.get('mean_gap',0):.2f}")
    prow("长休止(>0.75拍)占比", lambda d: f"{d.get('rest_gap_pct',0):.1f}%")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "show"

    tf_events = load_transformer_events()
    tf_feats = feature_set(tf_events)
    tf_agg = aggregate(tf_feats)

    rows = {"Transformer": tf_agg}

    if mode in ("before", "after"):
        rag_events = gen_rag_events(mode)
        rag_feats = feature_set(rag_events)
        rag_agg = aggregate(rag_feats)
        label = "RAG(前)" if mode == "before" else "RAG(后)"
        rows[label] = rag_agg
        (REF_DIR / f"rag_{mode}_features.json").write_text(
            json.dumps({"aggregate": rag_agg, "per_sample": rag_feats},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        dump_events(REF_DIR / f"rag_{mode}_events.json", rag_events)
        (REF_DIR / "transformer_features.json").write_text(
            json.dumps({"aggregate": tf_agg, "per_sample": tf_feats},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[saved] {REF_DIR / f'rag_{mode}_features.json'}")
    else:
        # show: 加载已保存的 before/after
        for m, lab in (("before", "RAG(前)"), ("after", "RAG(后)")):
            p = REF_DIR / f"rag_{m}_features.json"
            if p.exists():
                rows[lab] = json.loads(p.read_text(encoding="utf-8"))["aggregate"]

    print()
    print("=" * 90)
    print(f"旋律特征对比（6 段均值：jp×3 + us×3，bars=8）  模式:{mode}")
    print("=" * 90)
    print_table(rows)
    print()


if __name__ == "__main__":
    main()
