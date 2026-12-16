# -*- coding: utf-8 -*-
"""FOV 测试截图：reload → hero 0 → listen 774。"""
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
        errs = []

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("method") == "Runtime.exceptionThrown":
                    errs.append(json.dumps(m["params"]["exceptionDetails"], ensure_ascii=False)[:300])
                if m.get("id") == mine:
                    return m["result"]

        async def ev(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("value")

        await send("Runtime.enable")
        await send("Page.reload", {"ignoreCache": True})
        for i in range(40):
            await asyncio.sleep(1)
            if await ev("document.readyState") == "complete":
                break
        await asyncio.sleep(4)
        await ev("window.scrollTo({top:0,behavior:'instant'}); 1")
        await asyncio.sleep(3)
        r = await send("Page.captureScreenshot", {"format": "png"})
        (OUT / "fov-hero.png").write_bytes(base64.b64decode(r["data"]))

        await ev("window.scrollTo({top:774,behavior:'instant'}); 1")
        await asyncio.sleep(6)
        r = await send("Page.captureScreenshot", {"format": "png"})
        (OUT / "fov-listen.png").write_bytes(base64.b64decode(r["data"]))
        print("errors", len(errs), errs[:2])


asyncio.run(main())
