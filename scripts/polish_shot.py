# -*- coding: utf-8 -*-
"""截取 04 mechanism / 05 scenes 检查留白。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9533
OUT = Path(r"F:\Audio\jazzamb-v3\data\m3site")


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

        async def scroll_to_sel(sel, extra=0):
            return await ev(
                "(function(){document.documentElement.style.scrollBehavior='auto';"
                "var el=document.querySelector(" + json.dumps(sel) + ");"
                "window.scrollTo(0, Math.round(el.getBoundingClientRect().top + window.scrollY) + " + str(extra) + ");"
                "return scrollY;})()"
            )

        await send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        await asyncio.sleep(2)

        for sel, extra, name in [("#mechanism", 0, "polish-04"), ("#mechanism", 640, "polish-04b"),
                                  ("#mechanism", 1300, "polish-04c"), ("#scenes", 0, "polish-05"),
                                  ("#scenes", 520, "polish-05b")]:
            y = await scroll_to_sel(sel, extra)
            await asyncio.sleep(2.2)
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / (name + ".png")).write_bytes(base64.b64decode(r["data"]))
            print("shot", name, "at", y)


asyncio.run(main())
