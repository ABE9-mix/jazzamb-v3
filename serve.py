# -*- coding: utf-8 -*-
"""JazzAmbient v5 WebUI：多通道机架（StemRack）+ 整曲结构（ArrangementPlan）+ 指挥（Conductor）。

播放：整曲 72 小节一次性预渲染成 5 条 stem 时间线 → StemRack 混音 → sounddevice 输出。
WebUI：/api/status 返回 rack 通道状态 + arrangement 结构 + 当前小节/段落。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sys
import threading
from typing import Callable, Optional, Union
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from collections import deque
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
# ---- [seamless] 版本化播放：旧版继续演，新版就绪后在小节线原子切换 ----
from jazzamb.core.continuous_player import ContinuousPlayback, PlaybackVersion
from jazzamb.output.spectrum import SpectrumTap
# ---- [rebuild-gate] 重建策略：结构签名 / 表情签名 / 冷却 + 去抖闸门 ----
from jazzamb.core.rebuild_policy import (
    RebuildGate,
    expressive_delta as _expressive_delta,
    expressive_signature,
    structural_diff,
    structural_signature,
)
# ---- [P1-cache-wire] stem 磁盘缓存：二次启动免重跑整曲生成 ----
from jazzamb.core.stem_cache import (
    StemCache,
    code_version,
    default_model_name,
    key_for_plan,
    motif_digest_soft,
    stem_seed_for,
)
from jazzamb.engine.arrangement import build_arrangement, ArrangementGenerator

#: stem 渲染目录。可用 JAZZAMB_STEM_DIR 覆盖 —— 起第二个实例做端到端验证时
#: 指向临时目录，避免覆盖正在播放的实例所用的 WAV。
OUT = Path(os.environ.get("JAZZAMB_STEM_DIR", str(ROOT / "data" / "segments" / "stems")))

#: 生成后端：transformer（完整版，需 446MB 模型）/ rag（体验版，纯规则，秒级启动）
BACKEND = os.environ.get("JAZZAMB_BACKEND", "transformer").strip().lower()
if BACKEND not in ("transformer", "rag"):
    BACKEND = "transformer"
OUT.mkdir(parents=True, exist_ok=True)

SR = 44100
#: 每个版本的尾音余量：最后一小节的余响不被硬切在 72 小节线上，
#: 回绕 / 换版时由 ContinuousPlayback 用 5ms 等功率交叉融掉。
TAIL_SEC = 1.8

#: [P1-cache-wire] stem 磁盘缓存实例：root=data/cache/stems，LRU 保留 20 版。
#: key 覆盖 style/bpm/bars/四个表情参数/swing/seed/模型名/代码指纹/动机摘要，
#: 任一变化都算新版本 —— 所以 P0-2 改了 arrangement.py 之后首次必定未命中。
STEM_CACHE = StemCache()
#: 读缓存总开关。``--no-cache`` 只关「读」，生成结果照旧写回（排查生成逻辑时用）。
STEM_CACHE_ENABLED = True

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


def _audio_motif_available() -> bool:
    """音频哼唱识别是否可用：audio_motif 模块存在且 basic-pitch 依赖可探测。"""
    try:
        import importlib.util
        if importlib.util.find_spec("jazzamb.engine.audio_motif") is None:
            return False
        from jazzamb.engine.audio_motif import basic_pitch_available
        return bool(basic_pitch_available())
    except Exception:
        return False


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
    if input_mode not in ("melody", "rhythm", "sensor", "audio"):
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
        "audio_available": _audio_motif_available(),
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
    """把「手机遥控器」的代理接口注册到主 WebUI 的 Flask app。"""
    from flask import jsonify as _json
    from flask import request as _request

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

    # ---- 音频哼唱 → 动机：POST /api/motif/from-audio（multipart 上传 / JSON path）----
    # 上传存 data/audio_uploads/uav_<uuid8>.<ext>（uuid 命名，中文/超长原名无影响）。
    AUDIO_UPLOAD_DIR = ROOT / "data" / "audio_uploads"
    AUDIO_EXTS = (".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aiff", ".aif")
    AUDIO_MAX_BYTES = 20 * 1024 * 1024

    def _audio_ext_ok(name: str) -> str:
        ext = Path(str(name or "")).suffix.lower()
        return ext if ext in AUDIO_EXTS else ""

    @webapp.app.post("/api/motif/from-audio")
    def _api_motif_from_audio():
        """音频 → 音符 → 5401 MotifStore（整条 melody_notes 替换）。

        两种输入：
          a) multipart 上传：字段名 ``audio``（player UI 主路径），可选 form bpm；
          b) JSON：``{"path": "...", "bpm": 112}``（本地测试；只允许 workspace 下路径）。
        """
        try:
            # ---- bpm：form 或 JSON，默认 112，clamp 40..220 ----
            payload = _request.get_json(silent=True)
            if not isinstance(payload, dict):
                payload = {}
            raw_bpm = None
            try:
                raw_bpm = _request.form.get("bpm")
            except Exception:
                raw_bpm = None
            if raw_bpm is None or str(raw_bpm).strip() == "":
                raw_bpm = payload.get("bpm")
            try:
                bpm = int(round(float(raw_bpm)))
            except (TypeError, ValueError):
                bpm = 112
            bpm = max(40, min(220, bpm))

            # ---- 20MB 上限：先看 Content-Length，避免 Flask 直接抛 413 HTML ----
            try:
                if _request.content_length and int(_request.content_length) > AUDIO_MAX_BYTES:
                    return _json(ok=False, error="音频文件过大（上限 20MB）"), 400
            except (TypeError, ValueError):
                pass

            saved_path = None
            upload = _request.files.get("audio") if _request.files else None
            if upload is not None and str(getattr(upload, "filename", "") or "") != "":
                # 主路径：multipart 上传（player UI 用）
                ext = _audio_ext_ok(upload.filename)
                if not ext:
                    suffix = Path(str(upload.filename)).suffix or "(无扩展名)"
                    return _json(ok=False, error=f"不支持的音频格式: {suffix}"), 400
                AUDIO_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
                saved_path = AUDIO_UPLOAD_DIR / f"uav_{uuid.uuid4().hex[:8]}{ext}"
                upload.save(str(saved_path))
            elif payload.get("path"):
                # 本地测试路径：只允许 workspace 下已存在的文件
                try:
                    cand = Path(str(payload.get("path"))).expanduser()
                    if not cand.is_absolute():
                        cand = ROOT / cand
                    cand = cand.resolve()
                    if not (cand == ROOT or ROOT in cand.parents):
                        return _json(ok=False, error="path 只允许 workspace 下的文件"), 400
                    if not cand.is_file():
                        return _json(ok=False, error=f"文件不存在: {cand}"), 400
                    if not _audio_ext_ok(cand.name):
                        return _json(ok=False, error=f"不支持的音频格式: {cand.suffix or '(无扩展名)'}"), 400
                except Exception as exc:
                    return _json(ok=False, error=f"path 无效: {type(exc).__name__}: {exc}"), 400
                saved_path = cand
            else:
                return _json(ok=False, error="缺少音频: 请用 multipart 字段 audio 上传，或传 JSON path"), 400

            # ---- 调用 audio_to_melody（basic-pitch）；成功 → WS 发 audio_melody ----
            try:
                from jazzamb.engine.audio_motif import audio_to_melody
            except Exception as exc:
                return _json(ok=False, error=f"音频识别模块不可用: {type(exc).__name__}: {exc}"), 500
            try:
                result = audio_to_melody(str(saved_path), bpm=bpm)
            except Exception as exc:
                return _json(ok=False, error=f"音频识别失败: {type(exc).__name__}: {exc}"), 400
            if not isinstance(result, dict) or not result.get("ok"):
                err = result.get("error") if isinstance(result, dict) else ""
                return _json(ok=False, error=str(err or "音频识别失败")), 400

            melody = result.get("melody") if isinstance(result.get("melody"), dict) else {}
            notes = melody.get("notes") or []
            try:
                _motif_ws_send({"type": "audio_melody", "notes": notes})
            except Exception as exc:
                return _json(ok=False, error=f"motif_server 不可用: {type(exc).__name__}: {exc}"), 503

            n = int(melody.get("note_count") or len(notes) or 0)
            return _json(
                ok=True,
                note_count=n,
                pitch_sequence=list(melody.get("pitch_sequence") or []),
                intervals=list(melody.get("intervals") or []),
                contour=str(melody.get("contour") or "wave"),
                bars=int(melody.get("bars") or 0),
                bpm=int(bpm),
                message=f"已听出 {n} 个音",
            )
        except Exception as exc:
            return _json(ok=False, error=f"{type(exc).__name__}: {exc}"), 500


def params_from_state(state) -> MusicalParams:
    mood = getattr(state, "mood", None)
    if mood is not None:
        try:
            from jazzamb.mood.mapper import MoodMapper
            p = MoodMapper().map(mood)
            p.bars_per_segment = 4
        except Exception:
            p = None
        if p is not None:
            return apply_guardrails_to_params(p, state=state, mood=mood)
    p = dict(state.params or {})
    raw = MusicalParams(style=p.get("style", "jp_club_jazz"), bpm=int(p.get("bpm", 112)),
                        swing=float(p.get("swing", 0.0)), density=float(p.get("density", 0.5)),
                        airiness=float(p.get("airiness", 0.55)), warmth=float(p.get("warmth", 0.6)),
                        tension=float(p.get("tension", 0.3)), bars_per_segment=4)
    # 兜底分支同样过护栏：非法组合（us_swing + 80BPM + swing 0.72）不允许进生成层
    return apply_guardrails_to_params(raw, state=state, mood=mood)


# =========================================================================== #
# [P0-1] 爵士护栏 + 场景预设接线
# ---------------------------------------------------------------------------
# 历史上 `jazzamb/mood/guardrails.py` 与 `jazzamb/mood/scenarios.py` 只在
# scripts/ 里被引用，运行时从未接上：参数可以非法（us_swing + 80 BPM +
# swing 0.72），场景预设在 WebUI 上点了也不生效。这里把两者都接到
# `params_from_state()` —— 它是「MoodState → 生成层参数」的唯一入口，
# 整曲构建（main / rebuild_whole_track）与目标参数展示都从这里取。
#
# 场景预设的传递路径（不新增前端）：WebUI 的 5 个场景按钮（晨/日/黄昏/夜/
# 空房）走 POST /api/simulator {preset} → web/app.py 写入 state.mood 的
# time_of_day / occupancy → 本文件按这两个字段反推场景名，喂给护栏的
# context["scenario"]，并可用于 --scenario 直接指定预设。
# =========================================================================== #
#: time_of_day → 场景预设名（与 jazzamb.mood.scenarios.SCENARIOS 同名）
SCENARIO_BY_TIME_OF_DAY = {
    "morning": "morning_light",        # 晨
    "day": "gathering_lively",         # 日
    "evening": "evening_dining",       # 黄昏
    "night": "late_night_unwinding",   # 夜
}
#: 空房（occupancy=False）→ 雨天专注：低干扰背景乐
SCENARIO_EMPTY_ROOM = "rainy_focus"
#: WebUI 场景按钮 preset → 场景预设名（--scenario 也接受 preset 名）
SCENARIO_BY_PRESET = {
    "morning": "morning_light",
    "day": "gathering_lively",
    "evening": "evening_dining",
    "night": "late_night_unwinding",
    "empty": SCENARIO_EMPTY_ROOM,
}

_GUARD_LOCK = threading.Lock()
#: 护栏运行态：上一次**生效**（已用于生成整曲）的 bpm，以及日志去重键
_GUARD_STATE = {"previous_bpm": None, "log_key": None, "applied": 0, "adjusted": 0}
#: 最近的护栏修正记录（供 /api/status 与验收脚本读取）
_GUARD_LAST: dict = {"scenario": "", "adjustments": [], "before": {}, "after": {}}
#: --scenario 指定的场景预设（None 表示跟随 WebUI 的 time_of_day / occupancy）
_SCENARIO_OVERRIDE = {"name": None}


def scenario_for_mood(mood) -> str:
    """从 MoodState 反推场景预设名（空房 → 雨天专注，时段 → 四个时段预设）。"""
    if _SCENARIO_OVERRIDE["name"]:
        return str(_SCENARIO_OVERRIDE["name"])
    if mood is None:
        return SCENARIO_BY_TIME_OF_DAY["day"]
    try:
        if not bool(getattr(mood, "occupancy", True)):
            return SCENARIO_EMPTY_ROOM
    except Exception:
        pass
    tod = str(getattr(mood, "time_of_day", "day") or "day").strip().lower()
    return SCENARIO_BY_TIME_OF_DAY.get(tod, SCENARIO_BY_TIME_OF_DAY["day"])


def _set_previous_bpm(bpm) -> None:
    """记录「上一次生效的 bpm」：整曲真正按该 bpm 构建完才写入。"""
    try:
        value = int(round(float(bpm)))
    except (TypeError, ValueError):
        return
    if value <= 0:
        return
    with _GUARD_LOCK:
        _GUARD_STATE["previous_bpm"] = value


def previous_bpm() -> Optional[int]:
    with _GUARD_LOCK:
        return _GUARD_STATE["previous_bpm"]


def _fmt_num(value) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def format_adjustments(adjustments) -> str:
    """``[bpm:80->115, swing:0.72->0.55]`` —— 与验收要求的日志格式一致。"""
    parts = [f"{a.get('field')}:{_fmt_num(a.get('before'))}->{_fmt_num(a.get('after'))}"
             for a in adjustments or []]
    return "[" + ", ".join(parts) + "]"


def _log_guardrails(adjustments, scenario: str) -> None:
    """打印护栏修正日志；同一组修正只打印一次（params_from_state 会被高频调用）。"""
    key = tuple((a.get("field"), _fmt_num(a.get("before")), _fmt_num(a.get("after")))
                for a in adjustments or [])
    with _GUARD_LOCK:
        if key == _GUARD_STATE["log_key"]:
            return
        _GUARD_STATE["log_key"] = key
    body = format_adjustments(adjustments) if adjustments else "[无修正]"
    print(f"[serve] guardrails: {body} scenario={scenario}", flush=True)


def _ctx_from_state(state, mood, prev_bpm: Optional[int]) -> dict:
    """护栏上下文：场景名 + 上一次生效的 bpm（BPM 单次步进约束用）。"""
    ctx = {"scenario": scenario_for_mood(mood), "source": "serve.params_from_state"}
    bpm_ref = prev_bpm if prev_bpm is not None else previous_bpm()
    try:
        bpm_ref = int(bpm_ref)
    except (TypeError, ValueError):
        bpm_ref = 0
    if bpm_ref > 0:
        ctx["previous_bpm"] = bpm_ref
    return ctx


def apply_guardrails_to_params(params: MusicalParams, state=None, mood=None,
                               prev_bpm: Optional[int] = None,
                               log: bool = True,
                               update_state: bool = False) -> MusicalParams:
    """把候选参数过一遍爵士护栏，返回清洗后的 MusicalParams（修正写日志）。

    ``update_state=False``（默认）时不动 ``_GUARD_STATE``：护栏是幂等的，
    高频调用（0.5s 一次的 ParamWatcher / 状态轮询）不会把 previous_bpm 拖着走。
    """
    try:
        from jazzamb.mood.guardrails import apply_jazz_guardrails
    except Exception as exc:      # 护栏模块缺失时不拖垮服务，但留下证据
        print(f"[serve] guardrails 不可用（{type(exc).__name__}: {exc}），参数直通", flush=True)
        return params
    ctx = _ctx_from_state(state, mood, prev_bpm)
    try:
        result = apply_jazz_guardrails(params, ctx)
    except Exception as exc:      # 护栏内部异常不拖垮服务，但留下证据
        print(f"[serve] guardrails 执行失败（{type(exc).__name__}: {exc}），参数直通", flush=True)
        return params
    with _GUARD_LOCK:
        _GUARD_STATE["applied"] += 1
        if result.adjustments:
            _GUARD_STATE["adjusted"] += 1
        _GUARD_LAST.update(scenario=ctx["scenario"],
                           adjustments=[dict(a) for a in result.adjustments],
                           before={"bpm": _fmt_num(params.bpm), "swing": _fmt_num(params.swing)},
                           after={"bpm": _fmt_num(result.params.bpm),
                                  "swing": _fmt_num(result.params.swing)})
    if log:
        _log_guardrails(result.adjustments, ctx["scenario"])
    if update_state:
        _set_previous_bpm(result.params.bpm)
    return result.params


def guardrail_status() -> dict:
    """护栏运行态快照（/api/status / 验收脚本用）。"""
    with _GUARD_LOCK:
        return dict(scenario=_GUARD_LAST.get("scenario", ""),
                    adjustments=list(_GUARD_LAST.get("adjustments") or []),
                    before=dict(_GUARD_LAST.get("before") or {}),
                    after=dict(_GUARD_LAST.get("after") or {}),
                    applied=int(_GUARD_STATE["applied"]),
                    adjusted=int(_GUARD_STATE["adjusted"]),
                    previous_bpm=_GUARD_STATE["previous_bpm"])


# =========================================================================== #
# [rebuild-gate] 整曲重建的放行策略 + 合成状态上报
# ---------------------------------------------------------------------------
# 本区块由 Agent-Rebuild-Gate 维护，与「播放连续性」逻辑解耦：
#   * 结构签名 = (style, bpm)  → 变了才值得整曲重建；
#   * 表情签名 = (density, airiness, warmth, tension) → 只影响下一段生成；
#   * motion / 姿态传感器 / 环境遥测 **不得** 进入重建触发链路。
# 历史问题：旧签名把六个字段混在一起，motion 每变 0.01 就整曲重建（3-4 分钟），
# 播放被重置，曲目在 40 小节附近中断重来。
# =========================================================================== #
#: 全局闸门：150s 冷却 / 3s 去抖 / 表情大跳阈值 0.25（单进程只有一个）
GATE = RebuildGate(cooldown_sec=150.0, debounce_sec=3.0, expressive_delta=0.25)

#: 签名基线：正在播放（已构建）的结构 + 表情参考值
_SIG_LOCK = threading.Lock()
_SIG = {"built_struct": None, "built_expr": None}

#: 合成状态机（/api/synthesis/status 的数据源）
_synthesis_lock = threading.RLock()
_synthesis_state = {
    "state": "warming",        # warming | rebuilding | ready | paused
    "reason": "",
    "started_at": 0.0,         # epoch 秒：本次重建开始的墙钟时间
    "last_ready_at": 0.0,      # epoch 秒：最近一次「就绪」
    "stems_total": 0,
    "stems_done": 0,
    "error": "",
    "playing_version": 0,
    # ---- 动机素材来源（P5）：committed 快照 / live 回退 / none ----
    "motif_source": "",        # committed | live | none
    "motif_empty": False,      # 已确认但素材为空 → 引擎用默认编曲
    "motif_summary": {},       # melody_notes / rhythm_hits / committed_at
}

_SYNTH_MESSAGES = {
    "warming": "乐手入座中 · 正在准备第一首",
    "rebuilding": "乐队准备中 · 正在编排和声与节奏",
    "ready": "就绪 · 乐队正在演奏",
    "paused": "已暂停 · 乐队在后台待命",
}

#: stem 渲染进度（batch_generate 的并行任务里累加）
_STEM_LOCK = threading.Lock()
_stem_progress = {"done": 0, "total": 0}

#: 最近的闸门决策（放行 / 跳过），供状态 API 与排查使用
_REBUILD_LOG: "deque" = deque(maxlen=20)


def _log_decision(kind: str, reason: str) -> None:
    """记录并打印一条闸门决策：``[serve] 重建放行: ...`` / ``[serve] 重建跳过: ...``。"""
    _REBUILD_LOG.append(dict(kind=kind, reason=str(reason), at=time.time()))
    print(f"[serve] {kind}: {reason}", flush=True)


# ---- 动机素材来源（P5 素材消费语义）---------------------------------------- #
def _describe_motif_source() -> dict:
    """重建前解析「这一版会消费哪份素材」。

    统一走 ``motif_bank.motif_consumption()``：有 ``committed`` 快照就用快照，
    没有就回退 live（向后兼容旧 current.json）。motif_bank 不可用时按「无素材」
    处理，绝不因此中断重建。
    """
    try:
        from jazzamb.engine.motif_bank import motif_consumption
        return dict(motif_consumption())
    except Exception as exc:                      # 读取失败不影响整曲重建
        print(f"[serve] 动机来源解析失败: {type(exc).__name__}: {exc}", flush=True)
        return dict(source="none", has_committed=False, committed_at="",
                    melody_notes=0, rhythm_hits=0, empty=True,
                    melody_usable=False, rhythm_usable=False)


def _apply_motif_source(info: dict) -> dict:
    """打印「用快照 / 回退 live / 空动机」日志，并写进合成状态供 status API 使用。"""
    source = str(info.get("source") or "none")
    if source == "committed":
        print("[serve] 动机来源: committed快照", flush=True)
    elif source == "live":
        print("[serve] 动机来源: live(未确认)", flush=True)
    else:
        print("[serve] 动机来源: none(current.json 不可用或为空)", flush=True)
    committed_at = str(info.get("committed_at") or "")
    empty = bool(info.get("empty"))
    if empty and committed_at:
        # 用户按过 ✓，但快照里没有任何可消费素材：引擎会静默回退默认编曲。
        # 必须显式说明，否则「编曲怎么变回去了」无从解释。
        print("[serve] 已确认动机为空 → 使用默认编曲", flush=True)
    _synth_update(
        motif_source=source,
        motif_empty=bool(empty and committed_at),
        motif_summary=dict(source=source,
                           melody_notes=int(info.get("melody_notes") or 0),
                           rhythm_hits=int(info.get("rhythm_hits") or 0),
                           committed_at=committed_at,
                           empty=empty),
    )
    return info


def _synth_update(**kwargs) -> None:
    """线程安全地更新合成状态。"""
    with _synthesis_lock:
        _synthesis_state.update(kwargs)


def _synth_snapshot() -> dict:
    with _synthesis_lock:
        return dict(_synthesis_state)


def _synth_begin(reason: str, stems_total: int = 0) -> None:
    """重建开始：state=rebuilding，记录开始时间与原因（旧曲继续播）。"""
    _synth_update(state="rebuilding", reason=str(reason or ""),
                  started_at=time.time(), stems_total=int(stems_total),
                  stems_done=0, error="")
    _stem_progress_reset(stems_total)


def _synth_ready(message_reason: str = "") -> None:
    """重建完成：state=ready。"""
    _synth_update(state="ready", last_ready_at=time.time(),
                  reason=message_reason or _synth_snapshot().get("reason", ""),
                  error="")


def _synth_fail(error: str) -> None:
    """重建失败：旧曲继续播，状态回到 ready 并带上错误。"""
    _synth_update(state="ready", last_ready_at=time.time(), error=str(error or ""))


def _stem_progress_reset(total: int = 0) -> None:
    with _STEM_LOCK:
        _stem_progress["done"] = 0
        _stem_progress["total"] = max(0, int(total))


def _stem_progress_tick() -> None:
    with _STEM_LOCK:
        _stem_progress["done"] += 1


def _stem_progress_state() -> dict:
    with _STEM_LOCK:
        return dict(_stem_progress)


def _stem_progress_fill(total: int) -> None:
    """把 stem 进度直接推到满（缓存命中时用）。

    进度条是按「渲染完几个 stem」推进的，命中时一个都没渲染；不补这一步，
    UI 会永远停在 0/23，合成状态看起来像卡死。
    """
    total = max(0, int(total or 0))
    _stem_progress_reset(total)
    for _ in range(total):
        _stem_progress_tick()
    _synth_update(stems_total=total, stems_done=total)


def _stem_cache_brief() -> dict:
    """启动日志用的一行缓存摘要：条目数 / 占用 / 开关 / 代码指纹 / 模型 / 动机。"""
    brief = dict(enabled=bool(STEM_CACHE_ENABLED),
                 code_version=code_version(),
                 model=default_model_name(),
                 motif=(motif_digest_soft()[:12] or "-"))
    try:
        stats = STEM_CACHE.stats()
        brief.update(root=stats["root"],
                     entries=f"{stats['entries']}/{stats['max_entries']}",
                     total_mb=stats["total_mb"],
                     oldest=stats["oldest"],
                     newest=stats["newest"],
                     hit_rate=stats["hit_rate"])
    except Exception as exc:                      # 统计失败不影响启动
        brief.update(root=str(getattr(STEM_CACHE, "root", "?")),
                     error=f"{type(exc).__name__}: {exc}")
    return brief


def _synth_wall_to_iso(value: float) -> Optional[str]:
    """epoch 秒 → 本地 ISO8601 字符串（0 表示还没有发生过）。"""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(value))


def _neutral_mood(mood):
    """剥离环境遥测：occupancy / lux / time_of_day 只影响音色氛围，不该改写结构。"""
    try:
        from dataclasses import replace
        return replace(mood, occupancy=True, lux=500.0, time_of_day="day")
    except Exception:
        return mood


def intent_params_from_state(state) -> MusicalParams:
    """只用于「结构签名」判定的参数（motion / 传感器无法进入重建链路）。

    与 :func:`params_from_state` 的唯一区别：环境遥测（occupancy / lux /
    time_of_day）被中和，因此空调、灯光、有人没人都不会改 bpm、也就不会触发
    整曲重建。映射器每次新建（无 EMA 状态）——「稳定性」由 RebuildGate 的
    3s 去抖 + 150s 冷却负责，这里要的是「用户此刻真正要什么」的即时值。
    """
    mood = getattr(state, "mood", None)
    if mood is None:
        return params_from_state(state)
    try:
        from jazzamb.mood.mapper import MoodMapper
        params = MoodMapper().map(_neutral_mood(mood))
        params.bars_per_segment = 4
    except Exception:
        return params_from_state(state)
    # 结构签名同样要用「护栏后」的目标 bpm：否则护栏把 us_swing 从 80 拉到 115，
    # 而签名记的是 80，每次轮询都会被判成「结构变了」→ 无意义的重建。
    # 这里不传 previous_bpm、不写运行态：本函数只描述「用户此刻真正要什么」。
    return apply_guardrails_to_params(params, prev_bpm=-1, log=False,
                                      state=state, mood=mood)


def synthesis_status_payload(runtime) -> dict:
    """组装 ``GET /api/synthesis/status`` 的响应体。

    状态语义：``warming`` 首次构建中 / ``rebuilding`` 重建中（旧曲继续播）/
    ``ready`` 就绪 / ``paused`` 播放已暂停。
    """
    now_wall = time.time()
    now_mono = time.monotonic()
    st = _synth_snapshot()
    stem_state = _stem_progress_state()

    with runtime.lock:
        plan = runtime.plan
        playing = bool(runtime.player.running)
        stems_total = len(getattr(plan, "stems_needed", []) or [])
        params_now = dict(style=str(getattr(plan, "style", "")),
                          bpm=int(getattr(plan.params, "bpm", 0)))
        playback = runtime.playback
        pos = playback.position() if playback is not None else dict(
            bar=0, version_id=0, wall_clock_sec=0.0, pending_version=0)
        pb = playback.status() if playback is not None else dict(
            pending_version=0, switch_count=0, last_switch={})
        # 「正在发声」的版本与小节只从播放器取：重建期间旧版继续演，
        # 换版那一刻才递增 —— 不靠生成线程的计数器（那会在生成完就跳）。
        playing_version = int(pos.get("version_id") or 0) or int(runtime.generation)
        pending_version = int(pb.get("pending_version") or 0)
        bar = int(pos.get("bar") or 0)
        wall_clock = float(pos.get("wall_clock_sec") or 0.0)
        last_switch = dict(pb.get("last_switch") or {})

    state = str(st.get("state") or "warming")
    if state == "rebuilding":
        display = "rebuilding"
    elif state == "warming":
        display = "warming"
    elif not playing:
        display = "paused"
    else:
        display = "ready"

    if display == "rebuilding":
        stems_done = int(stem_state.get("done", 0))
        stems_total = int(stem_state.get("total", stems_total) or stems_total)
        elapsed = max(0.0, now_wall - float(st.get("started_at") or now_wall))
        target_version = pending_version or (playing_version + 1)
        started_at = _synth_wall_to_iso(st.get("started_at"))
    else:
        # ready / paused：进度按「已构建的整曲」显示；warming：还没有整曲
        stems_done = int(stems_total) if stems_total else int(stem_state.get("done", 0))
        elapsed = 0.0
        target_version = playing_version
        started_at = None

    gate_status = GATE.status(now=now_mono)
    reason = str(st.get("reason") or gate_status.get("last_reason") or "")
    # [P5] 已确认动机为空：引擎用的是默认编曲，reason 里必须点出来，
    # 否则 UI 只能显示「就绪」，听感差异无从解释。
    motif_empty = bool(st.get("motif_empty"))
    if motif_empty and "motif_empty" not in reason:
        reason = f"{reason} | motif_empty" if reason else "motif_empty"

    payload = dict(
        state=display,
        reason=reason,
        started_at=started_at,
        elapsed_sec=round(elapsed, 1),
        last_ready_at=_synth_wall_to_iso(st.get("last_ready_at")),
        cooldown_remaining_sec=round(float(gate_status.get("cooldown_remaining_sec", 0.0)), 1),
        pending=bool(gate_status.get("pending")),
        version=int(target_version),
        stems_total=int(stems_total),
        stems_done=int(stems_done),
        params=params_now,
        message=_SYNTH_MESSAGES.get(display, ""),
        # 重建期间旧曲继续播：playing_version 是「正在发声」的那一版
        playing_version=int(playing_version),
        current_bar=int(bar),
        # 自会话开始的真实播放时长，只增不减 —— 换版前后连续，UI 判「没断」用它
        wall_clock_sec=round(wall_clock, 3),
        pending_version=int(pending_version),
        last_switch=last_switch,
        crossfade_ms=float(pb.get("crossfade_ms") or 0.0),
        pending_expressive=bool(_pending_expressive_flag()),
        last_skip_reason=str(gate_status.get("last_skip_reason") or ""),
        error=str(st.get("error") or ""),
        rebuild_count=int(gate_status.get("rebuild_count", 0)),
        skip_count=int(gate_status.get("skip_count", 0)),
        recent_decisions=list(_REBUILD_LOG)[-5:],
        # [P5] 动机素材来源：committed 快照 / live 回退 / none + 是否空动机
        motif_source=str(st.get("motif_source") or ""),
        motif_empty=motif_empty,
        motif_summary=dict(st.get("motif_summary") or {}),
    )
    return payload


def _pending_expressive_flag() -> bool:
    """表情参数是否与正在播放的那一版有差异（下一段生成时生效，不需要重建）。"""
    with _SIG_LOCK:
        ref = _SIG.get("built_expr")
    if ref is None:
        return False
    try:
        import web.app as _webapp
        current = expressive_signature(params_from_state(_webapp.state))
    except Exception:
        return False
    return _expressive_delta(ref, current) >= 0.02


def register_synthesis_routes(webapp, runtime) -> None:
    """注册 ``GET /api/synthesis/status``（供 WebUI 轮询合成状态）。"""
    from flask import jsonify as _json

    @webapp.app.get("/api/synthesis/status")
    def _api_synthesis_status():
        try:
            return _json(synthesis_status_payload(runtime))
        except Exception as exc:
            return _json(ok=False, state="ready", message="状态读取失败",
                         error=f"{type(exc).__name__}: {exc}"), 500


def _mark_built_signature(params: MusicalParams,
                          intent_params: Optional[MusicalParams] = None) -> None:
    """记录「正在播放的这一版」的结构/表情基线。

    结构基线优先用 ``intent_params``（已中和环境遥测）：否则传感器把真实 bpm
    从 110 拉到 105 后，基线会记成 105，等环境恢复又变成「结构变了」，
    白白多跑一次 3 分钟的重建。
    """
    struct = structural_signature(intent_params if intent_params is not None else params)
    with _SIG_LOCK:
        _SIG["built_struct"] = struct
        _SIG["built_expr"] = expressive_signature(params)


def _built_signature() -> dict:
    with _SIG_LOCK:
        return dict(_SIG)


def plan_nominal_samples(plan, sr: int = SR, beats_per_bar: int = 4) -> int:
    """整曲**净长度**（不含尾音）的采样数 —— 播放器的循环回绕判据。

    回绕必须用这个数而不是数组长度：数组尾部多了 TAIL_SEC 的余响，
    拿 ``len(audio)`` 判循环就会晚 1.8s 才回首（旧版 40 小节附近中断的同类问题）。
    """
    spb = 60.0 / max(1.0, float(plan.params.bpm))
    return int(round(int(plan.total_bars) * beats_per_bar * spb * sr))


def assemble_full_tracks(plan, stems_by_section, sr=SR, tail_sec: float = TAIL_SEC):
    """把各 section 的 stem 按小节偏移拼成整曲时间线（每角色一条）。

    长度 = 净长度 + ``tail_sec``：最后一小节最后一个音的余响留在数组尾部，
    不会再被 72 小节线硬切（截断到正好 total_bars 时那是个爆音）。
    """
    spb = 60.0 / plan.params.bpm
    nominal = plan_nominal_samples(plan, sr)
    total = nominal + int(round(max(0.0, float(tail_sec)) * sr))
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

    音频只有一个来源：``playback``（ContinuousPlayback）。重建时新版本先进
    ``pending``，等播放器真的在小节线换版后，才由调度线程把 plan / cond /
    timbre_map / rack.channels 挂上来（见 ``RackPlayer._adopt``）。所以
    ``/api/status`` 里的 plan 永远等于听众正在听的那一版，不会出现
    「新 plan + 旧音频」的半旧半新状态。
    """

    def __init__(self, plan, rack: StemRack, cond: Conductor, player: "RackPlayer",
                 timbre_map=None, playback: Optional[ContinuousPlayback] = None):
        self.lock = threading.RLock()
        self.plan = plan
        self.rack = rack
        self.cond = cond
        self.player = player
        self.timbre_map = dict(timbre_map or {})
        self.generation = 1
        # ---- 版本化播放 ----
        self.playback = playback
        #: 已生成但还没到小节线换版的版本：{version_id, plan, cond, channels, timbre_map}
        self.pending: Optional[dict] = None
        #: 版本号自增序号（每次重建 +1，保证换版记录唯一）
        self.version_seq = 1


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

        # [P1-2] 每轮重置段落复用缓存（素材按段缓存，不同轮不能串）
        try:
            self.reset_reuse_cache()
        except AttributeError:
            pass
        # [P0-2] 每轮清干净来源标记，重新统计
        self._last_full.clear()
        self.stem_sources.clear()
        self.stem_details.clear()
        self.full_sample_count = 0
        orch = TimbreOrchestrator(seed=self.seed)
        timbres = orch.assign_all(self.plan.style, self.plan.params.warmth,
                                  self.plan.params.airiness, 0.5)
        jobs = []
        for sec in self.plan.sections:
            for role in sec.active_roles:
                # 事件生成在主线程串行执行，确保 self.rng 顺序稳定
                jobs.append((sec, role, self._events_for(sec, role)))
        # [rebuild-gate] 状态上报：stems_total / stems_done 供 /api/synthesis/status 使用
        _stem_progress_reset(len(jobs))

        def _render(job):
            sec, role, events = job
            t0 = time.time()
            name = f"sec{sec.index:02d}_{sec.stage}_{role}"
            out_path = str(OUT / (name + ".wav"))
            # [P1-2] 走 _timbre_for：复用段可带 change_timbre 变换
            try:
                _tb = self._timbre_for(sec, role, timbres)
            except AttributeError:
                _tb = timbres.get(role)
            info = render_stem(role, events, sec.bars, self.plan.params.bpm, out_path,
                               timbre=_tb)
            # 空事件段（例如 us_swing 的 pad）也会返回 path=None；仍保留编排器
            # 为该角色选定的音色名，避免 /api/status 的 rack.timbre 变成空串。
            if not info.get("timbre_name") and _tb:
                info["timbre_name"] = _tb.name
            info.update(section=sec.index, stage=sec.stage, bars=sec.bars,
                        source=self.stem_sources.get((sec.index, role), "rag"),
                        gen_ms=int((time.time() - t0) * 1000))
            _stem_progress_tick()   # [rebuild-gate] 每渲染完一个 stem 上报进度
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
                  f"source={info.get('source', 'rag'):<11} "
                  f"render={info.get('gen_ms', 0)}ms wav={info.get('seconds', 0)}s")
        # [P0-2] 声部来源统计：transformer 占比 / 实际采样次数（每段一次，不额外推理）
        summary = self.source_summary()
        print(f"[serve] voice_sources: transformer {summary['transformer']}/{summary['total']} "
              f"({summary['ratio'] * 100:.1f}%) rag={summary['rag']} "
              f"generate_full 调用={summary['full_sample_count']} 段={len(self.plan.sections)}",
              flush=True)
        return results


