# -*- coding: utf-8 -*-
"""JazzAmbient v5 WebUI：多通道机架（StemRack）+ 整曲结构（ArrangementPlan）+ 指挥（Conductor）。

播放：整曲 72 小节一次性预渲染成 5 条 stem 时间线 → StemRack 混音 → sounddevice 输出。
WebUI：/api/status 返回 rack 通道状态 + arrangement 结构 + 当前小节/段落。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
from typing import Callable, Optional
import time
from concurrent.futures import ThreadPoolExecutor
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
from jazzamb.core.param_watcher import ParamWatcher
from jazzamb.engine.arrangement import build_arrangement, ArrangementGenerator

OUT = ROOT / "data" / "segments" / "stems"
OUT.mkdir(parents=True, exist_ok=True)

# ---- 手机遥控器（motif_server，5401）----
MOTIF_FILE = ROOT / "data" / "motifs" / "current.json"
MOTIF_HTTP = "http://127.0.0.1:5401"
MOTIF_WS = "ws://127.0.0.1:5401/ws"


def _num(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _read_motif_file() -> dict:
    """读取手机端写入的 current.json；文件缺失或正被原子替换时返回空字典。"""
    try:
        data = json.loads(MOTIF_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _lan_ip() -> str:
    """本机局域网 IPv4，用于提示手机访问 5401 的地址。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return str(sock.getsockname()[0])
    except OSError:
        return "127.0.0.1"


