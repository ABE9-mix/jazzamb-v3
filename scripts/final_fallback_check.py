# -*- coding: utf-8 -*-
"""最终验证：默认（SwiftShader→fallback 静态图）+ ?force3d=1 的 3D 路径；三场景截图。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9536
OUT = Path(r"F:\Audio\jazzamb-v3\data\m3site")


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

        await send("Runtime.enable")
        await send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        await asyncio.sleep(1)
        await send("Page.navigate", {"url": "http://127.0.0.1:5511/index.html"})
        for i in range(40):
            await asyncio.sleep(1)
            if await ev("document.readyState") == "complete" and await ev("!!document.getElementById('stage')"):
                break
        await asyncio.sleep(2.5)
        print("default amp state:", await ev("document.getElementById('stage').dataset.amp"),
              "| renderer:", await ev("(()=>{try{var c=document.createElement('canvas');var g=c.getContext('webgl');var e=g.getExtension('WEBGL_debug_renderer_info');return g.getParameter(e.UNMASKED_RENDERER_WEBGL)}catch(e){return 'n/a'}})()"))
        for p, name in [(0, "fb-hero"), (0.46, "fb-idea"), (0.92, "fb-listen")]:
            await ev(f"(window.__jukeStage.setProgress({p}, true), 1)")
            await asyncio.sleep(1.5)
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / (name + ".png")).write_bytes(base64.b64decode(r["data"]))
            print("shot", name)
        # image naturalWidth check
        print("stills:", await ev("JSON.stringify([...document.querySelectorAll('.stage-still')].map(i=>[i.dataset.still, i.naturalWidth, i.complete]))"))

        # force 3D
        await send("Page.navigate", {"url": "http://127.0.0.1:5511/index.html?force3d=1"})
        for i in range(80):
            await asyncio.sleep(1)
            if await ev("document.readyState") == "complete" and await ev("window.AmpAnim && window.AmpAnim.ready"):
                break
        await asyncio.sleep(1.5)
        print("force3d state:", await ev("document.getElementById('stage').dataset.amp"), "ready:", await ev("window.AmpAnim.ready"))
        for p, name in [(0, "f3d-hero"), (0.46, "f3d-idea"), (0.92, "f3d-listen")]:
            await ev(f"(window.__jukeStage.setProgress({p}, true), 1)")
            await asyncio.sleep(2.5)
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / (name + ".png")).write_bytes(base64.b64decode(r["data"]))
            print("shot", name, await ev("window.__jukeStage.getFrame().target"))
        print("errors:", len(errors), errors[:3])


asyncio.run(main())
