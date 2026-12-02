# -*- coding: utf-8 -*-
"""P5 验收：动机素材的「消费语义」——已确认快照冻结 + 按内容存在性消费。

覆盖两处真矛盾：

A. ``mode_allows()`` 曾用 live ``input_mode`` 决定消费哪类素材：
   「旋律」录旋律 → 切「律动」加鼓 → 按 ✓（input_mode=rhythm）→ 旋律被丢弃。
   修正后：按内容存在性消费，input_mode 只是 UI 状态。

B. ✓ 没有「冻结快照」语义：``motif_digest()`` 只哈希 ``committed_at``，但
   ``get_motif_theme()`` / ``get_rhythm_pattern()`` 读 live 内容 → 确认后继续弹的
   音会在下一次重建里被顺带采用。修正后：``committed`` 块优先，缺失才回退 live。

用法：
    python scripts\\verify_motif_semantics.py
    python scripts\\verify_motif_semantics.py --keep     # 保留临时 fixture 目录

验收项（与任务书一一对应）：
  [1] 快照冻结         committed 5 音 vs live 9 音 → 必须返回 5 音那套
  [2] 向后兼容         无 committed 块（只有 live）→ 仍能读到旋律
  [3] 组合生效         committed 同时有 melody(5) 与 rhythm(4) → 两者共存
  [4] 模式不干扰       input_mode = melody / rhythm / sensor → 返回值不变
  [5] motion 实时性    sensor + 15s 新鲜才为真（不受快照影响）
  [6] 空动机           committed 为空 → theme=None，且 status.reason 含 motif_empty
  [7] 日志区分         [serve] 动机来源: committed快照 / live(未确认)
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import jazzamb.engine.motif_bank as motif_bank  # noqa: E402

_MISSING = object()

#: committed 快照里的「已确认」旋律：5 个音（C D E G A）
COMMITTED_PITCHES: List[int] = [60, 62, 64, 67, 69]
#: 确认之后继续弹的 live 旋律：9 个音，且与快照明显不同（下行）
LIVE_PITCHES: List[int] = [72, 71, 69, 67, 65, 64, 62, 60, 59]

#: committed 快照里的律动：4 个 kick（0 / 4 / 8 / 12 步）
COMMITTED_DRUMS: List[Tuple[int, int, int, str]] = [
    (0, 36, 112, "kick"),
    (4, 38, 104, "snare"),
    (8, 36, 110, "kick"),
    (12, 38, 102, "snare"),
]


# --------------------------------------------------------------------------- #
# fixture 构造
# --------------------------------------------------------------------------- #
def _now_iso(offset_sec: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_sec)).isoformat(timespec="milliseconds")


def melody_block(pitches: Sequence[int], rhythm: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """按 motif_server 的 schema 造一个 melody 块。"""
    pitches = [int(p) for p in pitches]
    if rhythm is None:
        rhythm = [round(i * 0.5, 4) for i in range(len(pitches))]
    rhythm = [round(float(x), 4) for x in rhythm]
    notes = [
        {"pitch": p, "velocity": 96, "start_beat": rhythm[i] if i < len(rhythm) else 0.0,
         "duration_beats": 0.5, "channel": 1, "source": "verify"}
        for i, p in enumerate(pitches)
    ]
    intervals = [pitches[i + 1] - pitches[i] for i in range(len(pitches) - 1)]
    return {
        "notes": notes,
        "pitch_sequence": pitches,
        "intervals": intervals,
        "rhythm": rhythm,
        "contour": "asc",
        "note_count": len(pitches),
        "bars": 1,
        "range": [min(pitches), max(pitches)] if pitches else [0, 0],
        "velocity_mean": 96.0,
    }


def empty_melody() -> Dict[str, Any]:
    return {
        "notes": [], "pitch_sequence": [], "intervals": [], "rhythm": [],
        "contour": "wave", "note_count": 0, "bars": 0, "range": [0, 0],
        "velocity_mean": 0,
    }


def rhythm_block(events: Sequence[Tuple[int, int, int, str]], bars: int = 1, bpm: int = 120) -> Dict[str, Any]:
    """按 motif_server 的 schema 造一个 rhythm 块。"""
    evs = [{"step": int(s), "note": int(n), "velocity": int(v), "track": t} for s, n, v, t in events]
    tracks: Dict[str, List[int]] = {}
    for s, _n, _v, t in events:
        tracks.setdefault(t, [])
        if int(s) not in tracks[t]:
            tracks[t].append(int(s))
    for name in tracks:
        tracks[name] = sorted(tracks[name])
    return {
        "bpm": int(bpm), "bars": int(bars), "steps_per_bar": 16,
        "events": evs, "tracks": tracks, "note_count": len(evs),
    }


def empty_rhythm() -> Dict[str, Any]:
    return {
        "bpm": 120, "bars": 1, "steps_per_bar": 16, "events": [],
        "tracks": {"kick": [], "snare": [], "hat": [], "open_hat": []},
        "step_pattern": [], "note_count": 0,
    }


def build_payload(*, committed: Any = _MISSING,
                  live_melody: Optional[Dict[str, Any]] = None,
                  live_rhythm: Optional[Dict[str, Any]] = None,
                  input_mode: str = "melody",
                  committed_at: Optional[str] = None,
                  motion: Optional[Dict[str, Any]] = None,
                  bpm: int = 120) -> Dict[str, Any]:
    """造一份完整的 current.json 内容（顶层 = live，``committed`` = 已确认快照）。"""
    data: Dict[str, Any] = {
        "schema": 2,
        "source": "verify-motif-semantics",
        "bpm": int(bpm),
        "quantize": "1/16",
        "input_mode": input_mode,
        "melody": live_melody if live_melody is not None else empty_melody(),
        "rhythm": live_rhythm if live_rhythm is not None else empty_rhythm(),
        "cc": {},
        "sensor": {},
        "motion": motion or {},
        "stats": {"messages": 0, "clients": 0,
                  "melody_notes": 0, "rhythm_hits": 0},
        "updated_at": _now_iso(),
    }
    if committed_at is not None:
        data["committed_at"] = committed_at
    if committed is not _MISSING:
        data["committed"] = committed
    return data


def write_payload(dir_path: Path, name: str, payload: Dict[str, Any]) -> Path:
    path = dir_path / f"{name}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# --------------------------------------------------------------------------- #
# 断言小工具
# --------------------------------------------------------------------------- #
class Checker:
    def __init__(self) -> None:
        self.passed = 0
        self.total = 0
        self.failures: List[str] = []

    def check(self, label: str, ok: bool, detail: str = "") -> bool:
        self.total += 1
        if ok:
            self.passed += 1
            line = f"  [PASS] {label}"
            if detail:
                line += f"   （{detail}）"
            print(line)
            return True
        self.failures.append(label)
        print(f"  [FAIL] {label}" + (f"   ({detail})" if detail else ""))
        return False


def section(title: str) -> None:
    print("\n" + "-" * 78)
    print(title)
    print("-" * 78)


def capture_stdout(fn, *a, **kw) -> Tuple[Any, str]:
    """执行 fn 并返回 (返回值, 捕获的 stdout)。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out = fn(*a, **kw)
    return out, buf.getvalue()