def _fetch_motif_health(timeout: float = 1.5) -> dict:
    """请求 5401 /health；motif_server 未启动时返回空字典。"""
    try:
        import urllib.request
        with urllib.request.urlopen(MOTIF_HTTP + "/health", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def motif_status_payload() -> dict:
    """汇总 current.json + 5401 /health，供主 WebUI 的「手机遥控器」面板使用。"""
    data = _read_motif_file()
    health = _fetch_motif_health()
    melody = data.get("melody") if isinstance(data.get("melody"), dict) else {}
    rhythm = data.get("rhythm") if isinstance(data.get("rhythm"), dict) else {}
    sensor = data.get("sensor") if isinstance(data.get("sensor"), dict) else {}
    motion = data.get("motion") if isinstance(data.get("motion"), dict) else None
    stats = data.get("stats") if isinstance(data.get("stats"), dict) else {}

    input_mode = str(data.get("input_mode") or "").strip().lower()
    if input_mode not in ("melody", "rhythm", "sensor"):
        input_mode = ""

    raw_tracks = rhythm.get("tracks") if isinstance(rhythm.get("tracks"), dict) else {}
    tracks = {}
    for name, steps in raw_tracks.items():
        if isinstance(steps, (list, tuple)):
            tracks[str(name)] = len(steps)

    events = rhythm.get("events") if isinstance(rhythm.get("events"), list) else []
    hits = rhythm.get("note_count")
    if hits is None:
        hits = len(events)
    notes = melody.get("note_count")
    if notes is None:
        notes = len(melody.get("notes") or [])
    pitch_range = melody.get("range") if isinstance(melody.get("range"), list) else [0, 0]
    if len(pitch_range) < 2:
        pitch_range = [0, 0]

    sensor_keys = ("density", "tension", "alpha", "beta", "gamma")
    sensor_has_data = any(sensor.get(key) is not None for key in sensor_keys)
    online = bool(health.get("ok"))
    clients = health.get("clients") if online else 0

    return {
        "ok": True,
        "server_online": online,
        "connected_clients": max(0, _int(clients, 0)),
        "input_mode": input_mode,
        "input_mode_valid": bool(input_mode),
        "mobile_url": f"http://{_lan_ip()}:5401/mobile",
        "bpm": _int(data.get("bpm"), 0),
        "melody": {
            "notes": max(0, _int(notes, 0)),
            "has_data": max(0, _int(notes, 0)) > 0,
            "pitch_range": [_int(pitch_range[0], 0), _int(pitch_range[1], 0)],
            "contour": str(melody.get("contour") or "wave"),
            "bars": max(0, _int(melody.get("bars"), 0)),
            "updated_at": str(data.get("updated_at") or ""),
        },
        "rhythm": {
            "hits": max(0, _int(hits, 0)),
            "has_data": max(0, _int(hits, 0)) > 0,
            "tracks": tracks,
            "bars": max(0, _int(rhythm.get("bars"), 0)),
            "steps_per_bar": _int(rhythm.get("steps_per_bar"), 16),
        },
        "sensor": {
            "density": _num(sensor.get("density"), 0.0),
            "tension": _num(sensor.get("tension"), 0.0),
            "alpha": _num(sensor.get("alpha"), 0.0),
            "beta": _num(sensor.get("beta"), 0.0),
            "gamma": _num(sensor.get("gamma"), 0.0),
            "has_data": sensor_has_data,
        },
        "motion": motion,
        "committed_at": str(data.get("committed_at") or ""),
        "updated_at": str(data.get("updated_at") or ""),
        "stats": {"clients": max(0, _int(stats.get("clients"), 0))},
    }


def _motif_ws_send(message: dict, timeout: float = 3.0) -> None:
    """向 5401 WebSocket 发送控制消息，并用顺序 ping/pong 确认它已被处理。"""
    from websockets.sync.client import connect

    with connect(MOTIF_WS, open_timeout=timeout, close_timeout=1.0) as ws:
        ws.send(json.dumps(message, ensure_ascii=False))
        ws.send(json.dumps({"type": "ping", "ts": int(time.time() * 1000)}, ensure_ascii=False))
        deadline = time.time() + timeout
        while True:
            remain = deadline - time.time()
            if remain <= 0:
                raise TimeoutError("motif_server 未响应 ping")
            try:
                raw = ws.recv(timeout=remain)
            except Exception as exc:
                raise TimeoutError(f"motif_server 连接中断: {type(exc).__name__}") from exc
            try:
                reply = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if isinstance(reply, dict) and reply.get("type") == "pong":
                return


def register_motif_routes(webapp) -> None:
    """把「手机遥控器」的三个代理接口注册到主 WebUI 的 Flask app。"""
    from flask import jsonify as _json

    @webapp.app.get("/api/motif/status")
    def _api_motif_status():
        try:
            return _json(motif_status_payload())
        except Exception as exc:
            return _json(ok=False, error=f"{type(exc).__name__}: {exc}"), 500

    @webapp.app.post("/api/motif/commit")
    def _api_motif_commit():
        try:
            _motif_ws_send({"type": "commit"})
            return _json(ok=True)
        except Exception as exc:
            return _json(ok=False, error=f"motif_server 不可用: {type(exc).__name__}: {exc}"), 503

    @webapp.app.post("/api/motif/clear")
    def _api_motif_clear():
        try:
            _motif_ws_send({"type": "panic"})
            return _json(ok=True)
        except Exception as exc:
            return _json(ok=False, error=f"motif_server 不可用: {type(exc).__name__}: {exc}"), 503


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


class ServeRuntime:
    """整曲运行时的可变容器。

    参数重建时 plan / rack / cond / timbre_map 会整体替换；Web API 与播放线程
    统一从这里读取，锁保证不会出现「新 plan + 旧 rack」的半旧半新状态。
    """

    def __init__(self, plan, rack: StemRack, cond: Conductor, player: "RackPlayer",
                 timbre_map=None):
        self.lock = threading.RLock()
        self.plan = plan
        self.rack = rack
        self.cond = cond
        self.player = player
        self.timbre_map = dict(timbre_map or {})
        self.generation = 0


class ParallelArrangementGenerator(ArrangementGenerator):
    """保持 ArrangementGenerator 的生成语义，只把 stem WAV 渲染并行化。

    事件生成仍按原顺序串行（保持随机数序列稳定），每个 stem 的 fluidsynth
    渲染彼此独立，32 核机器上 23 个 stem 可从 ~12s 降到 ~2s。
    """

    def __init__(self, plan, seed=None, backend="rag", max_workers=None):
        super().__init__(plan, seed=seed, backend=backend)
        self.max_workers = int(max_workers or min(8, os.cpu_count() or 4))

    def batch_generate(self):
        from jazzamb.output.timbre_orchestrator import TimbreOrchestrator
        from jazzamb.core.stem_rack import render_stem

        orch = TimbreOrchestrator(seed=self.seed)
        timbres = orch.assign_all(self.plan.style, self.plan.params.warmth,
                                  self.plan.params.airiness, 0.5)
        jobs = []
        for sec in self.plan.sections:
            for role in sec.active_roles:
                # 事件生成在主线程串行执行，确保 self.rng 顺序稳定
                jobs.append((sec, role, self._events_for(sec, role)))

        def _render(job):
            sec, role, events = job
            t0 = time.time()
            name = f"sec{sec.index:02d}_{sec.stage}_{role}"
            out_path = str(OUT / (name + ".wav"))
            info = render_stem(role, events, sec.bars, self.plan.params.bpm, out_path,
                               timbre=timbres.get(role))
            # 空事件段（例如 us_swing 的 pad）也会返回 path=None；仍保留编排器
            # 为该角色选定的音色名，避免 /api/status 的 rack.timbre 变成空串。
            if not info.get("timbre_name") and timbres.get(role):
                info["timbre_name"] = timbres[role].name
            info.update(section=sec.index, stage=sec.stage, bars=sec.bars,
                        gen_ms=int((time.time() - t0) * 1000))
            return info

        if self.max_workers <= 1:
            results = [_render(job) for job in jobs]
        else:
            with ThreadPoolExecutor(max_workers=self.max_workers,
                                    thread_name_prefix="stem-render") as pool:
                results = list(pool.map(_render, jobs))
        for info in results:
            print(f"  stem sec{info.get('section', 0):02d}_{info.get('stage', '')}_{info.get('role', ''):<6} "
                  f"bars={info.get('bars', 0):<2} events={info.get('events', 0):<3} "
                  f"render={info.get('gen_ms', 0)}ms wav={info.get('seconds', 0)}s")
        return results


def _build_stems(plan):
    """按 plan 批量生成 stems，返回 (stems, by_section, timbre_map)。"""
    gen = ParallelArrangementGenerator(plan, seed=None, backend="transformer")
    stems = gen.batch_generate()
    by_sec = {}
    for s in stems:
        by_sec.setdefault(s["section"], {})[s["role"]] = s
    timbre_map = {}
    for s in stems:
        if s.get("timbre_name"):
            timbre_map.setdefault(s["role"], s["timbre_name"])
    return stems, by_sec, timbre_map


class MotifWatcher(threading.Thread):
    """监听用户动机（data/motifs/current.json）变化，变化时触发整曲重建。"""

    def __init__(self, on_change: Callable[[], None], interval: float = 1.0):
        super().__init__(daemon=True)
        self.on_change = on_change
        self.interval = float(interval)
        self._stop_event = threading.Event()
        self.last_digest: Optional[str] = None

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                from jazzamb.engine.motif_bank import motif_digest
                d = motif_digest()
                if self.last_digest is not None and d != self.last_digest:
                    print(f"[serve] 动机变化 -> 重建整曲 (digest {self.last_digest} -> {d})", flush=True)
                    self.on_change()
                self.last_digest = d
            except Exception as e:
                print(f"[serve] MotifWatcher 错误: {type(e).__name__}: {e}", flush=True)
            self._stop_event.wait(self.interval)

    def stop(self) -> None:
        self._stop_event.set()


def rebuild_whole_track(runtime: ServeRuntime, params: MusicalParams) -> dict:
    """按新参数重建整曲，并在构建完成后一次性替换 rack.channels。

    续播策略：构建期间旧 rack 继续播放；构建完成后读取 Conductor 当前 bar，
    以「当前小节 + 小节内比例」换算成新 BPM 下的样本偏移，设置每个通道的
    pos 起点（等价于按该 offset 切片），尽量从当前小节继续。
    """
    t0 = time.time()
    print(f"[serve] 参数变化 -> 重建整曲: style={params.style} bpm={params.bpm}", flush=True)

    plan = build_arrangement(params.style, params, 72)
    stems, by_sec, timbre_map = _build_stems(plan)
    tracks = assemble_full_tracks(plan, by_sec)

    # 先完整构建新 rack（不触碰正在播放的 runtime.rack）
    new_rack = StemRack()

    # 构建完成后再取当前播放位置，尽量贴近真实切换点
    with runtime.lock:
        cur_bar = int(runtime.cond.log[-1]["bar"]) if runtime.cond.log else max(1, int(runtime.player.bar or 1))
        old_bpm = float(getattr(runtime.plan.params, "bpm", runtime.player.bpm) or 112.0)
        try:
            pos_sec = max(ch.pos for ch in runtime.rack.channels.values()) / float(runtime.rack.sr)
        except Exception:
            pos_sec = max(0, cur_bar - 1) * 4.0 * 60.0 / old_bpm
    cur_bar = max(1, min(int(cur_bar), int(plan.total_bars)))

    bar_len_old = 4.0 * 60.0 / max(1.0, old_bpm)
    bar_frac = (pos_sec % bar_len_old) / bar_len_old if bar_len_old > 0 else 0.0
    bar_frac = max(0.0, min(0.999, bar_frac))
    new_bpm = float(plan.params.bpm)
    new_bar_len = 4.0 * 60.0 / max(1.0, new_bpm)
    offset_samples = int(round((cur_bar - 1 + bar_frac) * new_bar_len * new_rack.sr))

    for role, audio in tracks.items():
        ch = new_rack.channels[role]
        ch.audio = audio
        ch.gain = 1.0
        ch.mute = False
        if len(audio) > 0:
            ch.pos = min(max(0, offset_samples), max(0, len(audio) - 1))

    new_cond = Conductor(plan, new_rack, plan.params.bpm)
    new_cond.on_bar(cur_bar)

    # 一次性切换：把新通道字典整体挂到正在播放的同一个 StemRack 上，
    # 音频回调下一次 mix() 才看到新通道，不会出现半旧半新。
    with runtime.lock:
        playing_rack = runtime.rack
        playing_rack.channels = new_rack.channels
        new_cond.rack = playing_rack
        runtime.plan = plan
        runtime.rack = playing_rack
        runtime.cond = new_cond
        runtime.timbre_map = dict(timbre_map)
        runtime.player.rack = playing_rack
        runtime.player.cond = new_cond
        runtime.player.bpm = new_bpm
        runtime.player.bar = cur_bar
        runtime.generation += 1

    print(f"[serve] 整曲重建完成: style={plan.style} bpm={plan.params.bpm} "
          f"stems={len(stems)} 用时={time.time() - t0:.1f}s 从第 {cur_bar} 小节继续", flush=True)
    return dict(style=plan.style, bpm=plan.params.bpm, stems=len(stems),
                bar=cur_bar, elapsed=round(time.time() - t0, 2))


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
        while self.running:
            # 每轮重新读取 bpm：参数重建会更新 player.bpm，新速度从下一小节开始生效
            spb = 60.0 / max(1.0, float(self.bpm or 112.0))
            time.sleep(4.0 * spb)
            self.bar += 1
            cond = self.cond
            # 以实际音频播放位置为准：重建后 track 时长变化或循环漏检时强制回绕
            lead = self.rack.channels.get("lead")
            wrapped = False
            if lead is not None and lead.audio is not None:
                dur = len(lead.audio) / float(self.rack.sr)
                pos = lead.pos / float(self.rack.sr)
                if pos >= dur - 0.25:
                    self.bar = 1
                    self.rack.rewind()
                    wrapped = True
            if not wrapped and self.bar > cond.plan.total_bars:
                self.bar = 1
                self.rack.rewind()
            cond.on_bar(self.bar)

    def stop(self):
        self.running = False
        try:
            if self.stream:
                self.stream.stop(); self.stream.close()
        except Exception:
            pass


def build_payload(runtime: ServeRuntime):
    with runtime.lock:
        rack = runtime.rack
        cond = runtime.cond
        plan = runtime.plan
        timbre_map = runtime.timbre_map
        running = runtime.player.running
        st = rack.status()
        if timbre_map:
            for role in st:
                st[role]["timbre"] = timbre_map.get(role, "")
        logs = cond.log[-1] if cond.log else dict(bar=0, section=0, stage="intro", active=[], spotlight=None)
        empty = dict(name="-", loaded=False, meta={}, pos_sec=0, duration=0, gain=0)
        arrangement = plan.summary()
        arrangement.update(bpm=plan.params.bpm, swing=round(float(plan.params.swing), 3))

        # ---- 当前真正生效的参数：来自正在发声的 ArrangementPlan + 当前 section ----
        try:
            _cur_bar = int(logs.get("bar") or 1)
            _sec = plan.section_at(max(1, min(_cur_bar, int(plan.total_bars))))
        except Exception:
            _sec = plan.sections[0] if plan.sections else None
        active_params = dict(
            style=plan.style,
            bpm=int(plan.params.bpm),
            swing=round(float(plan.params.swing), 3),
            density=round(float(plan.params.density), 3),
            airiness=round(float(plan.params.airiness), 3),
            warmth=round(float(plan.params.warmth), 3),
            tension=round(float(plan.params.tension), 3),
            stage=(_sec.stage if _sec is not None else logs.get("stage", "-")),
            bar_start=(int(_sec.bar_start) if _sec is not None else 0),
            bar_end=(int(_sec.bar_end) if _sec is not None else 0),
        )

        # ---- 目标参数：WebUI 的 state.mood 映射结果（用于「目标 vs 生效中」对比）----
        target_params = {}
        try:
            import web.app as _webapp
            _tp = params_from_state(_webapp.state)
            target_params = dict(
                style=_tp.style,
                bpm=int(_tp.bpm),
                swing=round(float(_tp.swing), 3),
                density=round(float(_tp.density), 3),
                airiness=round(float(_tp.airiness), 3),
                warmth=round(float(_tp.warmth), 3),
                tension=round(float(_tp.tension), 3),
            )
        except Exception:
            target_params = {}

        return dict(
            running=running, active="RACK", fading=False, crossfader=0.0,
            rhythm_on=True, lead_on=True, rhythm_gain=1.0, lead_gain=1.0,
            A=empty, B=empty,
            rack=st,
            arrangement=arrangement,
            current_bar=logs["bar"], current_section=logs["section"],
            current_stage=logs["stage"], active_roles=logs["active"], spotlight=logs["spotlight"],
            active_params=active_params,
            target_params=target_params,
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

    # ---- 手机遥控器：/api/motif/status | commit | clear（代理 5401 motif_server）----
    register_motif_routes(webapp)

    params = params_from_state(state)
    print(f"[serve] 多通道机架启动: {params.style} {params.bpm}BPM")

    plan = build_arrangement(params.style, params, 72)
    print(f"[serve] 整曲结构: {len(plan.sections)} 段 / {plan.total_bars} 小节 / {len(plan.stems_needed)} 个 stem")
    stems, by_sec, timbre_map = _build_stems(plan)

    tracks = assemble_full_tracks(plan, by_sec)
    rack = StemRack()
    for role, audio in tracks.items():
        rack.load(role, audio, gain=1.0)
    cond = Conductor(plan, rack, params.bpm)
    player = RackPlayer(rack, cond, params.bpm)
    runtime = ServeRuntime(plan, rack, cond, player, timbre_map)

    state.deck_control = {
        "start": lambda: player.start(),
        "stop": lambda: player.stop(),
    }
    state.deck_payload = lambda: build_payload(runtime)

    # ---- WebUI 通道控制接口（多通道机架：独立 gain / mute）----
    from flask import request as _req, jsonify as _json

    @webapp.app.post("/api/rack/channel")
    def _api_rack_channel():
        d = _req.get_json(force=True) or {}
        role = d.get("role")
        if role not in ROLES:
            return _json(error=f"unknown role: {role}"), 400
        if "gain" in d:
            runtime.rack.set_gain(role, float(d["gain"]))
        if "mute" in d:
            runtime.rack.set_mute(role, bool(d["mute"]))
        return _json(ok=True, role=role, gain=runtime.rack.channels[role].gain,
                     mute=runtime.rack.channels[role].mute)

    @webapp.app.get("/api/rack")
    def _api_rack():
        with runtime.lock:
            arrangement = runtime.plan.summary()
            arrangement.update(bpm=runtime.plan.params.bpm,
                               swing=round(float(runtime.plan.params.swing), 3))
            rack_status = runtime.rack.status()
            for role in rack_status:
                rack_status[role]["timbre"] = runtime.timbre_map.get(role, "")
            return _json(ok=True, rack=rack_status, arrangement=arrangement,
                         current=build_payload(runtime))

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

    # ---- 参数监听：/api/mood 改了 state.mood 后，0.5s 内检测并重建整曲 ----
    def _current_params():
        with state.lock:
            return params_from_state(state)

    watcher = ParamWatcher(
        params_provider=_current_params,
        on_change=lambda new_params, old_sig, new_sig: rebuild_whole_track(runtime, new_params),
        interval=0.5,
    )
    watcher.start()

    motif_watcher = MotifWatcher(lambda: rebuild_whole_track(runtime, _current_params()), interval=1.0)
    motif_watcher.start()

    if not args.no_audio:
        player.start()
        state.running = True
        print("[serve] 音频已启动（多通道机架）")

    print(f"[serve] WebUI -> http://127.0.0.1:{args.port}")
    try:
        webapp.app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
    finally:
        watcher.stop()
        motif_watcher.stop()
        player.stop()


if __name__ == "__main__":
    main()