def _group_stems(stems):
    """stem 列表 → (按段分组, 角色→音色名)。缓存命中与现场生成共用这套整理逻辑。"""
    by_sec = {}
    for s in stems:
        by_sec.setdefault(s["section"], {})[s["role"]] = s
    timbre_map = {}
    for s in stems:
        if s.get("timbre_name"):
            timbre_map.setdefault(s["role"], s["timbre_name"])
    return by_sec, timbre_map


def _build_stems(plan):
    """按 plan 取 stems，返回 (stems, by_section, timbre_map)。

    [P1-cache-wire] 先按「全部生成输入」算 key 查磁盘缓存：

    * **命中** → 直接读盘复用上次渲染好的产物。manifest 里的 ``path`` 已由
      :meth:`StemCache.get` 改写为缓存目录内的绝对路径，可以直接喂给
      ``assemble_full_tracks()``；命中时把 stem 进度补到满，UI 不会停在 0/23。
    * **未命中** → 用稳定 seed 现场生成，成功后整体原子写回缓存。
      写缓存失败**只打日志**，绝不影响这一版播放。

    seed 必须稳定：``ParallelArrangementGenerator(seed=None)`` 每次进程启动都重新
    从 OS 熵取种，key 每次都变，缓存永远不命中。所以 key 与生成器用同一个
    ``stem_seed_for(plan.params)``。
    """
    params = plan.params
    #: 稳定 seed：同一组参数 → 同一 seed → 同一 key → 同一批产物
    seed = stem_seed_for(params)
    #: 自动并入 swing / 代码指纹 / 模型名 / 用户动机摘要（动机变了必须换 key）
    key = key_for_plan(STEM_CACHE, plan, seed=seed)

    if STEM_CACHE_ENABLED:
        try:
            t_get = time.perf_counter()
            hit = STEM_CACHE.get(key)
            get_ms = (time.perf_counter() - t_get) * 1000.0
        except Exception as exc:
            # 缓存读坏了绝不能挡住播放：按未命中继续生成
            hit, get_ms = None, 0.0
            print(f"[serve] stem 缓存读取失败（忽略，按未命中处理）: "
                  f"{type(exc).__name__}: {exc}", flush=True)

        if hit:
            stems = list(hit["stems"])
            _stem_progress_fill(len(stems))
            by_sec, timbre_map = _group_stems(stems)
            print(f"[serve] stem 缓存命中 {key}（{len(stems)} 个 stem，"
                  f"读盘 {get_ms:.1f}ms / cache.get {STEM_CACHE.last_get_ms:.2f}ms，"
                  f"目录 {hit['dir']}）", flush=True)
            return stems, by_sec, timbre_map

        print(f"[serve] stem 缓存未命中 {key} → 生成中"
              f"（查表 {get_ms:.1f}ms style={plan.style} bpm={params.bpm} "
              f"seed={seed} sections={len(plan.sections)}）", flush=True)
    else:
        print(f"[serve] stem 缓存读取已关闭（--no-cache），本次仍会写回 {key}", flush=True)

    t_gen = time.perf_counter()
    gen = ParallelArrangementGenerator(plan, seed=seed, backend=BACKEND)
    stems = gen.batch_generate()
    gen_sec = time.perf_counter() - t_gen

    # ---- 写回缓存：任何异常都只打日志（写失败 = 下次还是未命中，不影响播放）----
    wrote = "→ 已写入"
    try:
        folder = STEM_CACHE.put(key, stems, dict(
            style=str(plan.style),
            bpm=float(params.bpm),
            bars=int(plan.total_bars),
            seed=int(seed),
            generated_sec=round(gen_sec, 2),
            source="serve._build_stems",
        ))
        wrote = f"→ 已写入 {folder.name}"
    except Exception as exc:
        wrote = f"→ 写回失败（不影响播放）{type(exc).__name__}: {exc}"
        print(f"[serve] stem 缓存写入失败（不影响播放）: {type(exc).__name__}: {exc}",
              flush=True)
    print(f"[serve] stem 缓存未命中 {key} 生成 {gen_sec:.1f}s {wrote}", flush=True)

    by_sec, timbre_map = _group_stems(stems)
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
                previous = self.last_digest
                # 先推进基线再回调：回调里即便抛异常/耗时长，也不会让同一变化被重复触发。
                self.last_digest = d
                if previous is not None and d != previous:
                    print(f"[serve] 动机变化 -> 重建整曲 (digest {previous} -> {d})", flush=True)
                    self.on_change()
            except Exception as e:
                print(f"[serve] MotifWatcher 错误: {type(e).__name__}: {e}", flush=True)
            self._stop_event.wait(self.interval)

    def stop(self) -> None:
        self._stop_event.set()


