# -*- coding: utf-8 -*-
"""JazzAmbient 动机输入服务（motif_server）。

一个进程同时提供：
- WebSocket  ws://0.0.0.0:5401        —— 手机页面发 note_on / note_off / cc / sensor / motion / mode
- HTTP       http://0.0.0.0:5401/mobile —— 移动端演奏页面（无需 Flask）
- HTTP       http://0.0.0.0:5401/motifs —— 当前动机 JSON（只读）
- HTTP       http://0.0.0.0:5401/engine/status|start|stop —— 5400 引擎代理
  （/engine/status 会合并 /api/status 与 /api/synthesis/status：running/bpm/bar
    + state/message/stems_done/stems_total/cooldown_remaining_sec）
- WS         commit 会立即回一份 state（新增 commit 字段：已提交 / 已排队 / 空动机）
- HTTP       http://0.0.0.0:5401/health —— 健康检查

设计要点：
- 独立于 serve.py（5400）运行，互不影响；
- 单进程 asyncio，所有状态变更串行；
- 写盘使用 tmp + os.replace 原子替换，读者永远看到完整 JSON；
- 量化支持 1/16、1/8T、1/16T；鼓固定 16 分步进；
- note_off 丢失时 4 秒自动收尾，避免挂音。

用法：
    python motif_server.py --port 5401 --host 0.0.0.0
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import ipaddress
import json
import logging
import math
import os
import socket
import ssl as ssl_module
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set, Tuple
from urllib.parse import urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    for _s in (sys.stdout, sys.stderr):
        _s.reconfigure(encoding="utf-8", line_buffering=True)
except Exception:
    pass

PROTOCOL_VERSION = "1.0"
SCHEMA_VERSION = 2
DEFAULT_MOTIF_FILE = Path(os.environ.get(
    "JAZZAMB_MOTIF_FILE",
    str(ROOT / "data" / "motifs" / "current.json"),
))
MOBILE_TEMPLATE = ROOT / "web" / "templates" / "mobile.html"
DEFAULT_SSL_CERT = ROOT / "data" / "certs" / "motif-cert.pem"
DEFAULT_SSL_KEY = ROOT / "data" / "certs" / "motif-key.pem"
ENGINE_BASE = os.environ.get("JAZZAMB_ENGINE_BASE", "http://127.0.0.1:5400").rstrip("/")
#: 整曲重建冷却秒数：与 serve.py 的 RebuildGate(cooldown_sec=150) 保持一致。
#: 手机端在冷却期内再次按 ✓ 时，靠它算出「已排队，将在 N 秒后开始准备」。
COOLDOWN_SEC = float(os.environ.get("JAZZAMB_COOLDOWN_SEC", "150"))

# General MIDI 鼓音色 → 轨道名
DRUM_TRACK_MAP: Dict[int, str] = {
    35: "kick", 36: "kick",
    37: "rim", 38: "snare", 39: "clap", 40: "snare",
    41: "tom", 42: "hat", 43: "tom", 44: "hat", 45: "tom",
    46: "open_hat", 47: "tom", 48: "tom", 49: "crash", 50: "tom",
    51: "ride", 52: "crash", 53: "ride", 54: "perc", 55: "crash",
    56: "perc", 57: "crash", 58: "perc", 59: "perc",
}
MAIN_TRACKS = ("kick", "snare", "hat", "open_hat", "clap", "rim")

CLIENTS: Set[ServerConnection] = set()
LOG = logging.getLogger("motif")


def now_ms() -> float:
    return time.time() * 1000.0


def iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def safe_int(value: Any, default: int) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def classify_contour(pitches: List[int]) -> str:
    """按首尾差与峰值位置粗分轮廓：asc / desc / arch / wave。"""
    if len(pitches) < 3:
        return "wave"
    first, last = int(pitches[0]), int(pitches[-1])
    peak_idx = max(range(len(pitches)), key=lambda i: pitches[i])
    valley_idx = min(range(len(pitches)), key=lambda i: pitches[i])
    if last - first >= 3 and peak_idx >= len(pitches) - 2:
        return "asc"
    if first - last >= 3 and valley_idx >= len(pitches) - 2:
        return "desc"
    if 0 < peak_idx < len(pitches) - 1 and pitches[peak_idx] - min(first, last) >= 2:
        return "arch"
    return "wave"


def quant_step(name: str) -> float:
    return {"1/16": 0.25, "1/8T": 1.0 / 3.0, "1/16T": 1.0 / 6.0}.get(str(name), 0.25)


def track_of(note: int) -> str:
    return DRUM_TRACK_MAP.get(int(note), "perc")


# ---------------------------------------------------------------------------
# 状态存储
# ---------------------------------------------------------------------------
class MotifStore:
    """动机状态机：内存为准，写盘为快照。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.bpm = 112
        self.quantize = "1/16"
        self.bars = 1
        self.input_mode = "melody"
        self.transport_t0_ms: Optional[float] = None
        self.active_notes: Dict[Tuple[int, int], Dict[str, Any]] = {}
        self.melody_notes: List[Dict[str, Any]] = []
        self.rhythm_events: Dict[Tuple[int, int], Dict[str, Any]] = {}
        self.cc: Dict[str, int] = {}
        self.sensor: Dict[str, Any] = {}
        self.motion: Dict[str, Any] = {}
        self.motion_buffers: Dict[Any, Deque[Tuple[float, float, float]]] = {}
        self.motion_last_calc: Dict[Any, float] = {}
        self.started_at = iso_now()
        self.cleared_at = ""
        self.stats: Dict[str, Any] = {
            "messages": 0,
            "clients": 0,
            "melody_notes": 0,
            "rhythm_hits": 0,
            "started_at": self.started_at,
        }
        self.dirty = False
        self.version = 0
        self.last_write_at = 0.0
        # ---- 动作连续性：确认回执 + 冷却窗口 ----
        # commit_ack 会随 /motifs 与 WS state 一起下发，页面据此把
        # 「已提交 / 已排队 / 空动机」这些结果落到界面上。
        self.commit_seq = 0
        self.commit_ack: Dict[str, Any] = {}
        self.last_commit_epoch = 0.0
        self._committed_at: Optional[str] = None
        # 已确认快照：commit 那一刻的 melody / rhythm 完整副本。
        # 引擎优先消费它（motif_bank 的 ``committed`` 块），
        # 所以「✓ 之后继续弹的音」不会被下一次重建偷用。
        self._committed_snapshot: Dict[str, Any] = {}
        self.data: Dict[str, Any] = self._empty()
        self._load_existing()

    # ---------------- 初始化 / 空结构 ----------------
    def _empty(self) -> Dict[str, Any]:
        return {
            "schema": SCHEMA_VERSION,
            "updated_at": iso_now(),
            "source": "jazzamb-mobile",
            "bpm": 112,
            "quantize": "1/16",
            "input_mode": self.input_mode,
            "melody": {
                "notes": [],
                "pitch_sequence": [],
                "intervals": [],
                "rhythm": [],
                "contour": "wave",
                "note_count": 0,
                "bars": 0,
                "range": [0, 0],
                "velocity_mean": 0,
            },
            "rhythm": {
                "bpm": 112,
                "bars": 1,
                "steps_per_bar": 16,
                "events": [],
                "tracks": {"kick": [], "snare": [], "hat": [], "open_hat": []},
                "step_pattern": [],
                "note_count": 0,
            },
            "cc": {},
            "sensor": {},
            "motion": {},
            "commit": {},
            "committed": {},
            "stats": dict(self.stats),
            "last_message": {},
        }

    def _load_existing(self) -> None:
        """启动时恢复上一次的动机（若文件合法）。"""
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, ValueError):
            self._rebuild()
            return
        if not isinstance(data, dict):
            self._rebuild()
            return
        try:
            self.bpm = max(40, min(220, safe_int(data.get("bpm"), 112)))
            self.quantize = str(data.get("quantize") or "1/16")
            stored_mode = str(data.get("input_mode") or "melody").lower()
            if stored_mode in ("melody", "rhythm", "sensor", "audio"):
                self.input_mode = stored_mode
            melody = data.get("melody") or {}
            for note in melody.get("notes") or []:
                if not isinstance(note, dict):
                    continue
                self.melody_notes.append({
                    "pitch": safe_int(note.get("pitch"), 60),
                    "velocity": max(1, min(127, safe_int(note.get("velocity"), 90))),
                    "start_beat": round(max(0.0, safe_float(note.get("start_beat"), 0.0)), 4),
                    "duration_beats": round(max(0.05, safe_float(note.get("duration_beats"), 0.25)), 4),
                    "channel": safe_int(note.get("channel"), 1),
                    "source": str(note.get("source") or "restore"),
                })
            rhythm = data.get("rhythm") or {}
            self.bars = max(1, min(4, safe_int(rhythm.get("bars"), 1)))
            for ev in rhythm.get("events") or []:
                if not isinstance(ev, dict):
                    continue
                note = safe_int(ev.get("note"), 36)
                step = max(0, safe_int(ev.get("step"), 0))
                self.rhythm_events[(note, step)] = {
                    "note": note,
                    "step": step,
                    "velocity": max(1, min(127, safe_int(ev.get("velocity"), 100))),
                    "track": str(ev.get("track") or track_of(note)),
                }
            cc = data.get("cc") or {}
            if isinstance(cc, dict):
                self.cc = {str(k): max(0, min(127, safe_int(v, 0))) for k, v in cc.items()}
            sensor = data.get("sensor") or {}
            if isinstance(sensor, dict):
                self.sensor = dict(sensor)
            motion = data.get("motion") or {}
            if isinstance(motion, dict):
                self.motion = dict(motion)
            # 已确认快照：服务重启后必须原样恢复，否则引擎会把 live 当成「已确认」
            block = data.get("committed")
            if isinstance(block, dict) and block:
                self._committed_snapshot = dict(block)
                LOG.info("已恢复确认快照: committed_at=%s", block.get("committed_at"))
            LOG.info("已恢复历史动机: melody=%d rhythm=%d", len(self.melody_notes), len(self.rhythm_events))
        except Exception as exc:
            LOG.warning("历史动机解析失败，按空状态启动: %s", exc)
            self.melody_notes.clear()
            self.rhythm_events.clear()
        self._load_committed()
        self._rebuild()

    # ---------------- 消息入口 ----------------
    def handle(self, msg: Dict[str, Any], client_key: Any = None) -> Optional[Dict[str, Any]]:
        if not isinstance(msg, dict):
            return {"type": "error", "message": "消息必须是 JSON 对象"}
        mtype = str(msg.get("type") or "").strip().lower()
        self.stats["messages"] += 1
        self.data["last_message"] = {
            "type": mtype,
            "ts": safe_int(msg.get("ts"), int(now_ms())),
            "at": iso_now(),
        }
        try:
            if mtype == "ping":
                return {"type": "pong", "ts": msg.get("ts"), "server_ts": int(now_ms())}
            if mtype == "hello":
                return None
            if mtype == "note_on":
                self._note_on(msg)
            elif mtype == "note_off":
                self._note_off(msg)
            elif mtype == "cc":
                self._cc(msg)
            elif mtype == "sensor":
                self._sensor(msg)
            elif mtype in ("motion", "motion_sample"):
                # 轨迹样本高频到达，只有真正重算特征（≤5Hz）时才 touch 写盘。
                self._motion_message(msg, client_key, mtype)
                return None
            elif mtype == "transport":
                self._transport(msg)
            elif mtype == "mode":
                self._mode(msg)
            elif mtype == "audio_melody":
                # 音频哼唱识别结果 → 整条旋律整体替换（见 _audio_melody）
                self._audio_melody(msg)
            elif mtype == "panic":
                self._panic()
            elif mtype == "commit":
                # 用户按「确认」：收尾当前按住的音 → 空动机/排队判断 → 回执
                return self._commit(msg)
            else:
                return {"type": "error", "message": f"未知消息类型: {mtype}"}
        except (TypeError, ValueError) as exc:
            return {"type": "error", "message": "字段校验失败", "detail": str(exc)}
        self._touch()
        return None

    def _touch(self) -> None:
        self.dirty = True
        self.version += 1
        self._rebuild()

    # ---------------- 旋律 ----------------
    def _note_on(self, msg: Dict[str, Any]) -> None:
        note = safe_int(msg.get("note"), -1)
        if not 0 <= note <= 127:
            raise ValueError(f"note 必须在 0-127: {msg.get('note')!r}")
        velocity = max(1, min(127, safe_int(msg.get("velocity"), 96)))
        channel = safe_int(msg.get("channel"), 1)
        if channel == 10:
            self._drum_hit(msg, note, velocity)
            return
        if channel not in (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16):
            channel = 1
        q = quant_step(str(msg.get("quantize") or self.quantize))
        raw = self._beat_from_msg(msg)
        start = max(0.0, round(raw / q) * q)
        key = (channel, note)
        if key in self.active_notes:
            self._close_note(key, msg, force_end=start)
        self.active_notes[key] = {
            "pitch": note,
            "velocity": velocity,
            "start_beat": round(start, 4),
            "channel": channel,
            "ts": safe_float(msg.get("ts"), now_ms()),
            "source": str(msg.get("source") or "keyboard"),
        }

    def _note_off(self, msg: Dict[str, Any]) -> None:
        note = safe_int(msg.get("note"), -1)
        channel = safe_int(msg.get("channel"), 1)
        if channel == 10:
            if msg.get("remove"):
                step = self._step_from_msg(msg)
                self.rhythm_events.pop((note, step), None)
                self._rebuild_bars()
            return
        key = (channel, note)
        if key not in self.active_notes:
            return
        self._close_note(key, msg)

    def _close_note(self, key: Tuple[int, int], msg: Dict[str, Any],
                    force_end: Optional[float] = None) -> None:
        act = self.active_notes.pop(key, None)
        if not act:
            return
        q = quant_step(str(msg.get("quantize") or self.quantize))
        if force_end is not None:
            end = float(force_end)
        else:
            end = self._beat_from_msg(msg)
        dur = max(q, round((end - act["start_beat"]) / q) * q)
        dur = min(8.0, max(0.05, dur))
        self.melody_notes.append({
            "pitch": int(act["pitch"]),
            "velocity": int(act["velocity"]),
            "start_beat": round(float(act["start_beat"]), 4),
            "duration_beats": round(float(dur), 4),
            "channel": int(act["channel"]),
            "source": act.get("source", "keyboard"),
        })
        if len(self.melody_notes) > 512:
            self.melody_notes = self.melody_notes[-512:]

    def _beat_from_msg(self, msg: Dict[str, Any]) -> float:
        if "beat" in msg and msg.get("beat") is not None:
            return max(0.0, safe_float(msg.get("beat"), 0.0))
        ts = safe_float(msg.get("ts"), now_ms())
        # 客户端时间戳与当前传输起点差太远（换设备 / 换页面 / 旧会话），
        # 说明这是一个新的 take，重新以当前消息为起点，避免算出天文数字的 beat。
        if self.transport_t0_ms is None or abs(ts - self.transport_t0_ms) > 3600_000:
            self.transport_t0_ms = ts
        return max(0.0, (ts - self.transport_t0_ms) * self.bpm / 60000.0)

    # ---------------- 鼓 ----------------
    def _step_from_msg(self, msg: Dict[str, Any]) -> int:
        bars = max(1, min(4, safe_int(msg.get("bars"), self.bars or 1)))
        total = bars * 16
        if msg.get("step") is not None:
            step = safe_int(msg.get("step"), 0)
        else:
            beat = self._beat_from_msg(msg)
            step = int(round(beat / 0.25))
        return int(step % total)

    def _drum_hit(self, msg: Dict[str, Any], note: int, velocity: int) -> None:
        step = self._step_from_msg(msg)
        key = (note, step)
        self.rhythm_events[key] = {
            "note": note,
            "step": step,
            "velocity": velocity,
            "track": track_of(note),
        }
        if len(self.rhythm_events) > 512:
            # 保留最近的 512 个鼓点
            ordered = sorted(self.rhythm_events.values(), key=lambda x: (x["step"], x["note"]))[-512:]
            self.rhythm_events = {(e["note"], e["step"]): e for e in ordered}
        self._rebuild_bars()

    def _rebuild_bars(self) -> None:
        if not self.rhythm_events:
            self.bars = max(1, self.bars)
            return
        max_step = max(e["step"] for e in self.rhythm_events.values())
        self.bars = max(1, min(4, max_step // 16 + 1))

    # ---------------- CC / 传感器 ----------------
    def _cc(self, msg: Dict[str, Any]) -> None:
        controller = safe_int(msg.get("controller"), -1)
        if not 0 <= controller <= 127:
            raise ValueError("controller 必须在 0-127")
        value = max(0, min(127, safe_int(msg.get("value"), 0)))
        self.cc[str(controller)] = value
        if controller == 1:
            self.sensor["density"] = round(value / 127.0, 3)
        elif controller == 2:
            self.sensor["tension"] = round(value / 127.0, 3)
        self.sensor["updated_at"] = iso_now()

    def _sensor(self, msg: Dict[str, Any]) -> None:
        for key in ("alpha", "beta", "gamma", "ax", "ay", "az", "gx", "gy", "gz"):
            if key in msg:
                self.sensor[key] = round(safe_float(msg.get(key), 0.0), 3)
        mapped = msg.get("mapped") or {}
        if isinstance(mapped, dict):
            if "density" in mapped:
                self.sensor["density"] = round(clamp(safe_float(mapped.get("density"), 0.5), 0.0, 1.0), 3)
            if "tension" in mapped:
                self.sensor["tension"] = round(clamp(safe_float(mapped.get("tension"), 0.3), 0.0, 1.0), 3)
        self.sensor["updated_at"] = iso_now()

    # ---------------- 运动轨迹特征 ----------------
    def _motion_message(self, msg: Dict[str, Any], client_key: Any, mtype: str) -> None:
        """motion_sample（单点）或 motion（批量）→ 3 秒环形缓冲 → 特征。"""
        key = client_key if client_key is not None else "__default__"
        samples: List[Any]
        if mtype == "motion":
            raw = msg.get("samples")
            samples = list(raw) if isinstance(raw, (list, tuple)) else []
        else:
            samples = [[msg.get("t"), msg.get("x"), msg.get("y")]]
        if not samples:
            return
        buffer = self.motion_buffers.get(key)
        if buffer is None:
            buffer = deque()
            self.motion_buffers[key] = buffer
        changed = False
        for sample in samples:
            try:
                if isinstance(sample, dict):
                    t = float(sample.get("t"))
                    x = float(sample.get("x"))
                    y = float(sample.get("y"))
                else:
                    t, x, y = float(sample[0]), float(sample[1]), float(sample[2])
            except (TypeError, ValueError, IndexError):
                continue
            if not (math.isfinite(t) and math.isfinite(x) and math.isfinite(y)):
                continue
            x = max(-1.0, min(1.0, x))
            y = max(-1.0, min(1.0, y))
            # 页面刷新后 t 会归零：检测到时间倒流就开新轨迹段。
            if buffer and t < buffer[-1][0] - 1.0:
                buffer.clear()
                self.motion_last_calc[key] = float("-inf")
            buffer.append((t, x, y))
            cutoff = t - 3.0
            while buffer and buffer[0][0] < cutoff:
                buffer.popleft()
            changed = True
        if not changed:
            return
        latest_t = float(buffer[-1][0])
        last_t = self.motion_last_calc.get(key, float("-inf"))
        if latest_t - last_t < 0.2:
            return
        if len(buffer) < 2:
            return
        self.motion_last_calc[key] = latest_t
        try:
            from jazzamb.engine.motion_features import extract_features, motion_payload
            payload = motion_payload(extract_features(list(buffer)))
        except Exception as exc:
            LOG.warning("运动特征计算失败: %s", exc)
            return
        payload["updated_at"] = iso_now()
        self.motion = payload
        self._touch()

    def drop_motion_client(self, client_key: Any) -> None:
        self.motion_buffers.pop(client_key, None)
        self.motion_last_calc.pop(client_key, None)

    # ---------------- 输入模式 ----------------
    def _mode(self, msg: Dict[str, Any]) -> None:
        """旋律 / 律动 / 姿态三选一，切换时立即写入 current.json。"""
        mode = str(msg.get("mode") or "").strip().lower()
        if mode not in ("melody", "rhythm", "sensor", "audio"):
            raise ValueError(f"未知输入模式: {mode!r}")
        self.input_mode = mode

    # ---------------- 音频哼唱（basic-pitch → melody_notes） ----------------
    def _audio_melody(self, msg: Dict[str, Any]) -> None:
        """整段音频识别结果：一次性替换 melody_notes（不是追加）。

        ``audio_to_melody()`` 的 melody.notes 由 /api/motif/from-audio 转发过来。
        逐条容错归一化（非法 pitch 丢弃），最多留 256 个音；同时清空按住的
        active_notes，并把 input_mode 落到 "melody"（音频旋律按旋律素材消费）。
        由 handle() 末尾的 _touch() 触发 _rebuild() 重算 pitch_sequence 等派生字段。
        """
        raw_notes = msg.get("notes") or []
        if not isinstance(raw_notes, (list, tuple)):
            raw_notes = []
        normalized: List[Dict[str, Any]] = []
        for raw in raw_notes:
            if not isinstance(raw, dict):
                continue
            pitch = safe_int(raw.get("pitch"), -1)
            if not 0 <= pitch <= 127:
                continue
            velocity = max(1, min(127, safe_int(raw.get("velocity"), 90)))
            start_beat = round(max(0.0, safe_float(raw.get("start_beat"), 0.0)), 4)
            duration_beats = round(max(0.05, safe_float(raw.get("duration_beats"), 0.25)), 4)
            channel = safe_int(raw.get("channel"), 1)
            if not 1 <= channel <= 16:
                channel = 1
            normalized.append({
                "pitch": int(pitch),
                "velocity": int(velocity),
                "start_beat": start_beat,
                "duration_beats": duration_beats,
                "channel": channel,
                "source": str(raw.get("source") or "basic-pitch"),
            })
        # 一次识别 = 一整条旋律：整体替换（不是 append）；上限 256 音防快照膨胀。
        self.melody_notes = normalized[:256]
        self.active_notes.clear()
        self.input_mode = "melody"

    # ---------------- 传输 ----------------
    def _transport(self, msg: Dict[str, Any]) -> None:
        action = str(msg.get("action") or "").lower()
        target = str(msg.get("target") or "all").lower()
        if action == "start":
            if "bpm" in msg:
                self.bpm = max(40, min(220, safe_int(msg.get("bpm"), self.bpm)))
            if "quantize" in msg:
                qname = str(msg.get("quantize") or "1/16")
                if qname in ("1/16", "1/8T", "1/16T"):
                    self.quantize = qname
            if target in ("melody", "all"):
                self.melody_notes.clear()
                self.active_notes.clear()
                self.transport_t0_ms = safe_float(msg.get("ts"), now_ms())
            if target in ("rhythm", "all"):
                self.bars = max(1, min(4, safe_int(msg.get("bars"), self.bars or 1)))
                if target == "all":
                    self.rhythm_events.clear()
            return
        if action == "stop":
            self._flush_active(short=True)
            return
        if action == "clear":
            if target in ("melody", "all"):
                self.melody_notes.clear()
                self.active_notes.clear()
            if target in ("rhythm", "all"):
                self.rhythm_events.clear()
                self.bars = 1
            self.cleared_at = iso_now()
            return
        raise ValueError(f"未知 transport.action: {action}")

    def _panic(self) -> None:
        self.active_notes.clear()
        self.melody_notes.clear()
        self.rhythm_events.clear()
        self.bars = 1
        self.cc.clear()
        self.sensor.clear()
        self.motion.clear()
        self.motion_buffers.clear()
        self.motion_last_calc.clear()
        self.cleared_at = iso_now()

    # ---------------- 自动收尾 ----------------
    # ---------------- 确认时间持久化 ----------------
    # 服务重启后 committed_at 若丢失，引擎会误判成「动机变了」而重复整曲重建
    # （一次 2 分钟）。所以把确认时间单独存一份侧车文件。
    COMMITTED_SIDECAR = "committed_at.json"

    def _persist_committed(self) -> None:
        try:
            sidecar = self.path.parent / self.COMMITTED_SIDECAR
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(
                json.dumps({"committed_at": self._committed_at or ""}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as exc:
            LOG.warning("确认时间落盘失败: %s", exc)

    def _load_committed(self) -> None:
        try:
            sidecar = self.path.parent / self.COMMITTED_SIDECAR
            if sidecar.exists():
                data = json.loads(sidecar.read_text(encoding="utf-8"))
                stamp = str(data.get("committed_at") or "").strip()
                if stamp:
                    self._committed_at = stamp
        except Exception as exc:
            LOG.warning("确认时间读取失败: %s", exc)

    def _commit(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        """按 ✓：收尾挂音 → 空动机拦截 → 写 committed 快照 → 同步回执。

        - 回执类型仍是 state（只加字段），页面据此显示「已提交 / 已排队 / 没有内容」；
        - 每次调用都会落盘（``_touch``），否则「弹完松手再按 ✓」不会触发引擎重建；
        - ``target`` 只是历史字段，服务端语义是「提交当前全部已录内容」，
          所以快照记录 ``input_mode``，不再回传 target。
        """
        force = bool(msg.get("force"))
        self._flush_active()
        # 先重算出「此刻」的 live 素材，快照才是用户按 ✓ 时的样子
        self._rebuild()
        melody_count = len(self.melody_notes)
        rhythm_count = len(self.rhythm_events)
        now = time.time()
        since_last = (now - self.last_commit_epoch) if self.last_commit_epoch else None
        queued = bool(since_last is not None and since_last < COOLDOWN_SEC)
        wait_sec = int(math.ceil(COOLDOWN_SEC - since_last)) if queued else 0

        if melody_count == 0 and rhythm_count == 0 and not force:
            self.commit_seq += 1
            self.commit_ack = {
                "seq": self.commit_seq,
                "input_mode": self.input_mode,
                "accepted": False,
                "reason": "empty",
                "message": "当前没有可确认的内容",
                "at": iso_now(),
                "melody_notes": 0,
                "rhythm_hits": 0,
                "queued": False,
                "wait_sec": 0,
                "forced": False,
                "cooldown_sec": COOLDOWN_SEC,
                "cooldown_remaining_sec": round(max(0.0, wait_sec), 1) if queued else 0.0,
                "has_committed": bool(self._committed_snapshot),
            }
            LOG.info("确认跳过（空动机）: input_mode=%s", self.input_mode)
        else:
            self._committed_at = iso_now()
            self._persist_committed()
            # 已确认快照：melody / rhythm 的完整副本 + 当时的模式
            self._committed_snapshot = {
                "committed_at": self._committed_at,
                "input_mode": self.input_mode,
                "melody": copy.deepcopy(self.data.get("melody") or {}),
                "rhythm": copy.deepcopy(self.data.get("rhythm") or {}),
            }
            if not queued:
                # 冷却窗口从「真正放行的那一次」重新计时；冷却期内的重复确认不重置
                self.last_commit_epoch = now
            self.commit_seq += 1
            self.commit_ack = {
                "seq": self.commit_seq,
                "input_mode": self.input_mode,
                "accepted": True,
                "reason": "queued" if queued else "ok",
                "message": f"已排队，将在 {wait_sec} 秒后开始准备" if queued else "已提交",
                "at": self._committed_at,
                "melody_notes": melody_count,
                "rhythm_hits": rhythm_count,
                "queued": queued,
                "wait_sec": wait_sec,
                "forced": force,
                "cooldown_sec": COOLDOWN_SEC,
                "cooldown_remaining_sec": round(max(0.0, COOLDOWN_SEC - since_last), 1) if queued else 0.0,
                "has_committed": True,
            }
            LOG.info("确认: input_mode=%s melody=%d rhythm=%d queued=%s wait=%ss",
                     self.input_mode, melody_count, rhythm_count, queued, wait_sec)

        # 关键：无论有没有挂音，都要落盘并广播，否则引擎收不到「确认」这个信号
        self._touch()
        return {
            "type": "state",
            "commit": dict(self.commit_ack),
            "melody_notes": melody_count,
            "rhythm_hits": rhythm_count,
            "committed_at": self._committed_at or "",
            "cooldown_remaining_sec": self.commit_ack.get("cooldown_remaining_sec", 0.0),
            "stats": dict(self.stats, clients=len(CLIENTS)),
        }

    def _flush_active(self, short: bool = False) -> int:
        if not self.active_notes:
            return 0
        count = 0
        for key in list(self.active_notes.keys()):
            act = self.active_notes[key]
            q = quant_step(self.quantize)
            self.melody_notes.append({
                "pitch": int(act["pitch"]),
                "velocity": int(act["velocity"]),
                "start_beat": round(float(act["start_beat"]), 4),
                "duration_beats": round(q if short else max(q, q * 2), 4),
                "channel": int(act["channel"]),
                "source": act.get("source", "auto"),
            })
            del self.active_notes[key]
            count += 1
        if count:
            self._touch()
        return count

    def flush_stale(self, max_age_ms: float = 4000.0) -> int:
        if not self.active_notes:
            return 0
        cutoff = now_ms() - max_age_ms
        stale = [k for k, v in self.active_notes.items() if safe_float(v.get("ts"), 0) < cutoff]
        if not stale:
            return 0
        count = 0
        q = quant_step(self.quantize)
        for key in stale:
            act = self.active_notes.pop(key, None)
            if not act:
                continue
            self.melody_notes.append({
                "pitch": int(act["pitch"]),
                "velocity": int(act["velocity"]),
                "start_beat": round(float(act["start_beat"]), 4),
                "duration_beats": round(q, 4),
                "channel": int(act["channel"]),
                "source": act.get("source", "auto"),
            })
            count += 1
        if count:
            self._touch()
        return count

    # ---------------- 派生数据 ----------------
    def _rebuild(self) -> None:
        melody_notes = sorted(self.melody_notes, key=lambda n: (n["start_beat"], n["pitch"]))
        pitches = [int(n["pitch"]) for n in melody_notes]
        intervals = [int(pitches[i + 1] - pitches[i]) for i in range(len(pitches) - 1)]
        base = melody_notes[0]["start_beat"] if melody_notes else 0.0
        rhythm = [round(n["start_beat"] - base, 4) for n in melody_notes]
        max_end = max((n["start_beat"] + n["duration_beats"] for n in melody_notes), default=0.0)
        bars = int(max_end // 4) + (1 if max_end % 4 > 1e-9 else 0) if melody_notes else 0

        rhythm_events = sorted(self.rhythm_events.values(), key=lambda e: (e["step"], e["note"]))
        tracks: Dict[str, List[int]] = {name: [] for name in MAIN_TRACKS}
        for ev in rhythm_events:
            name = ev.get("track") or track_of(ev["note"])
            tracks.setdefault(name, [])
            if ev["step"] not in tracks[name]:
                tracks[name].append(ev["step"])
        for name in list(tracks.keys()):
            tracks[name] = sorted(tracks[name])

        total_steps = max(1, self.bars * 16)
        step_pattern: List[List[int]] = []
        for step in range(total_steps):
            row = []
            for name in ("kick", "snare", "hat", "open_hat"):
                row.append(1 if step in tracks.get(name, []) else 0)
            step_pattern.append(row)

        self.stats["melody_notes"] = len(melody_notes)
        self.stats["rhythm_hits"] = len(rhythm_events)

        self.data = {
            "schema": SCHEMA_VERSION,
            "committed_at": getattr(self, "_committed_at", None),
            # 已确认快照：引擎优先消费这一块（没有它才回退 live）
            "committed": copy.deepcopy(self._committed_snapshot) if self._committed_snapshot else {},
            # 最近一次确认的回执（已提交 / 已排队 / 空动机）：页面与验收脚本都读它
            "commit": dict(self.commit_ack),
            "updated_at": iso_now(),
            "source": "jazzamb-mobile",
            "bpm": int(self.bpm),
            "quantize": self.quantize,
            "input_mode": self.input_mode,
            "melody": {
                "notes": melody_notes,
                "pitch_sequence": pitches,
                "intervals": intervals,
                "rhythm": rhythm,
                "contour": classify_contour(pitches),
                "note_count": len(pitches),
                "bars": bars,
                "range": [min(pitches), max(pitches)] if pitches else [0, 0],
                "velocity_mean": round(sum(n["velocity"] for n in melody_notes) / len(melody_notes), 1)
                if melody_notes else 0,
            },
            "rhythm": {
                "bpm": int(self.bpm),
                "bars": int(self.bars),
                "steps_per_bar": 16,
                "events": rhythm_events,
                "tracks": tracks,
                "step_pattern": step_pattern,
                "note_count": len(rhythm_events),
            },
            "cc": dict(sorted(self.cc.items(), key=lambda kv: int(kv[0]))),
            "sensor": dict(self.sensor),
            "motion": dict(self.motion),
            "stats": dict(self.stats, clients=len(CLIENTS), cleared_at=self.cleared_at),
            "last_message": self.data.get("last_message", {}) if isinstance(self.data, dict) else {},
        }

    def snapshot(self) -> Dict[str, Any]:
        # 保证 HTTP 拿到的是一份不会在序列化过程中被改动的副本
        try:
            return json.loads(json.dumps(self.data, ensure_ascii=False))
        except Exception:
            return self.data

    def write_now(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        payload = json.dumps(self.data, ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        os.replace(str(tmp), str(self.path))
        self.dirty = False
        self.last_write_at = time.time()


# ---------------------------------------------------------------------------
# HTTP（与 WebSocket 共用 5401 端口）
# ---------------------------------------------------------------------------
def _http_response(status: int, reason: str, body: bytes,
                   content_type: str = "text/plain; charset=utf-8",
                   extra: Optional[Dict[str, str]] = None) -> Response:
    headers = Headers()
    headers["Content-Type"] = content_type
    headers["Content-Length"] = str(len(body))
    headers["Cache-Control"] = "no-store"
    headers["Access-Control-Allow-Origin"] = "*"
    if extra:
        for key, value in extra.items():
            headers[key] = value
    return Response(status, reason, headers, body)


def _json_response(status: int, payload: Dict[str, Any]) -> Response:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return _http_response(status, "OK" if 200 <= status < 300 else "Error", body,
                          "application/json; charset=utf-8")


_HTTP_POST_PATCHED = False


def install_http_post_support() -> None:
    """让 websockets 的握手解析器接受 POST。

    websockets 15 的 Request.parse 只接受 GET（WebSocket 握手用），但手机页面需要
    在同一个 5401 端口 POST /engine/start|stop。这里在解析层把 POST 请求行改写成
    等长 GET 交给原解析器，并把原始方法记录到 request.method，供 process_request 使用。
    """
    global _HTTP_POST_PATCHED
    if _HTTP_POST_PATCHED:
        return
    original_parse = Request.parse.__func__

    @classmethod
    def parse_with_method(cls, read_line):
        state: Dict[str, str] = {}
        first_line = {"done": False}

        def proxy_read_line(size):
            line = yield from read_line(size)
            if not first_line["done"]:
                first_line["done"] = True
                try:
                    method, raw_path, protocol = line[:-2].split(b" ", 2)
                except ValueError:
                    return line
                if method == b"POST":
                    state["method"] = "POST"
                    line = b"GET " + raw_path + b" " + protocol + b"\r\n"
            if line.lower().startswith(b"content-length:"):
                # websockets 的握手解析器不接受请求体；POST 端点不需要 body，
                # 这里把 body 读掉并丢弃，同时跳过 Content-Length 头。
                try:
                    length = int(line.split(b":", 1)[1].strip() or b"0")
                except (IndexError, ValueError):
                    length = 0
                reader = getattr(read_line, "__self__", None)
                if length > 0 and reader is not None and hasattr(reader, "read_exact"):
                    yield from reader.read_exact(length)
                line = yield from read_line(size)
            return line

        request = yield from original_parse(cls, proxy_read_line)
        try:
            request.method = state.get("method", "GET")
        except Exception:
            pass
        return request

    Request.parse = parse_with_method
    _HTTP_POST_PATCHED = True


def _engine_request(path: str, method: str = "GET", timeout: float = 5.0) -> Tuple[int, Dict[str, Any]]:
    """请求 5400 引擎，返回 (status_code, json_dict)。"""
    url = f"{ENGINE_BASE}{path}"
    data = b"{}" if method == "POST" else None
    request = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except ValueError:
                payload = {"ok": False, "error": "引擎返回非 JSON", "raw": raw[:300].decode("utf-8", "replace")}
            return response.status, payload if isinstance(payload, dict) else {"ok": True, "data": payload}
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {"ok": False, "error": f"引擎 HTTP {exc.code}"}
        return exc.code, payload if isinstance(payload, dict) else {"ok": False, "error": str(payload)}
    except Exception as exc:
        return 502, {"ok": False, "error": f"engine {ENGINE_BASE} 不可用: {type(exc).__name__}: {exc}"}


def _pick_engine_status(payload: Dict[str, Any]) -> Dict[str, Any]:
    deck = payload.get("deck") if isinstance(payload.get("deck"), dict) else {}
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    bar_info = payload.get("bar") if isinstance(payload.get("bar"), dict) else {}
    bar = deck.get("current_bar", payload.get("current_bar", 0))
    return {
        "running": bool(payload.get("running")),
        "style": str(payload.get("style") or params.get("style") or ""),
        "bpm": safe_int(params.get("bpm") if params.get("bpm") is not None else bar_info.get("bpm"), 0),
        "bar": safe_int(bar, 0),
        "stage": str(deck.get("current_stage") or payload.get("current_stage") or ""),
    }


def _pick_synth_status(payload: Dict[str, Any]) -> Dict[str, Any]:
    """从 /api/synthesis/status 里挑手机端要用的字段（其余字段不转发）。

    语义：state=warming|rebuilding|ready|paused；message 是引擎给的中文文案；
    stems_done/stems_total 用来显示「准备中 · 12/23」；cooldown_remaining_sec
    决定按下 ✓ 之后是「已提交」还是「已排队」。
    """
    return {
        "state": str(payload.get("state") or ""),
        "message": str(payload.get("message") or ""),
        "reason": str(payload.get("reason") or ""),
        "stems_done": safe_int(payload.get("stems_done"), 0),
        "stems_total": safe_int(payload.get("stems_total"), 0),
        "cooldown_remaining_sec": round(safe_float(payload.get("cooldown_remaining_sec"), 0.0), 1),
        "pending": bool(payload.get("pending")),
        "error": str(payload.get("error") or ""),
        "version": safe_int(payload.get("version"), 0),
        "playing_version": safe_int(payload.get("playing_version"), 0),
        "elapsed_sec": safe_float(payload.get("elapsed_sec"), 0.0),
    }


def make_process_request(store: MotifStore):
    """构造 websockets 的 process_request 回调：处理普通 HTTP 与引擎代理。"""

    def process_request(connection: ServerConnection, request: Request):
        # WebSocket 升级请求交给 websockets 自己处理；普通 HTTP 由这里响应。
        upgrade = str(request.headers.get("Upgrade", "")).lower()
        if upgrade == "websocket":
            return None
        path = urlsplit(request.path).path or "/"
        method = str(getattr(request, "method", "GET")).upper()

        # ---- 引擎代理（手机页面在 5401，不直接跨域访问 5400）----
        if path == "/engine/status":
            if method != "GET":
                return _http_response(405, "Method Not Allowed",
                                      b'{"ok":false,"error":"GET required"}',
                                      "application/json; charset=utf-8",
                                      {"Allow": "GET"})
            status, payload = _engine_request("/api/status", "GET", timeout=3)
            if status != 200:
                # 5400 不可达 / 异常：保持失败语义，页面据此判断「引擎未响应 / 引擎离线」
                merged = dict(payload) if isinstance(payload, dict) else {"ok": False}
                merged["ok"] = False
                merged["online"] = False
                merged["synthesis_ok"] = False
                merged.setdefault("error", f"engine HTTP {status}")
                return _json_response(status if status >= 400 else 502, merged)
            merged = _pick_engine_status(payload)
            merged["ok"] = True
            merged["online"] = True
            # 合成状态与播放状态分开取：合成失败不影响「引擎在线」这个结论
            synth_status, synth_payload = _engine_request("/api/synthesis/status", "GET", timeout=3)
            if synth_status == 200:
                merged["synthesis_ok"] = True
                merged.update(_pick_synth_status(synth_payload))
            else:
                merged["synthesis_ok"] = False
                merged.update({
                    "state": "", "message": "", "reason": "",
                    "stems_done": 0, "stems_total": 0,
                    "cooldown_remaining_sec": 0.0, "pending": False,
                    "error": str((synth_payload or {}).get("error") or f"synth HTTP {synth_status}"),
                })
            return _json_response(200, merged)
        if path in ("/engine/start", "/engine/stop"):
            if method != "POST":
                return _http_response(405, "Method Not Allowed",
                                      b'{"ok":false,"error":"POST required"}',
                                      "application/json; charset=utf-8",
                                      {"Allow": "POST"})
            target = "/api/rack/start" if path.endswith("start") else "/api/rack/stop"
            status, payload = _engine_request(target, "POST", timeout=12)
            return _json_response(status, payload)

        if path in ("/", "/index.html"):
            return _http_response(302, "Found", b"", extra={"Location": "/mobile"})
        if path in ("/mobile", "/mobile.html"):
            try:
                body = MOBILE_TEMPLATE.read_bytes()
            except OSError:
                return _http_response(404, "Not Found", "mobile.html 不存在".encode("utf-8"))
            return _http_response(200, "OK", body, "text/html; charset=utf-8")
        if path == "/motifs":
            body = json.dumps(store.snapshot(), ensure_ascii=False, indent=2).encode("utf-8")
            return _http_response(200, "OK", body, "application/json; charset=utf-8")
        if path == "/health":
            body = json.dumps({
                "ok": True,
                "service": "jazzamb-motif",
                "protocol": PROTOCOL_VERSION,
                "schema": SCHEMA_VERSION,
                "ssl": bool(getattr(store, "ssl_enabled", False)),
                "clients": len(CLIENTS),
                "melody_notes": len(store.melody_notes),
                "rhythm_hits": len(store.rhythm_events),
                "uptime_sec": round(time.time() - store._started_epoch, 1)
                if hasattr(store, "_started_epoch") else 0,
                "motif_file": str(store.path),
            }, ensure_ascii=False).encode("utf-8")
            return _http_response(200, "OK", body, "application/json; charset=utf-8")
        if path == "/favicon.ico":
            return _http_response(204, "No Content", b"", "image/x-icon")
        return _http_response(404, "Not Found", f"未知路径: {path}".encode("utf-8"))

    return process_request


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------
async def handler(ws: ServerConnection, store: MotifStore) -> None:
    CLIENTS.add(ws)
    store.stats["clients"] = len(CLIENTS)
    store.version += 1
    remote = getattr(ws, "remote_address", None)
    LOG.info("客户端连接: %s（当前 %d）", remote, len(CLIENTS))
    try:
        await ws.send(json.dumps({
            "type": "hello",
            "server": "jazzamb-motif",
            "version": PROTOCOL_VERSION,
            "schema": SCHEMA_VERSION,
            "motif_url": "/motifs",
            "stats": dict(store.stats),
        }, ensure_ascii=False))
        async for raw in ws:
            if isinstance(raw, (bytes, bytearray)):
                raw = raw.decode("utf-8", "replace")
            try:
                msg = json.loads(raw)
            except ValueError as exc:
                await ws.send(json.dumps({"type": "error", "message": "JSON 解析失败",
                                          "detail": str(exc)}, ensure_ascii=False))
                continue
            reply = store.handle(msg, client_key=id(ws))
            if reply:
                await ws.send(json.dumps(reply, ensure_ascii=False))
    except ConnectionClosed:
        pass
    except Exception as exc:  # pragma: no cover - 单客户端异常不影响服务
        LOG.warning("客户端处理异常: %s", exc)
    finally:
        CLIENTS.discard(ws)
        store.drop_motion_client(id(ws))
        store.stats["clients"] = len(CLIENTS)
        store.version += 1
        store._flush_active(short=True)
        LOG.info("客户端断开: %s（剩余 %d）", remote, len(CLIENTS))


async def writer_loop(store: MotifStore) -> None:
    """0.2 秒防抖写盘。"""
    while True:
        await asyncio.sleep(0.2)
        try:
            if store.dirty:
                store.write_now()
        except Exception as exc:
            LOG.error("写盘失败: %s", exc)


async def broadcast_loop(store: MotifStore) -> None:
    """状态广播（≤ 5 Hz），页面用它更新「服务端回执」与统计。"""
    last_version = -1
    while True:
        await asyncio.sleep(0.25)
        if store.version == last_version:
            continue
        last_version = store.version
        if not CLIENTS:
            continue
        payload = json.dumps({
            "type": "state",
            "stats": dict(store.stats, clients=len(CLIENTS)),
            "melody_notes": len(store.melody_notes),
            "rhythm_hits": len(store.rhythm_events),
            "input_mode": store.input_mode,
            "committed_at": store.data.get("committed_at"),
            "commit": dict(store.commit_ack),
            "motion": dict(store.motion),
            "updated_at": store.data.get("updated_at"),
        }, ensure_ascii=False)
        # 并发广播；单个客户端失败不影响其他客户端
        await asyncio.gather(*(_safe_send(ws, payload) for ws in list(CLIENTS)))


async def _safe_send(ws: ServerConnection, payload: str) -> None:
    try:
        await ws.send(payload)
    except Exception:
        pass


async def stale_loop(store: MotifStore) -> None:
    """4 秒未收到 note_off 的挂音自动收尾。"""
    while True:
        await asyncio.sleep(0.5)
        try:
            store.flush_stale(4000)
        except Exception as exc:
            LOG.warning("flush_stale 失败: %s", exc)


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------
def local_ip() -> str:
    """取本机局域网 IP（用于打印手机访问地址）。"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        finally:
            sock.close()
    except OSError:
        return "127.0.0.1"


def generate_self_signed_cert(cert_path: Path, key_path: Path, ip: str) -> None:
    """生成带 localhost/127.0.0.1/本机 IP SAN 的自签证书（需要 cryptography）。"""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "JazzAmbient Motif (self-signed)"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "JazzAmbient"),
    ])
    alt_names = [x509.DNSName("localhost")]
    for value in ("127.0.0.1", ip):
        try:
            alt_names.append(x509.IPAddress(ipaddress.ip_address(value)))
        except ValueError:
            pass
    now = datetime.now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(alt_names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    key_path.write_bytes(key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    ))
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    LOG.info("已生成自签证书: %s（手机首次访问需在浏览器里选择继续/信任）", cert_path)


def build_ssl_context(args: argparse.Namespace) -> ssl_module.SSLContext:
    """为 --ssl 模式准备证书与 TLS 上下文。"""
    cert_arg = str(getattr(args, "ssl_cert", "") or "")
    key_arg = str(getattr(args, "ssl_key", "") or "")
    cert_path = Path(cert_arg).expanduser() if cert_arg else DEFAULT_SSL_CERT
    key_path = Path(key_arg).expanduser() if key_arg else DEFAULT_SSL_KEY
    if cert_arg and not key_arg:
        key_path = cert_path.with_name(cert_path.stem + "-key.pem")
    if not cert_path.exists() or not key_path.exists():
        try:
            generate_self_signed_cert(cert_path, key_path, local_ip())
        except ImportError as exc:  # pragma: no cover - 环境缺 cryptography
            raise SystemExit(
                "启用 --ssl 需要 cryptography 生成自签证书，或用 --ssl-cert/--ssl-key 指定已有证书。"
            ) from exc
    context = ssl_module.SSLContext(ssl_module.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl_module.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert_path), str(key_path))
    return context


async def run(args: argparse.Namespace) -> None:
    store = MotifStore(Path(args.motif_file))
    store._started_epoch = time.time()
    ip = local_ip()
    ssl_context = build_ssl_context(args) if getattr(args, "ssl", False) else None
    store.ssl_enabled = bool(ssl_context)
    scheme = "https" if ssl_context else "http"
    ws_scheme = "wss" if ssl_context else "ws"
    LOG.info("=" * 62)
    LOG.info("JazzAmbient 动机输入服务 v%s", PROTOCOL_VERSION)
    LOG.info("WebSocket : %s://%s:%d", ws_scheme, args.host if args.host != "0.0.0.0" else ip, args.port)
    LOG.info("手机页面  : %s://%s:%d/mobile", scheme, ip, args.port)
    LOG.info("只读接口  : %s://127.0.0.1:%d/motifs", scheme, args.port)
    LOG.info("数据文件  : %s", store.path)
    if ssl_context:
        LOG.info("HTTPS     : 已启用（自签证书，手机首次访问需点「继续访问」）")
    LOG.info("引擎代理  : %s/api/rack/start|stop, /api/status", ENGINE_BASE)
    LOG.info("=" * 62)

    install_http_post_support()
    async with serve(
        lambda ws: handler(ws, store),
        args.host,
        args.port,
        process_request=make_process_request(store),
        ping_interval=20,
        ping_timeout=20,
        max_size=1024 * 1024,
        compression=None,
        ssl=ssl_context,
    ):
        tasks = [
            asyncio.create_task(writer_loop(store)),
            asyncio.create_task(broadcast_loop(store)),
            asyncio.create_task(stale_loop(store)),
        ]
        try:
            await asyncio.Future()  # 一直运行，直到 Ctrl+C
        finally:
            for task in tasks:
                task.cancel()
            store.write_now()
            LOG.info("服务已停止，最终动机已写盘: %s", store.path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="JazzAmbient 动机输入服务")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址（默认 0.0.0.0）")
    parser.add_argument("--port", type=int, default=5401, help="监听端口（默认 5401）")
    parser.add_argument("--motif-file", default=str(DEFAULT_MOTIF_FILE),
                        help="动机 JSON 输出路径")
    parser.add_argument("--ssl", action="store_true",
                        help="启用 HTTPS/WSS（自签证书；手机传感器需要安全上下文）")
    parser.add_argument("--ssl-cert", default="",
                        help=f"证书 PEM 路径（默认 {DEFAULT_SSL_CERT}，不存在则自动生成）")
    parser.add_argument("--ssl-key", default="",
                        help=f"私钥 PEM 路径（默认 {DEFAULT_SSL_KEY}，不存在则自动生成）")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    # 普通 HTTP GET（/mobile、/motifs）会被 websockets 记成 “connection rejected”，
    # 这里压到 WARNING，避免日志刷屏；WebSocket 握手错误仍会显示。
    logging.getLogger("websockets.server").setLevel(logging.WARNING)
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\n[motif] 已中断")


if __name__ == "__main__":
    main()
