# -*- coding: utf-8 -*-
"""02/03 新布局截图：1440×900 与 390×844。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9538
OUT = Path(r"F:\Audio\jazzamb-v3\data\m3site")


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0
        errors = []

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("method") == "Runtime.exceptionThrown":
                    errors.append(json.dumps(m["params"]["exceptionDetails"], ensure_ascii=False)[:300])
                if m.get("id") == mine:
                    return m["result"]

        async def ev(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("value")

        await send("Runtime.enable")
        await send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        await send("Page.navigate", {"url": "http://127.0.0.1:5511/index.html?force3d=1"})
        for i in range(60):
            await asyncio.sleep(1)
            if await ev("window.__jukeStage && window.AmpAnim && window.AmpAnim.ready"):
                break
        await asyncio.sleep(1.5)

        for p, name in [(0.46, "L2-02"), (0.92, "L2-03")]:
            await ev(f"window.__jukeStage.setProgress({p}, true); 1")
            await asyncio.sleep(2.2)
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / (name + ".png")).write_bytes(base64.b64decode(r["data"]))
            print("shot", name)
        print("demo rect:", await ev("JSON.stringify((()=>{const r=document.getElementById('demoWindow').getBoundingClientRect();return [Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)]})())"))
        print("why rect:", await ev("JSON.stringify((()=>{const r=document.querySelector('.why-stack').getBoundingClientRect();return [Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)]})())"))

        # mobile
        await send("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True})
        await send("Page.navigate", {"url": "http://127.0.0.1:5511/index.html?force3d=1"})
        for i in range(60):
            await asyncio.sleep(1)
            if await ev("window.__jukeStage && window.AmpAnim && window.AmpAnim.ready"):
                break
        await asyncio.sleep(1.2)
        for p, name in [(0.46, "L2-02-m"), (0.92, "L2-03-m")]:
            await ev(f"window.__jukeStage.setProgress({p}, true); 1")
            await asyncio.sleep(1.8)
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / (name + ".png")).write_bytes(base64.b64decode(r["data"]))
            print("shot", name)
        print("errors:", len(errors), errors[:2])


asyncio.run(main())
