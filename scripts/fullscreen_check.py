# -*- coding: utf-8 -*-
"""全屏画布居中验收：截图 + 画布尺寸 + yaw。"""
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
        await asyncio.sleep(7)
        await shot("fs-0.png")
        print("info:", await ev("""JSON.stringify((()=>{const c=document.getElementById('ampCanvas');const r=c.getBoundingClientRect();
           const d=window.__heroAmp&&window.__heroAmp._debug; const cam=d?d.camera:null;
           return {ih:innerHeight, iw:innerWidth, canvas:[Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)],
                   canvasPx:[c.width,c.height], listenTop: document.getElementById('listen').offsetTop, camDist: cam?+cam.position.length().toFixed(2):null};})())"""))

        for y in (0, 380, 774):
            await ev(f'window.scrollTo({{top:{y},behavior:"instant"}}); 1')
            await asyncio.sleep(6)
            await shot(f"fs-{y}.png")
            print(y, await ev("""JSON.stringify((()=>{const d=window.__heroAmp._debug; let pv=null; d.scene.traverse(o=>{if(o.isGroup&&o.children.includes(window.__heroAmp.model))pv=o;});
                const c=document.getElementById('ampCanvas');
                return {yaw: pv? +pv.rotation.y.toFixed(3):null, opacity: c.style.opacity};})())"""))

        await ev('window.scrollTo({top:0,behavior:"instant"}); 1')
        print("errors:", len(errors), errors[:3])


asyncio.run(main())
