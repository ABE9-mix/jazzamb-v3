# -*- coding: utf-8 -*-
"""验证滚轮吸附动画时长/曲线（headless 里可能被 rAF 拖慢，看量级）。"""
import asyncio
import json
import time
import urllib.request

import websockets

PORT = 9532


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
        await asyncio.sleep(6)
        print("ready:", await ev("document.readyState"), "scrollY", await ev("scrollY"), "ih", await ev("innerHeight"))
        r = await ev("""(() => {
          window.__probe = [];
          window.scrollTo(0,0);
          const t0 = performance.now();
          window.dispatchEvent(new WheelEvent('wheel',{deltaY:120,deltaMode:0,bubbles:true,cancelable:true}));
          let n = 0;
          function tick(){
            window.__probe.push([Math.round(performance.now()-t0), Math.round(scrollY)]);
            if (n++ < 60) requestAnimationFrame(tick);
          }
          requestAnimationFrame(tick);
          return 'started';
        })()""")
        await asyncio.sleep(5)
        probe = await ev("JSON.stringify(window.__probe)")
        arr = json.loads(probe) if probe else []
        print("probe samples:", len(arr))
        if arr:
            print("first:", arr[:4], "last:", arr[-3:])
            # 找到超过 95% 目标的时间
            last = arr[-1][1]
            for tt, y in arr:
                if y >= last * 0.98:
                    print("reach 98% at", tt, "ms, final", last)
                    break
        print("final scrollY", await ev("scrollY"), "p", await ev("window.__jukeStage && window.__jukeStage.getProgress()"))


asyncio.run(main())
