# -*- coding: utf-8 -*-
"""验收：scroll 相机高度 + 顶部/滚动截图 + 控制台错误。"""
import asyncio
import base64
import json
import math
import urllib.request
from pathlib import Path

import websockets

PORT = 9493
OUT = Path(r"F:\Audio\jazzamb-v3\data")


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

        async def shot(name):
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / name).write_bytes(base64.b64decode(r["data"]))

        await send("Runtime.enable")
        await asyncio.sleep(2.5)

        def elev_expr():
            return """(() => {
              const c = window.__heroAmp._debug.camera;
              const d = Math.hypot(c.position.x, c.position.y, c.position.z);
              return JSON.stringify({elevDeg: +(Math.asin(c.position.y / d) * 180 / Math.PI).toFixed(2),
                pos: c.position.toArray().map(v => +v.toFixed(3)), scrollY: Math.round(scrollY)});
            })()"""

        e0 = json.loads(await ev(elev_expr()))
        await shot("new-top.png")
        print("top:", e0)

        await ev("window.scrollTo(0, 500); 1")
        await asyncio.sleep(1.2)
        e1 = json.loads(await ev(elev_expr()))
        print("scroll 500:", e1)
        await shot("new-scrolled.png")

        await ev("window.scrollTo(0, 0); 1")
        await asyncio.sleep(1.0)
        print("errors:", len(errors), errors[:2])


asyncio.run(main())