def rebuild_whole_track(runtime: ServeRuntime, params: MusicalParams, reason: str = "") -> dict:
    """按新参数生成整曲，交给播放器在小节线换版。

    续播策略（版本化播放）：生成期间旧版本一直演，**播放位置完全不重置**；
    新版本 stage 进 pending 并 commit 一个「下一小节线换版」的意图，
    到线时由 ContinuousPlayback 内部做 5ms 等功率交叉，旧版尾音自然融进新版头部。
    换版之后 plan / cond / timbre_map / rack.channels 才切过去（RackPlayer._adopt），
    所以 /api/status 报的段落永远和耳朵听到的一致。

    ``reason`` 只用于状态上报（/api/synthesis/status 的 reason 字段）。
    """
    t0 = time.time()
    # [rebuild-gate] 状态机：重建期间旧曲继续播，state=rebuilding
    _synth_begin(reason)
    print(f"[serve] 重建开始: reason={reason or '-'} style={params.style} bpm={params.bpm}", flush=True)
    # [P5] 先报「这一版消费哪份动机素材」：committed 快照 / live 回退 / 空动机
    _apply_motif_source(_describe_motif_source())

    plan = build_arrangement(params.style, params, 72)
    # [P0-1] 这一版真的按 params.bpm 构建了：记为「上一次生效的 bpm」，
    # 下一次护栏的 BPM 单次步进约束以它为基准。
    _set_previous_bpm(plan.params.bpm)
    _synth_update(stems_total=len(getattr(plan, "stems_needed", []) or []))
    stems, by_sec, timbre_map = _build_stems(plan)
    tracks = assemble_full_tracks(plan, by_sec)

    nominal = plan_nominal_samples(plan, SR)

    # 新机架只当「混音台 + /api/status 的通道视图」用；音频由下面的版本提供。
    new_rack = StemRack()
    for role, audio in tracks.items():
        new_rack.load(role, audio, gain=1.0)
    new_cond = Conductor(plan, new_rack, plan.params.bpm)

    # 旧实现：按「当前小节 + 小节内比例」算 offset_samples 再改 ch.pos —— 那正是
    # 听众听到跳回/中断的来源。现在换版点由 bar_offsets 决定，这一整段计算删掉。
    playback = runtime.playback
    prev = playback.status()
    prev_vid = int(prev.get("active_version") or 0)
    prev_bar = int(playback.position().get("bar") or 0)

    # 先把 pending 挂上，再 stage/commit：换版只可能由 commit 触发，
    # 因此调度线程看到 version_id 变化时，pending 一定已经就位。
    with runtime.lock:
        runtime.version_seq = int(getattr(runtime, "version_seq", 1) or 1) + 1
        vid = int(runtime.version_seq)
        runtime.pending = dict(version_id=vid, plan=plan, cond=new_cond,
                               channels=new_rack.channels,
                               timbre_map=dict(timbre_map))

    version = PlaybackVersion.from_tracks(
        vid, tracks, plan.params.bpm, plan.total_bars,
        params=dict(style=plan.style, bpm=plan.params.bpm, reason=reason or ""),
        sr=SR, tail_sec=TAIL_SEC, nominal_samples=nominal,
        label=f"rebuild:{reason or '-'}")
    staged = playback.stage(version)
    committed = playback.commit_at_next_bar()
    if not (staged and committed):
        with runtime.lock:
            if runtime.pending and int(runtime.pending.get("version_id", 0)) == vid:
                runtime.pending = None
        print(f"[serve] v{vid} 未能排入换版（staged={staged} commit={committed}）"
              f"→ 继续播 v{prev_vid}", flush=True)

    pos_after = playback.position()
    print(f"[serve] 版本 v{vid} 就绪: style={plan.style} bpm={plan.params.bpm} "
          f"stems={len(stems)} 用时={time.time() - t0:.1f}s；"
          f"v{prev_vid} 继续演（bar {pos_after.get('bar')}），"
          f"到下一个 {4.0 * 60.0 / max(1.0, float(plan.params.bpm)):.2f}s 小节线换版",
          flush=True)
    # [rebuild-gate] 记录基线 + 状态回到 ready（版本已生成，等待小节线接管）
    try:
        _intent_after = _read_intent_params()
    except Exception:
        _intent_after = None
    _mark_built_signature(params, _intent_after)
    _synth_update(stems_done=len(stems))
    _synth_ready(reason)
    return dict(style=plan.style, bpm=plan.params.bpm, stems=len(stems),
                version=vid, pending=bool(staged and committed),
                bar=pos_after.get("bar"), prev_version=prev_vid,
                prev_bar=prev_bar, elapsed=round(time.time() - t0, 2))