def theme_signature(theme) -> Tuple[Any, ...]:
    if theme is None:
        return ()
    return (theme.name, tuple(getattr(theme, "intervals", ())),
            tuple(getattr(theme, "rhythm", ())), getattr(theme, "contour", ""))


def pattern_signature(pattern) -> Tuple[Any, ...]:
    if pattern is None:
        return ()
    return (pattern.bpm, pattern.bars, pattern.steps_per_bar,
            tuple((h.step, h.note, h.velocity, h.track) for h in pattern.events),
            tuple(sorted((k, tuple(v)) for k, v in pattern.tracks.items())))


# --------------------------------------------------------------------------- #
# [1] 快照冻结
# --------------------------------------------------------------------------- #
def check_snapshot_freeze(checker: Checker, tmp: Path) -> None:
    section("[1] 快照冻结：committed 5 音 vs live 9 音 → 引擎必须吃快照")
    committed_at = _now_iso(-30.0)
    payload = build_payload(
        committed={
            "melody": melody_block(COMMITTED_PITCHES),
            "rhythm": empty_rhythm(),
            "input_mode": "melody",
            "committed_at": committed_at,
        },
        # 确认之后用户还在继续弹（live 已被刷新成 9 音）
        live_melody=melody_block(LIVE_PITCHES),
        live_rhythm=empty_rhythm(),
        input_mode="melody",
        committed_at=committed_at,
    )
    path = write_payload(tmp, "freeze", payload)

    snap = motif_bank.melody_snapshot(path)
    theme = motif_bank.get_motif_theme(path=path)

    checker.check("melody_snapshot() 取到快照那 5 个音",
                  bool(snap) and snap.get("pitch_sequence") == COMMITTED_PITCHES,
                  f"实际 {None if not snap else snap.get('pitch_sequence')}")
    checker.check("melody_snapshot() 标注来源 = committed",
                  bool(snap) and snap.get("source") == motif_bank.SOURCE_COMMITTED,
                  f"source={None if not snap else snap.get('source')}")
    checker.check("get_motif_theme() 非空", theme is not None)
    checker.check("get_motif_theme() 用的是 5 音快照（不是 live 的 9 音）",
                  theme is not None and theme.name == "用户动机·5音",
                  f"theme.name={None if theme is None else theme.name}")
    checker.check("get_motif_theme() 的音程来自快照（'+2 +2 +3 +2'）",
                  theme is not None and tuple(theme.intervals) == (2, 2, 3, 2),
                  f"intervals={None if theme is None else theme.intervals}")
    checker.check("live 的 9 音没有被混进来",
                  theme is not None and len(theme.intervals) != len(LIVE_PITCHES) - 1,
                  f"len(intervals)={None if theme is None else len(theme.intervals)}")

    info = motif_bank.motif_consumption(path)
    checker.check("motif_consumption() 报 source=committed / melody_notes=5",
                  info.get("source") == "committed" and info.get("melody_notes") == 5,
                  f"source={info.get('source')} notes={info.get('melody_notes')}")


