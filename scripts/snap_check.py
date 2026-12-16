# -*- coding: utf-8 -*-
"""滚动吸附验收：CDP 发真实 wheel 事件，看 scrollY 是否按屏跳。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9497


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

        async def wheel(dy, x=700, y=400):
            await send("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y,
                                                     "deltaX": 0, "deltaY": dy, "pointerType": "mouse"})

        await ev("window.scrollTo({top:0,behavior:'instant'}); 1")
        await asyncio.sleep(0.5)
        print("start", await ev("scrollY"))

        await wheel(100)
        await asyncio.sleep(1.3)
        print("wheel +100 →", await ev("scrollY"))

        await wheel(100)
        await asyncio.sleep(1.3)
        print("wheel +100 →", await ev("scrollY"))

        await wheel(-100)
        await asyncio.sleep(1.3)
        print("wheel -100 →", await ev("scrollY"))

        await wheel(-100)
        await asyncio.sleep(1.3)
        print("wheel -100 →", await ev("scrollY"))

        # 在 iframe 上滚
        await ev("document.getElementById('listen').scrollIntoView({behavior:'instant'}); 1")
        await asyncio.sleep(0.6)
        before = await ev("scrollY")
        await wheel(100, 400, 500)
        await asyncio.sleep(1.4)
        print("iframe wheel:", before, "→", await ev("scrollY"))


asyncio.run(main())