# =========================================================================== #
# [rebuild-gate] 闸门评估 / 重建触发 / 补评估线程
# 所有「要不要整曲重建」的判断都只走 evaluate_rebuild() 一个入口。
# =========================================================================== #
def _read_current_params() -> MusicalParams:
    """当前真实参数（用于实际生成）。"""
    import web.app as _webapp
    with _webapp.state.lock:
        return params_from_state(_webapp.state)


def _read_intent_params() -> MusicalParams:
    """只用于结构签名判定：环境遥测被中和，motion / 传感器不参与。"""
    import web.app as _webapp
    with _webapp.state.lock:
        return intent_params_from_state(_webapp.state)


def _run_rebuild(runtime: ServeRuntime, reason: str, source: str = "param") -> bool:
    """闸门已放行 → 真正启动整曲重建（带状态机与冷却记账）。"""
    params = _read_current_params()
    GATE.mark_begin(reason)
    print(f"[serve] 重建开始(来源={source}): {reason}", flush=True)
    ok = True
    try:
        rebuild_whole_track(runtime, params, reason=reason)
    except Exception:
        ok = False
        import traceback as _tb
        _synth_fail(_tb.format_exc(limit=3))
        raise
    finally:
        GATE.mark_end(ok=ok)
    return ok


#: 跳过日志去重：冷却期间每 0.5s 都会评估一次，同样的原因只打印一次
_LAST_SKIP_LOG = {"reason": ""}
#: 去重时要把「剩余 88s / 去抖中 1.5/3.0s」这类随时间变化的片段抹掉
_LOG_VARYING = re.compile(r"(剩余\s*\d+s|去抖中\s*[\d.]+/[\d.]+s)")


