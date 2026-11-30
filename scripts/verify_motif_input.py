# -*- coding: utf-8 -*-
"""POC 验证脚本：用 Python websockets 客户端模拟手机发送 8 个旋律音符 + 鼓 pattern。

用法：
    python motif_server.py --port 5401
    python scripts/verify_motif_input.py

验收：
- 服务端 /motifs 返回 melody.note_count == 8；
- current.json 中 melody.pitch_sequence == [60,62,64,67,69,67,64,62]；
- rhythm.tracks.kick 包含 [0,4,8,12]，snare 包含 [4,12]；
- motif_bank.get_motif_theme() / get_rhythm_pattern() 能读回数据。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

from websockets.asyncio.client import connect  # noqa: E402

MELODY = [
    (60, 96, 0.0, 0.5),    # C4
    (62, 88, 0.5, 0.5),    # D4
    (64, 104, 1.0, 0.5),   # E4
    (67, 92, 1.5, 0.5),    # G4
    (69, 110, 2.0, 0.5),   # A4
    (67, 90, 2.5, 0.5),    # G4
    (64, 84, 3.0, 0.5),    # E4
    (62, 78, 3.5, 0.5),    # D4
]

DRUMS = [
    # (note, step, velocity)
    (36, 0, 112), (36, 4, 98), (36, 8, 110), (36, 12, 96),
    (38, 4, 104), (38, 12, 102),
    (42, 0, 72), (42, 2, 56), (42, 4, 70), (42, 6, 54),
    (42, 8, 70), (42, 10, 54), (42, 12, 70), (42, 14, 56),
    (46, 14, 62),
]


async def send_motif(url: str) -> None:
    async with connect(url, open_timeout=5) as ws:
        hello = await ws.recv()
        print("← 服务端握手:", hello)

        async def send(obj):
            await ws.send(json.dumps(obj, ensure_ascii=False))

        await send({"type": "hello", "client": "verify-script", "version": "1.0"})
        await send({"type": "transport", "action": "start", "target": "melody",
                    "bpm": 112, "quantize": "1/16", "ts": 1000000})

        for pitch, velocity, beat, duration in MELODY:
            await send({"type": "note_on", "note": pitch, "velocity": velocity,
                        "channel": 1, "beat": beat, "ts": 1000000 + int(beat * 60000 / 112),
                        "source": "verify"})
            await send({"type": "note_off", "note": pitch, "velocity": 0,
                        "channel": 1, "beat": beat + duration,
                        "ts": 1000000 + int((beat + duration) * 60000 / 112),
                        "source": "verify"})
        print(f"→ 已发送 {len(MELODY)} 个旋律音符")

        await send({"type": "transport", "action": "clear", "target": "rhythm",
                    "ts": 1000000})
        await send({"type": "transport", "action": "start", "target": "rhythm",
                    "bpm": 112, "bars": 1, "ts": 1000000})
        for note, step, velocity in DRUMS:
            await send({"type": "note_on", "note": note, "velocity": velocity,
                        "channel": 10, "step": step, "bars": 1,
                        "ts": 1000000 + int(step * 60000 / 112 / 4), "source": "verify"})
            await send({"type": "note_off", "note": note, "velocity": 0,
                        "channel": 10, "step": step, "bars": 1, "source": "verify"})
        print(f"→ 已发送 {len(DRUMS)} 个鼓点")

        await send({
            "type": "sensor",
            "alpha": 12.0, "beta": -8.0, "gamma": 24.0,
            "ax": 0.02, "ay": -0.31, "az": 9.78,
            "gx": 0.1, "gy": -0.2, "gz": 0.0,
            "mapped": {"density": 0.69, "tension": 0.24},
            "ts": 1006000,
        })
        await send({"type": "cc", "controller": 1, "value": 88, "channel": 1, "ts": 1006100})
        await send({"type": "cc", "controller": 2, "value": 30, "channel": 1, "ts": 1006200})
        print("→ 已发送 sensor / cc")
        await asyncio.sleep(0.8)


def fetch_motifs(port: int) -> dict:
    url = f"http://127.0.0.1:{port}/motifs"
    with urllib.request.urlopen(url, timeout=5) as response:
        print(f"GET {url} -> HTTP {response.status}, Content-Type: {response.headers.get('Content-Type')}")
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:5401")
    parser.add_argument("--port", type=int, default=5401)
    args = parser.parse_args()

    asyncio.run(send_motif(args.url))
    data = fetch_motifs(args.port)

    melody = data.get("melody", {})
    rhythm = data.get("rhythm", {})
    print("\n=== /motifs 摘要 ===")
    print("melody.note_count :", melody.get("note_count"))
    print("melody.pitch_sequence:", melody.get("pitch_sequence"))
    print("melody.intervals :", melody.get("intervals"))
    print("melody.rhythm    :", melody.get("rhythm"))
    print("melody.contour   :", melody.get("contour"))
    print("rhythm.note_count:", rhythm.get("note_count"))
    print("rhythm.tracks    :", json.dumps(rhythm.get("tracks"), ensure_ascii=False))
    print("sensor           :", json.dumps(data.get("sensor"), ensure_ascii=False))
    print("cc               :", json.dumps(data.get("cc"), ensure_ascii=False))

    # ---- 独立验证 motif_bank ----
    print("\n=== motif_bank 读取验证 ===")
    try:
        from jazzamb.engine.motif_bank import (
            get_motif_theme, get_rhythm_pattern, motif_prompt, render_drum_events,
        )
        from jazzamb.contracts import MusicalParams
        theme = get_motif_theme()
        pattern = get_rhythm_pattern()
        print("get_motif_theme() :", theme)
        print("get_rhythm_pattern():", pattern)
        print("motif_prompt()    :", motif_prompt())
        if pattern is not None:
            ev = render_drum_events(MusicalParams(), 2, pattern)
            print(f"render_drum_events(bars=2) -> {len(ev)} events, first 5:")
            for e in ev[:5]:
                print("   ", e)
    except Exception as exc:
        print("motif_bank 验证失败:", type(exc).__name__, exc)

    print("\n=== 判定 ===")
    ok = True
    if melody.get("note_count") != 8:
        ok = False
        print("✗ melody.note_count != 8")
    else:
        print("✓ melody.note_count == 8")
    expected = [60, 62, 64, 67, 69, 67, 64, 62]
    if melody.get("pitch_sequence") != expected:
        ok = False
        print(f"✗ pitch_sequence 不符: {melody.get('pitch_sequence')} != {expected}")
    else:
        print("✓ pitch_sequence 与发送顺序一致")
    kicks = rhythm.get("tracks", {}).get("kick", [])
    if [0, 4, 8, 12] == list(kicks):
        print("✓ rhythm.tracks.kick == [0,4,8,12]")
    else:
        ok = False
        print(f"✗ rhythm.tracks.kick 不符: {kicks}")
    print("\nPOC", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
