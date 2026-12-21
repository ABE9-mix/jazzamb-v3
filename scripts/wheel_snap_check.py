# -*- coding: utf-8 -*-
"""验证滚轮吸附：01→02→03 锚点，反向，以及 03 向下释放原生滚动。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9531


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
        await send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        # 用 reduced-motion 让 scrollTo 立即到位，便于断言锚点
        await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
        await send("Page.reload", {"ignoreCache": True})
        for i in range(40):
            await asyncio.sleep(1)
            if await ev("document.readyState") == "complete":
                break
        await asyncio.sleep(3)
        await ev("window.scrollTo(0,0); 1")
        await asyncio.sleep(0.5)

        state = "JSON.stringify({y:Math.round(scrollY), p:+window.__jukeStage.getProgress().toFixed(3), f:window.__jukeStage.getFrame().target})"
        print("start:", await ev(state))

        async def wheeling(dy, n=1, wait=0.9):
            for _ in range(n):
                await ev(f"window.dispatchEvent(new WheelEvent('wheel',{{deltaY:{dy},deltaMode:0,bubbles:true,cancelable:true}})); 1")
                await asyncio.sleep(wait)
            return await ev(state)

        print("wheel +120 (1):", await wheeling(120, 1, 0.9))
        print("wheel +120 (2):", await wheeling(120, 1, 0.9))
        print("wheel +120 (3, should release):", await wheeling(120, 1, 0.9))
        print("wheel +120 (4):", await wheeling(120, 1, 0.9))

        # 回滚到 0 再测反向
        await ev("window.scrollTo(0, Math.round(document.getElementById('stage').offsetTop + 0).valueOf()); 1")
        await ev("window.scrollTo(0,0); 1")
        await asyncio.sleep(0.6)
        print("reset:", await ev(state))
        # 先直接落到 0.46 (idea anchor) 再 wheel up -> 0
        await ev("window.__jukeStage.setProgress(0.46, true); 1")
        await asyncio.sleep(0.5)
        print("at 0.46:", await ev(state))
        print("wheel -120:", await wheeling(-120, 1, 0.9))
        # 到 0.92 listen anchor，再 wheel up -> 0.46
        await ev("window.__jukeStage.setProgress(0.92, true); 1")
        await asyncio.sleep(0.5)
        print("at 0.92:", await ev(state))
        print("wheel -120:", await wheeling(-120, 1, 0.9))
        # 中途 p=0.2 然后 wheel down -> 0.46
        await ev("window.__jukeStage.setProgress(0.2, true); 1")
        await asyncio.sleep(0.5)
        print("at 0.2:", await ev(state))
        print("wheel +120 from mid:", await wheeling(120, 1, 0.9))

        print("errors:", len(errs), errs[:3])


asyncio.run(main())