def _log_key(reason: str) -> str:
    return _LOG_VARYING.sub("", str(reason)).strip()


def evaluate_rebuild(runtime: ServeRuntime, structural_detail: str, delta: float,
                     motif: Union[bool, str] = False, source: str = "param") -> bool:
    """唯一入口：把一个「变化」交给闸门，放行则重建。

    返回 ``True`` 表示本次真的启动了重建（供 ParamWatcher 计数）。
    日志约定（WebUI / 日志排查都靠这两行）：
    ``[serve] 重建放行: motif_changed (冷却已过)``
    ``[serve] 重建跳过: expressive_only delta=0.03``
    """
    ok, reason = GATE.should_rebuild(structural_detail, delta, motif, now=time.monotonic())
    if not ok:
        key = _log_key(reason)
        if key != _LAST_SKIP_LOG["reason"]:
            _log_decision("重建跳过", reason)
            _LAST_SKIP_LOG["reason"] = key
        return False
    _LAST_SKIP_LOG["reason"] = ""
    _log_decision("重建放行", reason)
    return _run_rebuild(runtime, reason, source=source)


def make_param_change_handler(runtime: ServeRuntime):
    """构造 ParamWatcher 的 on_change 回调（模块级工厂，便于离线联调/测试）。

    ParamWatcher 回调只交给 RebuildGate 判定，不再「一变就重建整曲」。
    """
    def _on_params_change(new_params, old_sig, new_sig, change=None):
        built = _built_signature()
        intent_struct = structural_signature(_read_intent_params())
        detail = (structural_diff(built["built_struct"], intent_struct)
                  if built["built_struct"] else getattr(change, "structural_detail", ""))
        delta = getattr(change, "expressive_delta", 0.0) if change is not None else 0.0
        return evaluate_rebuild(runtime, detail, delta, False, source="param")

    return _on_params_change


