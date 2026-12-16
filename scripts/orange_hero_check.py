# -*- coding: utf-8 -*-
"""橙块 hero 改造验收：截图 + 旋钮 / 旋转状态。"""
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
        await asyncio.sleep(6)
        await shot("or-top.png")
        print("state0:", await ev("""JSON.stringify((()=>{const a=window.__heroAmp; const d=a&&a._debug; const p=d&&d.parts;
            return {yaw: d? +d.scene.children.find(o=>o.type==='Group'&&o.children.length>0&&o.children[0]===a.model).rotation.y.toFixed(3): null,
                    scrollY: scrollY, heroH: document.querySelector('.hero').offsetHeight,
                    canvas: (()=>{const r=document.getElementById('ampCanvas').getBoundingClientRect(); return [Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)]})()};})())"""))

        for y in (250, 500, 806):
            await ev(f'window.scrollTo({{top:{y},behavior:"instant"}}); 1')
            await asyncio.sleep(5)
            await shot(f"or-{y}.png")
            print(y, await ev("JSON.stringify((()=>{const d=window.__heroAmp._debug;const pv=d.scene.children.find(o=>o.type==='Group'&&o.children.length>0&&o.children[0]===window.__heroAmp.model);return {yaw:+pv.rotation.y.toFixed(3), scrollY:scrollY};})())"))

        await ev('window.scrollTo({top:0,behavior:"instant"}); 1')
        print("errors:", len(errors), errors[:3])


asyncio.run(main())
