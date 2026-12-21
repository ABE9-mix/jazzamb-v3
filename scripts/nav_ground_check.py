# -*- coding: utf-8 -*-
"""验证：01 地面副标题 + nav 是否在 04+ 持续显示。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9539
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
        await send("Page.navigate", {"url": "http://127.0.0.1:5511/index.html"})
        for i in range(40):
            await asyncio.sleep(1)
            if await ev("document.readyState") == "complete" and await ev("!!window.__jukeStage"):
                break
        await asyncio.sleep(2)

        await ev("document.documentElement.style.scrollBehavior='auto'; window.scrollTo(0,0); 1")
        await asyncio.sleep(1.2)
        r = await send("Page.captureScreenshot", {"format": "png"})
        (OUT / "nav-01.png").write_bytes(base64.b64decode(r["data"]))
        print("01 nav rect:", await ev("JSON.stringify((()=>{const r=document.querySelector('.stage-nav').getBoundingClientRect();return [Math.round(r.top),Math.round(r.height)]})())"))
        print("ground rect:", await ev("JSON.stringify((()=>{const e=document.querySelector('.hero-ground');if(!e)return null;const r=e.getBoundingClientRect();return [Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)]})())"))

        # 滚到 04
        await ev("(function(){var el=document.getElementById('mechanism');window.scrollTo(0, Math.round(el.getBoundingClientRect().top + window.scrollY) + 60);})()")
        await asyncio.sleep(1.5)
        r = await send("Page.captureScreenshot", {"format": "png"})
        (OUT / "nav-04.png").write_bytes(base64.b64decode(r["data"]))
        print("04 nav rect:", await ev("JSON.stringify((()=>{const r=document.querySelector('.stage-nav').getBoundingClientRect();return [Math.round(r.top),Math.round(r.height),getComputedStyle(document.querySelector('.stage-nav')).position]})())"))
        print("04 nav active:", await ev("(()=>{const e=document.querySelector('.nav-links a.is-active');return e&&e.textContent.trim()})()"))

        # 滚到 download
        await ev("(function(){var el=document.getElementById('download');window.scrollTo(0, Math.round(el.getBoundingClientRect().top + window.scrollY) + 60);})()")
        await asyncio.sleep(1.2)
        print("download nav active:", await ev("(()=>{const e=document.querySelector('.nav-links a.is-active');return e&&e.textContent.trim()})()"))
        print("errors:", len(errors), errors[:3])


asyncio.run(main())