def make_pump_tick(runtime: ServeRuntime):
    """构造 GatePump 的补评估回调：参数静止时让去抖/冷却到期的请求落地。"""
    def _pump_tick():
        # 「用户确认动机」是明确意图，没有结构差异可参考：只要它还在排队，
        # 就持续用 motif 身份去问闸门（冷却结束即补跑），不能被签名没变吞掉。
        gate_state = GATE.status()
        if gate_state.get("pending") and str(gate_state.get("pending_kind")) == "motif":
            # 一次性消费：先把排队标记清掉再问闸门。
            # 否则重建完成后该标记仍在，每 0.5s 重问一次 → 冷却一到就无限重建。
            pending_reason = gate_state.get("pending_reason") or "motif_changed"
            GATE.clear_pending()
            return evaluate_rebuild(runtime, "", 0.0, pending_reason, source="pump")
        built = _built_signature()
        detail = ""
        if built["built_struct"]:
            detail = structural_diff(built["built_struct"],
                                     structural_signature(_read_intent_params()))
        delta = 0.0
        if built["built_expr"]:
            delta = _expressive_delta(built["built_expr"],
                                      expressive_signature(_read_current_params()))
        if not detail and delta < 0.02:
            GATE.clear_pending()
            return False
        return evaluate_rebuild(runtime, detail, delta, False, source="pump")

    return _pump_tick


def make_motif_handler(runtime: ServeRuntime):
    """构造 MotifWatcher 回调：用户按 ✓ 确认动机＝明确意图，不受去抖限制，但仍受冷却。"""
    def _on_motif_change():
        return evaluate_rebuild(runtime, "", 0.0, "用户确认动机(committed_at)", source="motif")

    return _on_motif_change


class GatePump(threading.Thread):
    """补评估线程：每 interval 秒检查一次闸门是否还有未结清的触发。

    没有它，「参数变化一次后就静止」的场景永远等不到去抖到期／冷却结束：
    ParamWatcher 只在签名变化时回调，之后不会再叫醒闸门。
    """

    def __init__(self, evaluate: Callable[[], Any], interval: float = 0.5,
                 name: str = "jazzamb-gate-pump"):
        super().__init__(daemon=True, name=name)
        self.evaluate = evaluate
        self.interval = max(0.1, float(interval))
        self._stop_event = threading.Event()

    def run(self) -> None:
        while not self._stop_event.wait(self.interval):
            try:
                if GATE.needs_attention:
                    self.evaluate()
            except Exception as exc:
                print(f"[serve] GatePump 错误: {type(exc).__name__}: {exc}", flush=True)

    def stop(self) -> None:
        self._stop_event.set()