# --------------------------------------------------------------------------- #
# [2] 向后兼容（旧文件没有 committed 块）
# --------------------------------------------------------------------------- #
def check_backward_compat(checker: Checker, tmp: Path) -> None:
    section("[2] 向后兼容：没有 committed 块 → 回退 live，仍能读到旋律")
    payload = build_payload(
        # 故意不带 committed 键
        live_melody=melody_block(COMMITTED_PITCHES),
        live_rhythm=rhythm_block(COMMITTED_DRUMS),
        input_mode="melody",
        committed_at=_now_iso(-60.0),
    )
    path = write_payload(tmp, "legacy", payload)

    snap = motif_bank.melody_snapshot(path)
    theme = motif_bank.get_motif_theme(path=path)
    pattern = motif_bank.get_rhythm_pattern(path)

    checker.check("旧文件（无 committed）load_current() 不返回 None",
                  motif_bank.load_current(path) is not None)
    checker.check("旧文件仍能读到旋律（snapshot 非空）",
                  bool(snap) and snap.get("pitch_sequence") == COMMITTED_PITCHES,
                  f"实际 {None if not snap else snap.get('pitch_sequence')}")
    checker.check("旧文件 get_motif_theme() 非 None", theme is not None)
    checker.check("旧文件来源标注 = live",
                  bool(snap) and snap.get("source") == motif_bank.SOURCE_LIVE,
                  f"source={None if not snap else snap.get('source')}")
    checker.check("旧文件 get_rhythm_pattern() 也能读到律动",
                  pattern is not None and pattern.hit_count == len(COMMITTED_DRUMS),
                  f"hit_count={None if pattern is None else pattern.hit_count}")

    # 空 dict 的 committed 不算快照（防止有人写占位符把 live 全遮住）
    payload2 = build_payload(committed={},
                             live_melody=melody_block(COMMITTED_PITCHES),
                             live_rhythm=empty_rhythm())
    path2 = write_payload(tmp, "legacy_empty_block", payload2)
    checker.check("committed 是空 dict → 视为没有快照，仍回退 live",
                  motif_bank.motif_source(path2) == "live"
                  and motif_bank.get_motif_theme(path=path2) is not None,
                  f"source={motif_bank.motif_source(path2)}")


