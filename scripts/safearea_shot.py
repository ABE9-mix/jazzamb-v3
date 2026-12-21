# -*- coding: utf-8 -*-
"""02/03 安全区 + 03 精简：截图验证。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9534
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
        await send("Page.reload", {"ignoreCache": True})
        for i in range(60):
            await asyncio.sleep(1)
            if await ev("window.__jukeStage && window.AmpAnim && window.AmpAnim.ready"):
                break
        print("ready:", await ev("window.AmpAnim && window.AmpAnim.ready"))

        for p, name in [(0.46, "safe-02"), (0.92, "safe-03")]:
            await ev(f"window.__jukeStage.setProgress({p}, true); 1")
            await asyncio.sleep(2.5)
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / (name + ".png")).write_bytes(base64.b64decode(r["data"]))
            print("shot", name, await ev("JSON.stringify({y:Math.round(scrollY), f:window.__jukeStage.getFrame().target})"))

        print("errors:", len(errors), errors[:2])


asyncio.run(main())