class RackPlayer:
    """声音输出 + 小节调度（播放位置/换版由 ContinuousPlayback 负责）。

    分工：
      * ``ContinuousPlayback`` —— 播哪个版本的音频（换版 / 循环 / 尾音 / 位置）；
      * ``Conductor``          —— 当前版本内各通道的 gain / mute / spotlight（按小节）；
      * 本类                    —— 按实时速率驱动 ``playback.mix()``，并在 bar 变化时
                                  调 ``cond.on_bar()``；两者共用 ``position()['bar']``
                                  这一个 bar 源，不会各算一套。

    音频回调里只做「取一块」，不做任何调度/阻塞操作。
    """

    def __init__(self, playback: ContinuousPlayback, cond: Conductor, bpm: float,
                 sr: int = SR, null_output: bool = False,
                 runtime: Optional["ServeRuntime"] = None):
        self.playback = playback
        self.cond = cond
        self.bpm = float(bpm)
        self.sr = int(sr)
        self.null_output = bool(null_output)
        self.runtime = runtime
        # 实时频谱（供 UI 用；回调里只 memcpy，FFT 在独立线程）
        self.spectrum = SpectrumTap(samplerate=self.sr)
        self.stream = None
        self.running = False
        self.bar = 0
        self.beat = 0.0
        self.mode = "idle"
        self._threads = []
        self._stop_event = threading.Event()
        self._last_bar = 0
        self._last_version = 0
        self._null_frames = 1024

    # ---------------- 音频回调：只取块 ----------------
    def _callback(self, outdata, frames, t, status):
        outdata[:] = self.playback.mix(frames)
        try:
            self.spectrum.push(outdata[:, 0])
        except Exception:
            pass

    # ---------------- 无声卡：等速空泵，行为与声卡一致 ----------------
    def _null_loop(self):
        frames = self._null_frames
        block_sec = frames / float(self.sr)
        nxt = time.perf_counter()
        while not self._stop_event.is_set():
            block = self.playback.mix(frames)
            try:
                self.spectrum.push(block[:, 0])
            except Exception:
                pass
            nxt += block_sec
            dt = nxt - time.perf_counter()
            if dt > 0:
                self._stop_event.wait(dt)
            else:                      # 落后太多就不追了，按当前时刻重新对齐
                nxt = time.perf_counter()

    # ---------------- 逐小节调度：50ms 轮询，不在回调里做 ----------------
    def _sched_loop(self):
        while not self._stop_event.is_set():
            try:
                self._tick_once()
            except Exception as exc:      # 调度线程不能死
                print(f"[serve] 小节调度错误: {type(exc).__name__}: {exc}", flush=True)
            self._stop_event.wait(0.05)

    def _tick_once(self):
        pos = self.playback.position()
        bar = int(pos.get("bar") or 0)
        vid = int(pos.get("version_id") or 0)
        self.beat = float(pos.get("beat") or 0.0)

        # 换版了 → 先把这一版对应的 plan/cond/timbre 挂上，再按新 bar 调度
        if vid != self._last_version:
            self._last_version = vid
            self._adopt(vid)

        if bar and bar != self._last_bar:
            self._last_bar = bar
            self.bar = bar
            try:
                self.cond.on_bar(bar)
            except Exception as exc:
                print(f"[serve] on_bar({bar}) 失败: {type(exc).__name__}: {exc}", flush=True)
        # Condutor 刚写的 gain/mute（或用户从 /api/rack/channel 改的）交给播放器
        self._push_channel_state()

    def _adopt(self, vid: int) -> None:
        """换版已经发生：把 pending 里的 plan / cond / timbre / 通道挂到 runtime。"""
        rt = self.runtime
        if rt is None or vid <= 0:
            return
        adopted = None
        with rt.lock:
            pend = rt.pending
            if pend and int(pend.get("version_id", 0)) == vid:
                old_channels = rt.rack.channels
                new_channels = pend["channels"]
                # 用户手动调过的 gain/mute 跟着机架走，换版不该把它们重置
                for role, ch in new_channels.items():
                    old = old_channels.get(role)
                    if old is not None:
                        ch.gain = float(old.gain)
                        ch.mute = bool(old.mute)
                rt.rack.channels = new_channels
                rt.plan = pend["plan"]
                rt.cond = pend["cond"]
                rt.cond.rack = rt.rack
                self.cond = rt.cond
                self.bpm = float(self.cond.bpm)
                rt.timbre_map = dict(pend.get("timbre_map") or {})
                rt.generation = int(vid)
                rt.pending = None
                adopted = pend
        if adopted is not None:
            print(f"[serve] 播放已切到 v{vid}（plan/cond/timbre 同步挂载，"
                  f"bar {4.0 * 60.0 / max(1.0, float(adopted['plan'].params.bpm)):.2f}s/小节）",
                  flush=True)

    def _push_channel_state(self) -> None:
        rt = self.runtime
        if rt is None:
            return
        with rt.lock:
            chans = rt.rack.channels
            gains = {r: float(c.gain) for r, c in chans.items()}
            mutes = {r: bool(c.mute) for r, c in chans.items()}
        self.playback.set_channel_state(gains, mutes)

    # ---------------- 生命周期 ----------------
    def start(self):
        if self.running:
            return
        self.running = True
        self._stop_event.clear()
        self._last_bar = 0
        self._last_version = 0
        try:
            self.spectrum.start()
        except Exception:
            pass
        # 首次启动：把已 stage 的版本提交（没有旧版 → 立刻起播）
        try:
            self.playback.commit_at_next_bar()
        except Exception:
            pass

        if not self.null_output:
            try:
                self.stream = sd.OutputStream(samplerate=self.sr, channels=2, dtype="float32",
                                              blocksize=self._null_frames,
                                              callback=self._callback, latency="low")
                self.stream.start()
                self.mode = "sounddevice"
            except Exception as exc:      # 没声卡/被占用 → 退化成空泵，界面不中断
                print(f"[serve] 声卡打开失败（{type(exc).__name__}: {exc}），改用空泵推进",
                      flush=True)
                self.stream = None
        if self.stream is None:
            self.mode = "null"
            self._threads = [threading.Thread(target=self._null_loop, daemon=True,
                                              name="jazzamb-null-sink")]
        else:
            self._threads = []
        self._threads.append(threading.Thread(target=self._sched_loop, daemon=True,
                                              name="jazzamb-bar-sched"))
        for t in self._threads:
            t.start()

    def stop(self):
        self.running = False
        self._stop_event.set()
        try:
            self.spectrum.silence()   # 不杀线程：让它自己衰减到基线
        except Exception:
            pass
        try:
            if self.stream:
                self.stream.stop()
                self.stream.close()
        except Exception:
            pass
        self.stream = None
        for t in self._threads:
            try:
                t.join(timeout=1.0)
            except Exception:
                pass
        self._threads = []


def build_payload(runtime: ServeRuntime):
    with runtime.lock:
        rack = runtime.rack
        cond = runtime.cond
        plan = runtime.plan
        timbre_map = runtime.timbre_map
        running = runtime.player.running
        playback = runtime.playback
        pos = playback.position() if playback is not None else dict(
            bar=0, beat=0.0, pos_sec=0.0, version_id=0, wall_clock_sec=0.0, loop=0,
            nominal_sec=0.0, total_bars=0, bpm=0.0)
        pb = playback.status() if playback is not None else dict(
            switch_count=0, last_switch={}, pending_version=0, error_count=0,
            crossfade_ms=0.0, active_version=0)
        st = rack.status()
        # 版本化播放：整曲只有一条流、一个游标，所有通道共享同一个位置
        for role in st:
            st[role]["pos_sec"] = round(float(pos.get("pos_sec") or 0.0), 2)
        if timbre_map:
            for role in st:
                st[role]["timbre"] = timbre_map.get(role, "")
        logs = cond.log[-1] if cond.log else dict(bar=0, section=0, stage="intro", active=[], spotlight=None)
        empty = dict(name="-", loaded=False, meta={}, pos_sec=0, duration=0, gain=0)
        arrangement = plan.summary()
        arrangement.update(bpm=plan.params.bpm, swing=round(float(plan.params.swing), 3))
        # [P0-1] 场景预设 + 护栏状态一并上报（WebUI 无需改动即可看到当前场景/修正）
        arrangement.update(scenario=guardrail_status().get("scenario", ""))

        # bar 的唯一来源：播放位置（不靠 sleep 累加，也不会在换版时漂移）
        _bar_now = int(pos.get("bar") or logs.get("bar") or 0)
        playback_info = dict(
            version_id=int(pos.get("version_id") or 0),
            pending_version=int(pb.get("pending_version") or 0),
            bar=_bar_now,
            beat=round(float(pos.get("beat") or 0.0), 3),
            pos_sec=round(float(pos.get("pos_sec") or 0.0), 3),
            nominal_sec=round(float(pos.get("nominal_sec") or 0.0), 3),
            # UI 判「没断」用：自会话开始的真实播放时长，只增不减
            wall_clock_sec=round(float(pos.get("wall_clock_sec") or 0.0), 3),
            loop=int(pos.get("loop") or 0),
            total_bars=int(pos.get("total_bars") or plan.total_bars),
            switch_count=int(pb.get("switch_count") or 0),
            last_switch=dict(pb.get("last_switch") or {}),
            crossfade_ms=float(pb.get("crossfade_ms") or 0.0),
            errors=int(pb.get("error_count") or 0),
            mode=getattr(runtime.player, "mode", "idle"),
        )

        # ---- 当前真正生效的参数：来自正在发声的 ArrangementPlan + 当前 section ----
        try:
            _cur_bar = max(1, min(int(_bar_now or 1), int(plan.total_bars)))
            _sec = plan.section_at(_cur_bar)
        except Exception:
            _cur_bar = 1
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
            current_bar=_bar_now, current_section=logs["section"],
            current_stage=logs["stage"], active_roles=logs["active"], spotlight=logs["spotlight"],
            # ---- 版本化播放的实时位置（UI 判「没断」用它）----
            current_beat=playback_info["beat"],
            pos_sec=playback_info["pos_sec"],
            wall_clock_sec=playback_info["wall_clock_sec"],
            playback=playback_info,
            active_params=active_params,
            target_params=target_params,
            guardrails=guardrail_status(),
            engine=dict(mode="stem_rack", connected=True, import_ok=True,
                        raw=dict(bar=_bar_now, total_bars=plan.total_bars), error=None),
        )


