# -*- coding: utf-8 -*-
"""验收：同一画布从 hero 滑到试听落位。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9497
OUT = Path(r"F:\Audio\jazzamb-v3\data")

TRANSFORM_JS = r"""
(() => {
  const cv = document.getElementById('ampCanvas');
  const cs = getComputedStyle(cv);
  const r = cv.getBoundingClientRect();
  const hs = document.getElementById('heroAmp').getBoundingClientRect();
  const ls = document.getElementById('listenAmpSlot').getBoundingClientRect();
  const dbg = window.__heroAmp && window.__heroAmp._debug;
  let elev = null;
  if (dbg) {
    const c = dbg.camera; const d = Math.hypot(c.position.x, c.position.y, c.position.z);
    elev = +(Math.asin(c.position.y / d) * 180 / Math.PI).toFixed(2);
  }
  return JSON.stringify({
    scrollY: Math.round(scrollY),
    canvas: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
    heroSlot: [Math.round(hs.left), Math.round(hs.top), Math.round(hs.width), Math.round(hs.height)],
    listenSlot: [Math.round(ls.left), Math.round(ls.top), Math.round(ls.width), Math.round(ls.height)],
    elev
  });
})()
"""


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
                    errors.append(json.dumps(m["params"]["exceptionDetails"], ensure_ascii=False)[:400])
                if m.get("id") == mine:
                    return m["result"]

        async def ev(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("value")

        async def shot(name):
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / name).write_bytes(base64.b64decode(r["data"]))

        await send("Runtime.enable")
        await send("Page.reload", {"ignoreCache": True})
        await asyncio.sleep(4.0)

        print("top:", await ev(TRANSFORM_JS))
        await shot("flow-0.png")

        for y in (400, 807):
            await ev(f"window.scrollTo({{top:{y}, behavior:'instant'}}); 1")
            await asyncio.sleep(1.5)
            print(f"scroll {y}:", await ev(TRANSFORM_JS))
            await shot(f"flow-{y}.png")

        # 联动依然存在？
        print("linkage:", await ev("""JSON.stringify({demo: !!document.getElementById('demoIframe').contentWindow.__jukeDemo, setVolume: !!(window.__heroAmp && window.__heroAmp.setVolume), parts: window.__heroAmp && window.__heroAmp._debug ? window.__heroAmp._debug.parts.buttons.length : -1})"""))

        print("errors:", len(errors), errors[:3])


asyncio.run(main())
