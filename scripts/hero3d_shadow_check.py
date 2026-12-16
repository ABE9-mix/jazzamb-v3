# -*- coding: utf-8 -*-
"""对比有/无阴影的像素，看阴影是否生效 + 横幅文字是否透出。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9490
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

        await asyncio.sleep(2)
        await shot("sh-on.png")
        await ev("(() => { const p = window.__heroAmp._debug.composer.passes; p[p.length-1].uniforms.uShadowStrength.value = 0; return 1; })()")
        await asyncio.sleep(0.2)
        await shot("sh-off.png")
        print("saved")


asyncio.run(main())