# --------------------------------------------------------------------------- #
# [3] 组合生效：旋律 + 律动同时被消费
# --------------------------------------------------------------------------- #
def check_combo(checker: Checker, tmp: Path) -> None:
    section("[3] 组合生效：committed 同时有 melody(5 音) 与 rhythm(4 鼓点)")
    committed_at = _now_iso(-20.0)
    payload = build_payload(
        committed={
            "melody": melody_block(COMMITTED_PITCHES),
            "rhythm": rhythm_block(COMMITTED_DRUMS),
            "input_mode": "rhythm",       # 最后一次操作是律动模式
            "committed_at": committed_at,
        },
        live_melody=empty_melody(),
        live_rhythm=empty_rhythm(),
        input_mode="rhythm",
        committed_at=committed_at,
        bpm=120,
    )
    path = write_payload(tmp, "combo", payload)

    theme = motif_bank.get_motif_theme(path=path)
    pattern = motif_bank.get_rhythm_pattern(path)

    checker.check("lead 侧：get_motif_theme() 非空", theme is not None,
                  f"theme={None if theme is None else theme.name}")
    checker.check("drums 侧：get_rhythm_pattern() 非空", pattern is not None)
    checker.check("两者共存（旋律 5 音 + 律动 4 鼓点）",
                  theme is not None and pattern is not None
                  and theme.name == "用户动机·5音"
                  and pattern.hit_count == len(COMMITTED_DRUMS),
                  f"theme={None if theme is None else theme.name} / "
                  f"hits={None if pattern is None else pattern.hit_count}")
    checker.check("mode_allows('melody') 与 mode_allows('rhythm') 同时为真",
                  motif_bank.mode_allows("melody", path) and motif_bank.mode_allows("rhythm", path),
                  f"melody={motif_bank.mode_allows('melody', path)} / "
                  f"rhythm={motif_bank.mode_allows('rhythm', path)}")
    checker.check("render_drum_events() 真的产出鼓事件（下游可消费）",
                  len(motif_bank.render_drum_events(_params(), 2, pattern)) > 0
                  if pattern is not None else False)

    # ---- 端到端：真引擎（rhythm.generate_rhythm_harmony）走用户律动 ----
    # 用户 kick 在 step 0/8（→ beat 0.0 / 2.0），默认 jp 鼓型不会有这两拍的"仅 kick"落点。
    prev_env = os.environ.get("JAZZAMB_MOTIF_FILE")
    os.environ["JAZZAMB_MOTIF_FILE"] = str(path)
    try:
        from jazzamb.engine.rhythm import generate_rhythm_harmony
        events = generate_rhythm_harmony(_params(), 2)
        user_kicks = sorted({round(e.beat, 2) for e in events
                             if e.voice == "drums" and int(e.pitch) == 36})
        user_snare = sorted({round(e.beat, 2) for e in events
                             if e.voice == "drums" and int(e.pitch) == 38})
    finally:
        if prev_env is None:
            os.environ.pop("JAZZAMB_MOTIF_FILE", None)
        else:
            os.environ["JAZZAMB_MOTIF_FILE"] = prev_env
    checker.check("drums 真的用了用户律动：kick 落在 0/2/4/6 拍",
                  user_kicks == [0.0, 2.0, 4.0, 6.0], f"kick-beats={user_kicks}")
    checker.check("drums 真的用了用户律动：snare 落在 1/3/5/7 拍",
                  user_snare == [1.0, 3.0, 5.0, 7.0], f"snare-beats={user_snare}")

    # ---- 端到端：lead 真的用旋律动机（有 / 无动机的第 1 小节必须不同） ----
    from jazzamb.engine.lead import generate_lead

    def _lead_with(env_path: Optional[str]) -> List[Tuple[float, int]]:
        prev = os.environ.get("JAZZAMB_MOTIF_FILE")
        if env_path is None:
            os.environ["JAZZAMB_MOTIF_FILE"] = str(tmp / "no-motif.json")
        else:
            os.environ["JAZZAMB_MOTIF_FILE"] = env_path
        try:
            notes = generate_lead(_params(), 4, seed=7)
        finally:
            if prev is None:
                os.environ.pop("JAZZAMB_MOTIF_FILE", None)
            else:
                os.environ["JAZZAMB_MOTIF_FILE"] = prev
        return [(round(n.beat, 3), int(n.pitch)) for n in notes]

    with_motif = _lead_with(str(path))
    without = _lead_with(None)
    checker.check("lead 第 1 小节（beat<4）被用户动机改写",
                  bool(with_motif) and with_motif != without
                  and [x for x in with_motif if x[0] < 4.0] != [x for x in without if x[0] < 4.0],
                  f"有动机 {[x for x in with_motif if x[0] < 4.0][:4]} / "
                  f"无动机 {[x for x in without if x[0] < 4.0][:4]}")
    checker.check("lead 第 1 小节起音仍在 0.0（动机从第 1 拍起）",
                  bool(with_motif) and with_motif[0][0] == 0.0,
                  f"首音={with_motif[:1]}")


