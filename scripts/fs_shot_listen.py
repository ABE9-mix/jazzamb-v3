# -*- coding: utf-8 -*-
"""重载页面 → 等 readyState=complete → 滚到试听 → 截图。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9510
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

        await send("Page.reload", {"ignoreCache": True})
        for i in range(40):
            await asyncio.sleep(1)
            st = await ev("document.readyState")
            if st == "complete":
                print("ready at", i)
                break
        await asyncio.sleep(2)
        await ev("window.scrollTo({top:774,behavior:'instant'}); 1")
        await asyncio.sleep(1)
        print("scrollY", await ev("scrollY"))
        await asyncio.sleep(6)
        print("scrollY after wait", await ev("scrollY"))
        r = await send("Page.captureScreenshot", {"format": "png"})
        (OUT / "fs-774-shift.png").write_bytes(base64.b64decode(r["data"]))
        print("shot done")


asyncio.run(main())