def _apply_scenario_preset(state, name: str) -> Optional[str]:
    """把场景预设写进 ``state.mood``（等价于 WebUI 点一次场景按钮）。

    ``--scenario`` 用它把进程钉在某个预设上：preset 名（morning/day/evening/
    night/empty）与场景 ID（morning_light 等）都接受。
    """
    from jazzamb.mood.scenarios import SCENARIOS
    raw = str(name or "").strip().lower()
    key = SCENARIO_BY_PRESET.get(raw, raw)
    if key not in SCENARIOS:
        print(f"[serve] 未知场景 '{name}'；可用场景: {sorted(SCENARIOS)}，"
              f"可用按钮: {sorted(SCENARIO_BY_PRESET)}", flush=True)
        return None
    preset = SCENARIOS[key]
    _SCENARIO_OVERRIDE["name"] = key
    try:
        with state.lock:
            state.mood.style = preset.style
            state.mood.mood = preset.mood
            for field_name in ("energy", "airiness", "warmth", "tension"):
                setattr(state.mood, field_name, float(getattr(preset, field_name)))
            low_light = key in ("evening_dining", "late_night_unwinding")
            state.mood.lux = 80.0 if low_light else 320.0
            state.mood.color_temp_kelvin = 2800.0 if low_light else 4600.0
            state.mood.occupancy = True
            state.mood.time_of_day = ("evening" if key == "evening_dining"
                                      else "night" if key == "late_night_unwinding"
                                      else "morning" if key == "morning_light" else "day")
            try:      # 让 web 层立刻按预设重算目标参数
                state.target_params = state._compute_target_params()
                state.params = dict(state.target_params)
            except Exception:
                pass
    except Exception as exc:
        print(f"[serve] 场景预设写入失败（{type(exc).__name__}: {exc}）", flush=True)
        return None
    print(f"[serve] 场景预设: {key}（{preset.label}）style={preset.style} "
          f"energy={preset.energy:.2f} airiness={preset.airiness:.2f} "
          f"warmth={preset.warmth:.2f} tension={preset.tension:.2f}", flush=True)
    return key


def main():
    global STEM_CACHE_ENABLED
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5400)
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--no-cache", action="store_true",
                    help="[P1-cache-wire] 不读 stem 磁盘缓存（生成结果仍然写回）")
    ap.add_argument("--scenario", default=None,
                    help="场景预设：morning/day/evening/night/empty 或 "
                         "morning_light/gathering_lively/evening_dining/"
                         "late_night_unwinding/rainy_focus（不填则跟随 WebUI 场景按钮）")
    args = ap.parse_args()

    # ---- [P1-cache-wire] 缓存开关：--no-cache 只关读，仍写回 ----
    STEM_CACHE_ENABLED = not bool(args.no_cache)
    try:
        STEM_CACHE.prune()          # 兜底 LRU（改小 max_entries 后立即生效）
    except Exception as exc:
        print(f"[serve] stem 缓存 prune 失败（忽略）: {type(exc).__name__}: {exc}", flush=True)
    print(f"[serve] stem 缓存: {_stem_cache_brief()}", flush=True)

    import web.app as webapp
    state = webapp.state

    # ---- 手机遥控器：/api/motif/status | commit | clear（代理 5401 motif_server）----
    register_motif_routes(webapp)

    if args.scenario:
        _apply_scenario_preset(state, args.scenario)

    params = params_from_state(state)
    print(f"[serve] 多通道机架启动: {params.style} {params.bpm}BPM "
          f"scenario={scenario_for_mood(getattr(state, 'mood', None))}")

    plan = build_arrangement(params.style, params, 72)
    _set_previous_bpm(plan.params.bpm)     # [P0-1] 基准：这一版真正生效的 bpm
    print(f"[serve] 整曲结构: {len(plan.sections)} 段 / {plan.total_bars} 小节 / {len(plan.stems_needed)} 个 stem")
    stems, by_sec, timbre_map = _build_stems(plan)

    tracks = assemble_full_tracks(plan, by_sec)
    nominal = plan_nominal_samples(plan, SR)
    rack = StemRack()
    for role, audio in tracks.items():
        rack.load(role, audio, gain=1.0)
    cond = Conductor(plan, rack, params.bpm)

    # ---- 版本化播放：v1 = 启动时这一版 ----
    playback = ContinuousPlayback(sr=SR, channels=2, crossfade_ms=5.0, verbose=True)
    playback.stage(PlaybackVersion.from_tracks(
        1, tracks, params.bpm, plan.total_bars,
        params=dict(style=params.style, bpm=params.bpm), sr=SR, tail_sec=TAIL_SEC,
        nominal_samples=nominal, label="startup"))

    player = RackPlayer(playback, cond, params.bpm, sr=SR, null_output=args.no_audio)
    runtime = ServeRuntime(plan, rack, cond, player, timbre_map, playback=playback)
    player.runtime = runtime
    print(f"[serve] 版本化播放就绪: v1 nominal={nominal / SR:.2f}s "
          f"+ 尾音 {TAIL_SEC}s，换版点由 bar_offsets 决定")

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
        # 立刻把这台「混音台」的状态推给正在发声的版本（平时由调度线程 50ms 推一次）
        if runtime.player is not None:
            runtime.player._push_channel_state()
        return _json(ok=True, role=role, gain=runtime.rack.channels[role].gain,
                     mute=runtime.rack.channels[role].mute)

    @webapp.app.get("/api/rack")
    def _api_rack():
        with runtime.lock:
            arrangement = runtime.plan.summary()
            arrangement.update(bpm=runtime.plan.params.bpm,
                               swing=round(float(runtime.plan.params.swing), 3),
                               scenario=guardrail_status().get("scenario", ""))
            rack_status = runtime.rack.status()
            for role in rack_status:
                rack_status[role]["timbre"] = runtime.timbre_map.get(role, "")
            return _json(ok=True, rack=rack_status, arrangement=arrangement,
                         current=build_payload(runtime))

    @webapp.app.get("/api/spectrum")
    def _api_spectrum():
        """实时频谱快照（48 段 + RMS + 可选瀑布历史）。

        参数：
          history=1  附带最近 72 帧（约 2.4s），用于瀑布图
          n=36       历史帧数（默认 72，最大 72）
        """
        try:
            tap = getattr(player, "spectrum", None)
            if tap is None:
                return _json(ok=False, bands=[], rms=0.0, error="no spectrum tap")
            payload = tap.snapshot()
            payload["ok"] = True
            try:
                from flask import request as _rq
                if _rq.args.get("history") in ("1", "true", "yes"):
                    n = max(1, min(72, int(_rq.args.get("n", 72))))
                    payload["history"] = tap.history(n)
            except Exception:
                pass
            return _json(**payload)
        except Exception as exc:
            return _json(ok=False, bands=[], rms=0.0, error=f"{type(exc).__name__}: {exc}")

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

    # ---- /engine/* 别名（手机页面从 5400 打开时也能直接控制，无需跨端口）----
    @webapp.app.get("/engine/status")
    def _engine_status_alias():
        pos = runtime.playback.position() if getattr(runtime, "playback", None) else {}
        ap = dict(getattr(runtime.plan.params, "__dict__", {}) or {})
        return _json(
            running=bool(player.running),
            style=str(ap.get("style") or runtime.plan.style),
            bpm=int(round(float(ap.get("bpm") or 0))),
            bar=int(pos.get("bar") or 0),
            stage=str((runtime.cond.log[-1]["stage"] if runtime.cond.log else "") or ""),
            wall_clock_sec=round(float(pos.get("wall_clock_sec") or 0.0), 2),
        )

    @webapp.app.post("/engine/start")
    def _engine_start_alias():
        if not player.running:
            player.start()
        state.running = True
        return _json(ok=True, running=True)

    @webapp.app.post("/engine/stop")
    def _engine_stop_alias():
        player.stop()
        state.running = False
        return _json(ok=True, running=False)

    # ---- 参数监听：/api/mood 改了 state.mood 后，0.5s 内检测并重建整曲 ----
    def _current_params():
        with state.lock:
            return params_from_state(state)

    # ---- [rebuild-gate] 合成状态 / 闸门接线（与播放连续性无关，改动集中在此）----
    _mark_built_signature(params, intent_params_from_state(state))
    _synth_update(stems_total=len(plan.stems_needed), stems_done=len(plan.stems_needed))
    _synth_ready("startup")
    register_synthesis_routes(webapp, runtime)

    _param_handler = make_param_change_handler(runtime)
    _pump_handler = make_pump_tick(runtime)
    _motif_handler = make_motif_handler(runtime)

    def _on_params_change(new_params, old_sig, new_sig, change):
        """ParamWatcher 回调：只交给 RebuildGate 判定，不再「一变就重建整曲」。"""
        return _param_handler(new_params, old_sig, new_sig, change)

    def _pump_tick():
        """补评估：参数静止时让「去抖到期 / 冷却结束」的请求真正落地。"""
        return _pump_handler()

    def _on_motif_change():
        """用户按 ✓ 确认动机：明确意图，不受去抖限制，但仍受 150s 冷却。"""
        return _motif_handler()

    watcher = ParamWatcher(
        params_provider=_current_params,
        on_change=_on_params_change,
        interval=0.5,
    )
    watcher.start()

    motif_watcher = MotifWatcher(_on_motif_change, interval=1.0)
    motif_watcher.start()

    gate_pump = GatePump(_pump_tick, interval=0.5)
    gate_pump.start()

    # 无论有没有声卡都启动播放：有设备走 sounddevice，没有（--no-audio）走等速空泵。
    # 状态机、换版、位置汇报完全一致，headless 也能验证「重建期间不中断」。
    player.start()
    state.running = True
    print(f"[serve] 播放已启动（{player.mode}）"
          + ("：--no-audio 空泵，按实时速率推进" if args.no_audio else ""))

    print(f"[serve] WebUI -> http://127.0.0.1:{args.port}")
    try:
        webapp.app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
    finally:
        watcher.stop()
        motif_watcher.stop()
        gate_pump.stop()
        player.stop()


if __name__ == "__main__":
    main()
