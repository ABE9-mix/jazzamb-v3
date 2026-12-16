# -*- coding: utf-8 -*-
"""两屏轮转验收：hero → 试听（yaw -60°、镜头对焦、左侧 demo 悬浮）。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9500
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
        await asyncio.sleep(8)
        await shot("ts-0.png")
        info = await ev("""JSON.stringify((()=>{const r=document.getElementById('ampCanvas').getBoundingClientRect();
           return {ih:innerHeight, sy:Math.round(scrollY), listenTop: document.getElementById('listen').offsetTop,
                   canvas:[Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)]};})())""")
        print("top:", info)
        print("yaw0:", await ev("""(()=>{const d=window.__heroAmp._debug;let pv=null;d.scene.traverse(o=>{if(o.isGroup&&o.children.includes(window.__heroAmp.model))pv=o;});return pv?+pv.rotation.y.toFixed(3):'?';})()"""))

        for y in (380, 774):
            await ev(f'window.scrollTo({{top:{y},behavior:"instant"}}); 1')
            await asyncio.sleep(7)
            await shot(f"ts-{y}.png")
            print(y, await ev("""JSON.stringify((()=>{const d=window.__heroAmp._debug;let pv=null;d.scene.traverse(o=>{if(o.isGroup&&o.children.includes(window.__heroAmp.model))pv=o;});
              const r=document.getElementById('ampCanvas').getBoundingClientRect();
              return {yaw: pv?+pv.rotation.y.toFixed(3):null, sy:Math.round(scrollY), canvas:[Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)]};})())"""))

        await ev('window.scrollTo({top:0,behavior:"instant"}); 1')
        print("errors:", len(errors), errors[:3])


asyncio.run(main())
