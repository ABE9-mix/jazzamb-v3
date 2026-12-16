# -*- coding: utf-8 -*-
"""逐级关闭 pass 并截图，PIL 对比画布角落亮度，找 alpha 泄漏源。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9482
OUT = Path(r"F:\Audio\jazzamb-v3\data")


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def ev(expr):
            nonlocal cid
            cid += 1
            await ws.send(json.dumps({"id": cid, "method": "Runtime.evaluate",
                                      "params": {"expression": expr, "returnByValue": True}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    return m["result"].get("result", {}).get("value")

        async def shot(name):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    p = OUT / name
                    p.write_bytes(base64.b64decode(m["result"]["data"]))
                    return p

        await asyncio.sleep(0.5)
        await shot("h3d-all.png")

        await ev("window.__heroAmp._debug.bloom.enabled = false; 1")
        await asyncio.sleep(0.3)
        await shot("h3d-nobloom.png")

        await ev("window.__heroAmp._debug.gtao.enabled = false; 1")
        await asyncio.sleep(0.3)
        await shot("h3d-nogtao-nobloom.png")

        await ev("window.__heroAmp._debug.bloom.enabled = true; window.__heroAmp._debug.gtao.enabled = true; 1")
        print("done")


asyncio.run(main())