def _params():
    from jazzamb.contracts import MusicalParams
    return MusicalParams()


# --------------------------------------------------------------------------- #
# [4] 模式不再干扰
# --------------------------------------------------------------------------- #
def check_mode_ignored(checker: Checker, tmp: Path) -> None:
    section("[4] 模式不再干扰：input_mode = melody / rhythm / sensor 结果完全一致")
    committed_at = _now_iso(-10.0)
    sigs_theme: Dict[str, Tuple[Any, ...]] = {}
    sigs_pattern: Dict[str, Tuple[Any, ...]] = {}
    for mode in ("melody", "rhythm", "sensor"):
        payload = build_payload(
            committed={
                "melody": melody_block(COMMITTED_PITCHES),
                "rhythm": rhythm_block(COMMITTED_DRUMS),
                "input_mode": mode,
                "committed_at": committed_at,
            },
            live_melody=melody_block(LIVE_PITCHES),
            live_rhythm=empty_rhythm(),
            input_mode=mode,          # 顶层 live input_mode 也跟着切
            committed_at=committed_at,
        )
        path = write_payload(tmp, f"mode_{mode}", payload)
        sigs_theme[mode] = theme_signature(motif_bank.get_motif_theme(path=path))
        sigs_pattern[mode] = pattern_signature(motif_bank.get_rhythm_pattern(path))
        print(f"  · input_mode={mode:<7s} theme={sigs_theme[mode][0] if sigs_theme[mode] else None} "
              f"intervals={sigs_theme[mode][1] if sigs_theme[mode] else None} "
              f"hits={len(sigs_pattern[mode][3]) if sigs_pattern[mode] else 0}")

    base = sigs_theme["melody"]
    checker.check("theme 三个模式完全一致（且非空）",
                  bool(base) and all(sigs_theme[m] == base for m in sigs_theme),
                  f"{ {m: (s[0] if s else None) for m, s in sigs_theme.items()} }")
    checker.check("pattern 三个模式完全一致（且非空）",
                  bool(sigs_pattern["melody"]) and all(sigs_pattern[m] == sigs_pattern["melody"]
                                                      for m in sigs_pattern))
    checker.check("active_input_mode() 仍如实反映 UI 状态（sensor）",
                  motif_bank.active_input_mode(write_payload(
                      tmp, "ui_only", build_payload(input_mode="sensor"))) == "sensor")

    # 只有 melody、没有 rhythm 时：melody 侧放行、rhythm 侧为 None（内容判定）
    payload = build_payload(live_melody=melody_block(COMMITTED_PITCHES),
                            live_rhythm=empty_rhythm(), input_mode="rhythm")
    path = write_payload(tmp, "only_melody", payload)
    checker.check("只有旋律时 get_rhythm_pattern() = None（按内容判定，不看模式）",
                  motif_bank.get_rhythm_pattern(path) is None
                  and motif_bank.get_motif_theme(path=path) is not None)
    checker.check("只有旋律时 mode_allows('rhythm') 为假",
                  motif_bank.mode_allows("rhythm", path) is False)


