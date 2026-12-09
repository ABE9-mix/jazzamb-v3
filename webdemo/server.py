# -*- coding: utf-8 -*-
"""Juke 在线试听服务（最小可部署版本）。

与 serve.py 的区别
------------------
``serve.py`` 是"本地实时播放器"：sounddevice 直接推声卡、常驻内存、连续换版。
在线 demo 不需要这些，它只需要一件事：

    POST /api/demo  {style, energy, airiness, warmth, tension}
      → 生成 72 小节 → 混合 → 返回 audio/wav

所以这一个文件就能跑在 2 核 4G 的轻量服务器上（RAG 后端，无需 GPU、无需模型）。

部署
----
    pip install -r webdemo/requirements.txt
    FLUIDSYNTH_EXE=fluidsynth JAZZAMB_SOUNDFONT=/app/soundfonts/GeneralUser-GS.sf2 \
      python webdemo/server.py --port 5500

生产建议：gunicorn -w 1 --threads 4 -b 0.0.0.0:5500 webdemo.server:app
（必须 -w 1：生成过程吃满 CPU，多 worker 会互相抢）
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import struct
import sys
import threading
import time
import wave
from collections import OrderedDict
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
from flask import Flask, Response, jsonify, render_template, request, send_from_directory

ROOT = Path(__file__).resolve().parents[1]
# 在线服务不读本机用户动机，避免演示结果被本地素材污染
os.environ.setdefault("JAZZAMB_MOTIF_FILE", str(Path(__file__).parent / ".no_motif.json"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jazzamb.contracts import MusicalParams  # noqa: E402
from jazzamb.engine.arrangement import build_arrangement, ArrangementGenerator  # noqa: E402
from jazzamb.core.stem_rack import render_stem  # noqa: E402
from jazzamb.output.render import read_wav  # noqa: E402

app = Flask(__name__, template_folder=str(Path(__file__).parent / "templates"),
            static_folder=str(Path(__file__).parent / "static"))

SR = 44100
MAX_CACHE = 24
_cache: "OrderedDict[str, Tuple[bytes, dict]]" = OrderedDict()
_cache_lock = threading.Lock()
_gen_lock = threading.Lock()

STYLES = {
    "jp_club_jazz": "日系俱乐部爵士",
    "us_swing": "美式摇摆",
}


def _params(payload: Dict) -> MusicalParams:
    style = str(payload.get("style") or "jp_club_jazz")
    if style not in STYLES:
        style = "jp_club_jazz"

    def clamp(v, lo=0.0, hi=1.0, default=0.5):
        try:
            return max(lo, min(hi, float(v)))
        except Exception:
            return default

    return MusicalParams(
        style=style,
        bpm=float(payload.get("bpm") or (112 if style == "jp_club_jazz" else 132)),
        swing=0.0,
        density=clamp(payload.get("density"), 0.15, 0.9, 0.45),
        airiness=clamp(payload.get("airiness"), 0.1, 0.9, 0.55),
        warmth=clamp(payload.get("warmth"), 0.1, 0.9, 0.55),
        tension=clamp(payload.get("tension"), 0.1, 0.9, 0.35),
    )


def _key(params: MusicalParams) -> str:
    parts = []
    for k, v in sorted(params.__dict__.items()):
        if isinstance(v, (int, float)):
            parts.append(f"{k}={round(float(v), 3)}")
        else:
            parts.append(f"{k}={v}")
    raw = "|".join(parts)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _assemble(plan, by_section: Dict, tail_sec: float = 1.8) -> Dict[str, np.ndarray]:
    """按小节偏移把各段 stem 拼成整曲时间线（与 serve.assemble_full_tracks 同逻辑）。"""
    from jazzamb.contracts import NoteEvent  # noqa: F401

    spb = 60.0 / plan.params.bpm
    nominal = 0
    for sec in plan.sections:
        nominal = max(nominal, int(round((sec.bar_end) * 4 * spb * SR)))
    total = nominal + int(round(tail_sec * SR))
    roles = ["drums", "bass", "comp", "pad", "lead"]
    tracks = {r: np.zeros((total, 2), dtype=np.float32) for r in roles}
    for sec in plan.sections:
        offset = int(round((sec.bar_start - 1) * 4 * spb * SR))
        for role, stem in by_section.get(sec.index, {}).items():
            path = stem.get("path")
            if not path:
                continue
            audio, _sr = read_wav(path)
            end = min(offset + len(audio), total)
            if end > offset:
                tracks[role][offset:end] += audio[: end - offset]
    return tracks


def _mix_to_wav(plan, by_section: Dict) -> bytes:
    tracks = _assemble(plan, by_section)
    mix = np.zeros_like(next(iter(tracks.values())))
    for audio in tracks.values():
        mix += audio
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 1e-9:
        mix = mix / peak * 0.89
    pcm = np.clip(mix, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _to_mp3(wav_bytes: bytes, bitrate: str = "128k") -> bytes:
    """WAV → MP3（通过 ffmpeg 管道）。失败则抛异常，由调用方回退 WAV。"""
    import shutil
    import subprocess

    exe = os.environ.get("FFMPEG_EXE") or shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg not found")
    proc = subprocess.run(
        [exe, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
         "-codec:a", "libmp3lame", "-b:a", bitrate, "-f", "mp3", "pipe:1"],
        input=wav_bytes, capture_output=True, timeout=120,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(proc.stderr.decode("utf-8", "ignore")[:200])
    return proc.stdout


def generate(params: MusicalParams, bars: int = 72) -> Tuple[bytes, dict]:
    """生成一整曲，返回 (wav bytes, meta)。"""
    t0 = time.time()
    plan = build_arrangement(params.style, params, total_bars=bars)
    tag = _key(params)
    gen = ArrangementGenerator(plan, seed=None, backend="rag")

    from concurrent.futures import ThreadPoolExecutor
    from jazzamb.output.timbre_orchestrator import TimbreOrchestrator

    orch = TimbreOrchestrator(seed=None)
    timbres = orch.assign_all(plan.style, params.warmth, params.airiness, 0.5)
    jobs = []
    for sec in plan.sections:
        for role in sec.active_roles:
            jobs.append((sec, role, gen._events_for(sec, role)))

    out_dir = Path(os.environ.get("JAZZAMB_DEMO_DIR", "/tmp/juke-demo"))
    out_dir.mkdir(parents=True, exist_ok=True)

    def _render(job):
        sec, role, events = job
        name = f"{tag}_{sec.index:02d}_{role}.wav"
        info = render_stem(role, events, sec.bars, params.bpm, str(out_dir / name),
                           timbre=timbres.get(role))
        info["section"] = sec.index
        info["role"] = role
        return info

    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
        stems = list(pool.map(_render, jobs))
    by_section: Dict[int, Dict[str, dict]] = {}
    for s in stems:
        by_section.setdefault(s["section"], {})[s["role"]] = s
    wav = _mix_to_wav(plan, by_section)
    meta = {
        "style": params.style,
        "style_label": STYLES.get(params.style, params.style),
        "bars": bars,
        "bpm": round(float(params.bpm), 1),
        "seconds": round(len(wav) / 4 / SR, 2),
        "stems": len(stems),
        "gen_ms": int((time.time() - t0) * 1000),
    }
    return wav, meta


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify(ok=True, service="juke-demo", styles=list(STYLES.keys()))


@app.get("/api/options")
def options():
    return jsonify(styles=[{"key": k, "label": v} for k, v in STYLES.items()],
                   cache_size=len(_cache))


@app.post("/api/demo")
def demo():
    payload = request.get_json(silent=True) or {}
    params = _params(payload)
    bars = int(payload.get("bars") or 32)
    bars = max(16, min(72, bars))
    fmt_req = (payload.get("format") or "mp3").lower()
    key = f"{_key(params)}|{bars}|{fmt_req}"

    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None:
            _cache.move_to_end(key)
            wav, meta = hit
            return Response(wav, mimetype="audio/wav",
                            headers={"X-Cache": "HIT", "X-Gen-Ms": "0",
                                     "X-Meta": json.dumps(meta, ensure_ascii=True)})

    # 单实例串行生成：4 核以内并发只会互相拖慢
    if not _gen_lock.acquire(timeout=30):
        return jsonify(ok=False, error="busy"), 429
    try:
        wav, meta = generate(params, bars=bars)
        with _cache_lock:
            _cache[key] = (wav, meta)
            while len(_cache) > MAX_CACHE:
                _cache.popitem(last=False)
        body, fmt = wav, "wav"
        if (payload.get("format") or "mp3").lower() != "wav":
            try:
                body = _to_mp3(wav)
                fmt = "mp3"
            except Exception as exc:
                print(f"[demo] MP3 编码失败，回退 WAV: {exc}", flush=True)
        meta["format"] = fmt
        meta["bytes"] = len(body)
        return Response(body, mimetype="audio/mpeg" if fmt == "mp3" else "audio/wav",
                        headers={"X-Cache": "MISS", "X-Gen-Ms": str(meta["gen_ms"]),
                                 "X-Format": fmt,
                                 "X-Meta": json.dumps(meta, ensure_ascii=True)})
    finally:
        _gen_lock.release()


@app.get("/audio/<name>")
def audio(name: str):
    return send_from_directory(Path(__file__).parent / "static" / "audio", name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5500)
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    print(f"[demo] http://127.0.0.1:{args.port}")
    app.run(host=args.host, port=args.port, threaded=True, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
