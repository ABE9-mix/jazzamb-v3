# -*- coding: utf-8 -*-
"""验收：滚动 → 相机高度；截图 top + 中部 + 浅色。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9495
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
        elev_js = """(() => { const c = window.__heroAmp._debug.camera;
            const d = Math.hypot(c.position.x, c.position.y, c.position.z);
            return +(Math.asin(c.position.y / d) * 180 / Math.PI).toFixed(2); })()"""

        print("top elev:", await ev(elev_js))
        await shot("ty-top.png")

        await ev('window.scrollTo({top: 300, behavior: "instant"}); 1')
        await asyncio.sleep(1.5)
        print("scroll 300 elev:", await ev(elev_js), "scrollY", await ev("scrollY"))
        await shot("ty-scroll300.png")

        await ev('window.scrollTo({top: 0, behavior: "instant"}); 1')
        await asyncio.sleep(1.0)

        # 浅色
        await ev("document.documentElement.dataset.theme='light'; 1")
        await asyncio.sleep(1.0)
        await shot("ty-top-light.png")
        await ev("document.documentElement.dataset.theme='dark'; 1")

        print("errors:", len(errors), errors[:2])


asyncio.run(main())
