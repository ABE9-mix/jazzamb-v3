# -*- coding: utf-8 -*-
"""对比：有 canvas vs 隐藏 canvas 的像素差，确认有没有矩形底。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9484
OUT = Path(r"F:\Audio\jazzamb-v3\data")


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def ev(expr):
            nonlocal cid
            cid += 1
            await ws.send(json.dumps({"id": cid, "method": "Runtime.evaluate", "params": {"expression": expr, "returnByValue": True}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    return m["result"].get("result", {}).get("value")

        async def shot(name):
            nonlocal cid
            cid += 1
            await ws.send(json.dumps({"id": cid, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    (OUT / name).write_bytes(base64.b64decode(m["result"]["data"]))
                    break

        await shot("h3d-with.png")
        await ev("document.getElementById('heroAmpCanvas').style.visibility='hidden'; 1")
        await asyncio.sleep(0.3)
        await shot("h3d-without.png")
        await ev("document.getElementById('heroAmpCanvas').style.visibility=''; 1")
        print("shots saved")


asyncio.run(main())