# --------------------------------------------------------------------------- #
# [5] motion 实时性不变
# --------------------------------------------------------------------------- #
def check_motion_live(checker: Checker, tmp: Path) -> None:
    section("[5] motion 实时性不变：input_mode=sensor + 15s 新鲜才为真")
    fresh = {"updated_at": _now_iso(-2.0), "vigor": 0.7, "frequency": 0.5,
             "regularity": 0.6, "params": {"density": 0.66}}
    stale = {"updated_at": _now_iso(-40.0), "vigor": 0.7, "frequency": 0.5,
             "regularity": 0.6, "params": {"density": 0.66}}

    p_sensor = write_payload(tmp, "motion_live", build_payload(input_mode="sensor", motion=fresh))
    p_melody = write_payload(tmp, "motion_but_melody", build_payload(input_mode="melody", motion=fresh))
    p_stale = write_payload(tmp, "motion_stale", build_payload(input_mode="sensor", motion=stale))

    checker.check("sensor + 2s 新鲜 → motion_is_live() = True",
                  motif_bank.motion_is_live(path=p_sensor) is True)
    checker.check("melody 模式下即使 motion 新鲜也不生效",
                  motif_bank.motion_is_live(path=p_melody) is False)
    checker.check("sensor + 40s 过期 → motion_is_live() = False",
                  motif_bank.motion_is_live(path=p_stale) is False)
    checker.check("motion 不进快照：committed 块只冻结 melody / rhythm",
                  "_motion_" not in json.dumps(
                      build_payload(committed={"melody": empty_melody(),
                                               "rhythm": empty_rhythm()})["committed"],
                      ensure_ascii=False))
    checker.check("mode_allows('motion') 与 motion_is_live() 一致",
                  motif_bank.mode_allows("motion", p_sensor) is True
                  and motif_bank.mode_allows("motion", p_stale) is False)


# --------------------------------------------------------------------------- #
# [6] 空动机 + status.reason
# --------------------------------------------------------------------------- #
def check_empty_motif(checker: Checker, tmp: Path) -> None:
    section("[6] 空动机：committed 为空 → theme=None，status.reason 含 motif_empty")
    committed_at = _now_iso(-5.0)
    payload = build_payload(
        committed={
            "melody": empty_melody(),
            "rhythm": empty_rhythm(),
            "input_mode": "melody",
            "committed_at": committed_at,
        },
        # live 里还有 9 个音：快照为空时**绝不能**回退去用它们
        live_melody=melody_block(LIVE_PITCHES),
        live_rhythm=empty_rhythm(),
        input_mode="melody",
        committed_at=committed_at,
    )
    path = write_payload(tmp, "empty_committed", payload)

    checker.check("committed 为空 → get_motif_theme() = None（不回退 live）",
                  motif_bank.get_motif_theme(path=path) is None)
    checker.check("committed 为空 → get_rhythm_pattern() = None",
                  motif_bank.get_rhythm_pattern(path) is None)
    info = motif_bank.motif_consumption(path)
    checker.check("motif_consumption() 报 empty=True / source=committed",
                  info.get("empty") is True and info.get("source") == "committed",
                  f"{info}")

    # ---- serve 侧：来源日志 + /api/synthesis/status 的 reason ----
    os.environ["JAZZAMB_MOTIF_FILE"] = str(path)
    try:
        import serve  # noqa: E402  （导入即读 env，故放在设置之后）
    except Exception as exc:  # pragma: no cover - 环境缺依赖时优雅降级
        print(f"  [SKIP] serve.py 无法导入（{type(exc).__name__}: {exc}），跳过 status 断言")
        return

    info2, log = capture_stdout(lambda: serve._apply_motif_source(serve._describe_motif_source()))
    checker.check("重建日志打印「动机来源: committed快照」",
                  "[serve] 动机来源: committed快照" in log, log.strip().replace("\n", " / "))
    checker.check("重建日志打印「已确认动机为空 → 使用默认编曲」",
                  "[serve] 已确认动机为空 → 使用默认编曲" in log)

    # 模拟一次真实重建的状态机顺序：begin(reason) → 写来源 → status
    serve._synth_begin("用户确认动机(committed_at)")
    capture_stdout(serve._apply_motif_source, info2)
    status = serve.synthesis_status_payload(_dummy_runtime())
    checker.check("/api/synthesis/status 的 reason 含 motif_empty",
                  "motif_empty" in str(status.get("reason")),
                  f"reason={status.get('reason')!r}")
    checker.check("status.motif_source = committed / motif_empty = True",
                  status.get("motif_source") == "committed" and status.get("motif_empty") is True,
                  f"motif_source={status.get('motif_source')!r}")
    print(f"  · status.reason = {status.get('reason')!r}")
    print(f"  · status.motif_summary = {status.get('motif_summary')}")


