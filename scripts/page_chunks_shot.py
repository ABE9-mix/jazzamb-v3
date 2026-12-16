# -*- coding: utf-8 -*-
"""整页截图（分块）用于排版检查。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9494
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

        await send("Page.enable")
        info = json.loads((await send("Runtime.evaluate", {"expression":
                      "JSON.stringify({h: document.documentElement.scrollHeight, w: innerWidth})",
                      "returnByValue": True}))["result"]["value"])
        print(info)
        # 先关掉 smooth 滚动，滚到顶部
        await send("Runtime.evaluate", {"expression": "window.scrollTo(0,0); 1"})
        await asyncio.sleep(1.5)

        H = info["h"]
        step = 1000
        i = 0
        y = 0
        while y < H:
            await send("Runtime.evaluate", {"expression": f"window.scrollTo(0,{y}); 1"})
            await asyncio.sleep(0.25)
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / f"full-{i:02d}.png").write_bytes(base64.b64decode(r["data"]))
            i += 1
            y += step
        print("chunks:", i)


asyncio.run(main())
