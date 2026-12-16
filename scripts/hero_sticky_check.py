# -*- coding: utf-8 -*-
"""hero sticky 舞台验收：截图 + 滚动进度/高度。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9496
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

        info = await ev("""JSON.stringify({
          ih: innerHeight, sw: innerWidth,
          heroH: document.querySelector('.hero').offsetHeight,
          stageH: document.querySelector('.hero-stage').offsetHeight,
          scrollH: document.documentElement.scrollHeight,
          copyTop: Math.round(document.querySelector('.hero-copy').getBoundingClientRect().top),
          ampTop: Math.round(document.querySelector('.hero-amp').getBoundingClientRect().top),
          ampH: Math.round(document.querySelector('.hero-amp').getBoundingClientRect().height)
        })""")
        print("layout:", info)

        await shot("st-top.png")

        elev_js = """(() => { const c = window.__heroAmp._debug.camera;
            const d = Math.hypot(c.position.x, c.position.y, c.position.z);
            return JSON.stringify({elev: +(Math.asin(c.position.y/d)*180/Math.PI).toFixed(2),
              hp: getComputedStyle(document.querySelector('.hero')).getPropertyValue('--hp').trim(),
              copyOpacity: getComputedStyle(document.querySelector('.hero-copy')).opacity}); })()"""

        for y in (300, 600, 900, 1140):
            await ev(f'window.scrollTo({{top:{y}, behavior:"instant"}}); 1')
            await asyncio.sleep(1.2)
            print("scroll", y, await ev(elev_js))
            await shot(f"st-{y}.png")

        await ev('window.scrollTo({top:0, behavior:"instant"}); 1')
        print("errors:", len(errors), errors[:2])


asyncio.run(main())