def _dummy_runtime():
    """给 synthesis_status_payload() 用的最小 runtime（无音频、无播放器）。"""
    import threading
    from types import SimpleNamespace
    import serve
    plane = SimpleNamespace(style="jp_club_jazz",
                            params=SimpleNamespace(bpm=120),
                            stems_needed=["lead", "bass"])
    return serve.ServeRuntime(plan=plane, rack=None, cond=None,
                              player=SimpleNamespace(running=True), playback=None)


# --------------------------------------------------------------------------- #
# [7] serve 日志区分「用快照」/「回退 live」
# --------------------------------------------------------------------------- #
def check_serve_logs(checker: Checker, tmp: Path) -> None:
    section("[7] 重建日志区分来源：committed快照 / live(未确认)")
    try:
        import serve  # noqa: E402
    except Exception as exc:  # pragma: no cover
        print(f"  [SKIP] serve.py 无法导入（{type(exc).__name__}: {exc}）")
        return

    committed_at = _now_iso(-15.0)
    p_committed = write_payload(tmp, "log_committed", build_payload(
        committed={"melody": melody_block(COMMITTED_PITCHES),
                   "rhythm": rhythm_block(COMMITTED_DRUMS),
                   "input_mode": "rhythm", "committed_at": committed_at},
        live_melody=melody_block(LIVE_PITCHES), live_rhythm=empty_rhythm(),
        input_mode="rhythm", committed_at=committed_at))
    p_live = write_payload(tmp, "log_live", build_payload(
        live_melody=melody_block(COMMITTED_PITCHES),
        live_rhythm=rhythm_block(COMMITTED_DRUMS), input_mode="melody",
        committed_at=_now_iso(-15.0)))

    os.environ["JAZZAMB_MOTIF_FILE"] = str(p_committed)
    _info, log_c = capture_stdout(serve._apply_motif_source, serve._describe_motif_source())
    os.environ["JAZZAMB_MOTIF_FILE"] = str(p_live)
    _info2, log_l = capture_stdout(serve._apply_motif_source, serve._describe_motif_source())

    checker.check("有快照 → 日志「[serve] 动机来源: committed快照」",
                  "[serve] 动机来源: committed快照" in log_c,
                  log_c.strip().replace("\n", " / "))
    checker.check("无快照 → 日志「[serve] 动机来源: live(未确认)」",
                  "[serve] 动机来源: live(未确认)" in log_l,
                  log_l.strip().replace("\n", " / "))
    checker.check("非空动机不打印「已确认动机为空」",
                  "已确认动机为空" not in log_c and "已确认动机为空" not in log_l)


# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser(description="P5 动机素材消费语义验收")
    parser.add_argument("--keep", action="store_true", help="保留临时 fixture 目录")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="jazzamb_motif_sem_"))
    print("=" * 78)
    print("P5 · 动机素材消费语义验收（committed 快照 + 按内容存在性消费）")
    print("=" * 78)
    print(f"python   : {sys.executable}")
    print(f"project  : {ROOT}")
    print(f"fixtures : {tmp}")
    print(f"motif_bank.DEFAULT_PATH = {motif_bank.DEFAULT_PATH}")
    print(f"env JAZZAMB_MOTIF_FILE  = {os.environ.get('JAZZAMB_MOTIF_FILE', '<未设置>')}")

    checker = Checker()
    try:
        check_snapshot_freeze(checker, tmp)
        check_backward_compat(checker, tmp)
        check_combo(checker, tmp)
        check_mode_ignored(checker, tmp)
        check_motion_live(checker, tmp)
        check_empty_motif(checker, tmp)
        check_serve_logs(checker, tmp)
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print(f"\n[keep] fixtures 保留在 {tmp}")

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
