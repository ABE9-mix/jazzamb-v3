# -*- coding: utf-8 -*-
"""JazzAmbient v5 WebUI：多通道机架（StemRack）+ 整曲结构（ArrangementPlan）+ 指挥（Conductor）。

播放：整曲 72 小节一次性预渲染成 5 条 stem 时间线 → StemRack 混音 → sounddevice 输出。
WebUI：/api/status 返回 rack 通道状态 + arrangement 结构 + 当前小节/段落。
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

import numpy as np
import sounddevice as sd

from jazzamb.contracts import MusicalParams
from jazzamb.core.stem_rack import StemRack, ROLES, read_wav
from jazzamb.core.conductor import Conductor
from jazzamb.engine.arrangement import build_arrangement, ArrangementGenerator

OUT = ROOT / "data" / "segments" / "stems"
OUT.mkdir(parents=True, exist_ok=True)


def params_from_state(state) -> MusicalParams:
    mood = getattr(state, "mood", None)
    if mood is not None:
        try:
            from jazzamb.mood.mapper import MoodMapper
            p = MoodMapper().map(mood)
            p.bars_per_segment = 4
            return p
        except Exception:
            pass
    p = dict(state.params or {})
    return MusicalParams(style=p.get("style", "jp_club_jazz"), bpm=int(p.get("bpm", 112)),
                         swing=float(p.get("swing", 0.0)), density=float(p.get("density", 0.5)),
                         airiness=float(p.get("airiness", 0.55)), warmth=float(p.get("warmth", 0.6)),
                         tension=float(p.get("tension", 0.3)), bars_per_segment=4)


def assemble_full_tracks(plan, stems_by_section, sr=44100):
    """把各 section 的 stem 按小节偏移拼成整曲时间线（每角色一条）。"""
    spb = 60.0 / plan.params.bpm
    total = int(round(plan.total_bars * 4 * spb * sr))
    tracks = {r: np.zeros((total, 2), dtype=np.float32) for r in ROLES}
    for sec in plan.sections:
        offset = int(round((sec.bar_start - 1) * 4 * spb * sr))
        for role, s in stems_by_section.get(sec.index, {}).items():
            if not s.get("path"):
                continue
            audio, sr2 = read_wav(s["path"])
            end = min(offset + len(audio), total)
            if end > offset:
                tracks[role][offset:end] += audio[:end - offset]
    return tracks


class RackPlayer:
    """sounddevice 输出 + 逐小节指挥调度。"""

    def __init__(self, rack: StemRack, cond: Conductor, bpm: float, sr: int = 44100):
        self.rack = rack
        self.cond = cond
        self.bpm = float(bpm)
        self.sr = sr
        self.stream = None
        self.running = False
        self.bar = 0
        self._thread = None

    def _callback(self, outdata, frames, t, status):
        outdata[:] = self.rack.mix(frames)

    def start(self):
        self.running = True
        self.cond.on_bar(1)
        self.bar = 1
        self.stream = sd.OutputStream(samplerate=self.sr, channels=2, dtype="float32",
                                      blocksize=1024, callback=self._callback, latency="low")
        self.stream.start()
        self._thread = threading.Thread(target=self._bar_loop, daemon=True)
        self._thread.start()

    def _bar_loop(self):
        spb = 60.0 / self.bpm
        while self.running:
            time.sleep(4.0 * spb)
            self.bar += 1
            if self.bar > self.cond.plan.total_bars:
                self.bar = 1
                self.rack.rewind()
            self.cond.on_bar(self.bar)

    def stop(self):
        self.running = False
        try:
            if self.stream:
                self.stream.stop(); self.stream.close()
        except Exception:
            pass


def build_payload(rack, cond, plan, running, timbre_map=None):
    st = rack.status()
    if timbre_map:
        for role in st:
            st[role]["timbre"] = timbre_map.get(role, "")
    logs = cond.log[-1] if cond.log else dict(bar=0, section=0, stage="intro", active=[], spotlight=None)
    empty = dict(name="-", loaded=False, meta={}, pos_sec=0, duration=0, gain=0)
    return dict(
        running=running, active="RACK", fading=False, crossfader=0.0,
        rhythm_on=True, lead_on=True, rhythm_gain=1.0, lead_gain=1.0,
        A=empty, B=empty,
        rack=st,
        arrangement=plan.summary(),
        current_bar=logs["bar"], current_section=logs["section"],
        current_stage=logs["stage"], active_roles=logs["active"], spotlight=logs["spotlight"],
        engine=dict(mode="stem_rack", connected=True, import_ok=True,
                    raw=dict(bar=logs["bar"], total_bars=plan.total_bars), error=None),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5400)
    ap.add_argument("--no-audio", action="store_true")
    args = ap.parse_args()

    import web.app as webapp
    state = webapp.state

    params = params_from_state(state)
    print(f"[serve] 多通道机架启动: {params.style} {params.bpm}BPM")

    plan = build_arrangement(params.style, params, 72)
    print(f"[serve] 整曲结构: {len(plan.sections)} 段 / {plan.total_bars} 小节 / {len(plan.stems_needed)} 个 stem")
    gen = ArrangementGenerator(plan, seed=None, backend="rag")
    stems = gen.batch_generate()
    by_sec = {}
    for s in stems:
        by_sec.setdefault(s["section"], {})[s["role"]] = s
    timbre_map = {}
    for s in stems:
        if s.get("timbre_name"):
            timbre_map.setdefault(s["role"], s["timbre_name"])

    tracks = assemble_full_tracks(plan, by_sec)
    rack = StemRack()
    for role, audio in tracks.items():
        rack.load(role, audio, gain=1.0)
    cond = Conductor(plan, rack, params.bpm)
    player = RackPlayer(rack, cond, params.bpm)

    state.deck_control = {
        "start": lambda: player.start(),
        "stop": lambda: player.stop(),
    }
    state.deck_payload = lambda: build_payload(rack, cond, plan, player.running, timbre_map)

    # ---- WebUI 通道控制接口（多通道机架：独立 gain / mute）----
    from flask import request as _req, jsonify as _json

    @webapp.app.post("/api/rack/channel")
    def _api_rack_channel():
        d = _req.get_json(force=True) or {}
        role = d.get("role")
        if role not in ROLES:
            return _json(error=f"unknown role: {role}"), 400
        if "gain" in d:
            rack.set_gain(role, float(d["gain"]))
        if "mute" in d:
            rack.set_mute(role, bool(d["mute"]))
        return _json(ok=True, role=role, gain=rack.channels[role].gain,
                     mute=rack.channels[role].mute)

    @webapp.app.get("/api/rack")
    def _api_rack():
        return _json(ok=True, rack=rack.status(), arrangement=plan.summary(),
                     current=build_payload(rack, cond, plan, player.running))

    @webapp.app.post("/api/rack/start")
    def _api_rack_start():
        if not player.running:
            player.start()
        state.running = True
        return _json(ok=True, running=True)

    @webapp.app.post("/api/rack/stop")
    def _api_rack_stop():
        player.stop()
        state.running = False
        return _json(ok=True, running=False)

    if not args.no_audio:
        player.start()
        state.running = True
        print("[serve] 音频已启动（多通道机架）")

    print(f"[serve] WebUI -> http://127.0.0.1:{args.port}")
    try:
        webapp.app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
    finally:
        player.stop()


if __name__ == "__main__":
    main()
