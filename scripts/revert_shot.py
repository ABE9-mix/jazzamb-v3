# -*- coding: utf-8 -*-
"""用 1440×900 真实视口截图（Emulation override）：hero + listen。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9520
OUT = Path(r"F:\Audio\jazzamb-v3\data")


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    return m["result"]

        async def ev(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("value")

        await send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        await send("Page.reload", {"ignoreCache": True})
        for i in range(40):
            await asyncio.sleep(1)
            if await ev("document.readyState") == "complete":
                break
        await asyncio.sleep(4)
        await ev("window.scrollTo({top:0,behavior:'instant'}); 1")
        await asyncio.sleep(4)
        r = await send("Page.captureScreenshot", {"format": "png"})
        (OUT / "rv-hero-1440.png").write_bytes(base64.b64decode(r["data"]))
        print("hero shot; inner", await ev("innerWidth+'x'+innerHeight"))

        await ev("window.scrollTo({top:innerHeight,behavior:'instant'}); 1")
        await asyncio.sleep(7)
        r = await send("Page.captureScreenshot", {"format": "png"})
        (OUT / "rv-listen-1440.png").write_bytes(base64.b64decode(r["data"]))
        print("listen shot", await ev("scrollY"))

        await send("Emulation.clearDeviceMetricsOverride")
        await ev("window.scrollTo({top:0,behavior:'instant'}); 1")


asyncio.run(main())
