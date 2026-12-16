# -*- coding: utf-8 -*-
"""Swiss grid hero + bigger demo：截图。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9520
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
        await asyncio.sleep(6)
        await shot("sw-0.png")
        print("rects:", await ev("""JSON.stringify((()=>{const g=document.querySelector('.hero-grid').getBoundingClientRect();
          const els=['h1','.lede','.hero-actions','.hero-meta','.hero-amp-label'].map(s=>{const e=document.querySelector('.hero-grid '+ (s.startsWith('.')?s:s));const r=e.getBoundingClientRect();return [s,Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)];});
          return {grid:[Math.round(g.left),Math.round(g.top),Math.round(g.width),Math.round(g.height)], els};})())"""))

        for y in (380, 774):
            await ev(f'window.scrollTo({{top:{y},behavior:"instant"}}); 1')
            await asyncio.sleep(6)
            await shot(f"sw-{y}.png")
            if y == 774:
                print("demo:", await ev("JSON.stringify((()=>{const r=document.getElementById('demoFrame').getBoundingClientRect();return [Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)];})())"))

        await ev('window.scrollTo({top:0,behavior:"instant"}); 1')
        print("errors:", len(errors), errors[:3])


asyncio.run(main())
