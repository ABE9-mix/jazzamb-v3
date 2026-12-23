# -*- coding: utf-8 -*-
"""boothero 补充验收：动效帧差（wave 真的在动）、prefers-reduced-motion、320 宽不溢出。"""
import asyncio, base64, io, json, time, urllib.request
from PIL import Image, ImageChops

CDP = "http://127.0.0.1:9626"
BASE = "http://127.0.0.1:5511/index.html"


def diff_stats(a, b):
    im1 = Image.open(io.BytesIO(a)).convert("RGB")
    im2 = Image.open(io.BytesIO(b)).convert("RGB")
    d = ImageChops.difference(im1, im2).convert("L")
    hist = d.histogram()
    changed = sum(hist[8:])
    total = im1.width * im1.height
    return round(changed * 100.0 / total, 2), d.getbbox()


async def main():
    import websockets

    tabs = json.loads(urllib.request.urlopen(CDP + "/json", timeout=10).read())
    page = next(t for t in tabs if t.get("type") == "page")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
        st = {"id": 0}

        async def send(m, p=None):
            st["id"] += 1
            mid = st["id"]
            await ws.send(json.dumps({"id": mid, "method": m, "params": p or {}}))
            while True:
                x = json.loads(await ws.recv())
                if x.get("id") == mid:
                    if "error" in x:
                        raise RuntimeError(x["error"])
                    return x.get("result", {})

        async def ev(e):
            r = await send("Runtime.evaluate", {"expression": e, "returnByValue": True})
            return r.get("result", {}).get("value")

        async def png():
            r = await send("Page.captureScreenshot", {"format": "png"})
            return base64.b64decode(r["data"])

        await send("Page.enable"); await send("Runtime.enable")
        await send("Network.enable"); await send("Network.setCacheDisabled", {"cacheDisabled": True})
        await send("Network.emulateNetworkConditions", {"offline": False, "latency": 150, "downloadThroughput": 157286, "uploadThroughput": 157286})
        await send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})

        # ---- motion: two frames 500ms apart ----
        await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]})
        await send("Page.navigate", {"url": BASE + "?force3d=1&bootmotion=1"})
        for _ in range(300):
            await asyncio.sleep(.1)
            if await ev("!!window.__bootHero"):
                break
        await asyncio.sleep(1.9)
        a = await png()
        await asyncio.sleep(.5)
        b = await png()
        print("MOTION_DIFF", diff_stats(a, b))
        print("MOTION_STATE", await ev("JSON.stringify(window.__bootHero.getState())"))

        # ---- reduced motion ----
        await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
        await send("Page.navigate", {"url": BASE + "?force3d=1&bootreduce=1"})
        for _ in range(300):
            await asyncio.sleep(.1)
            if await ev("!!window.__bootHero"):
                break
        await asyncio.sleep(.5)
        print("REDUCED", await ev("""JSON.stringify({hero:window.__bootHero.getState(),
          running: document.getAnimations().filter(a=>a.playState==='running').length,
          anims: document.getAnimations().length,
          canvasPainted: (()=>{const c=document.getElementById('bootWaves'); const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; let m=0; for(let i=3;i<d.length;i+=4000){ if(d[i]>m)m=d[i] } return m>0})()})"""))

        # ---- 320 wide fit ----
        await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]})
        await send("Emulation.setDeviceMetricsOverride", {"width": 320, "height": 568, "deviceScaleFactor": 1, "mobile": True})
        await send("Page.navigate", {"url": BASE + "?force3d=1&boot320=1"})
        for _ in range(300):
            await asyncio.sleep(.1)
            if await ev("!!window.__bootHero"):
                break
        await asyncio.sleep(.5)
        print("W320", await ev("""JSON.stringify({sw:innerWidth, swd:document.documentElement.scrollWidth,
            sl:(()=>{const e=document.querySelector('.boot-slogan');const r=e.getBoundingClientRect();return {x:Math.round(r.x),r:Math.round(r.right),w:Math.round(r.width),fs:getComputedStyle(e).fontSize}})(),
            lines:[...document.querySelectorAll('.boot-line')].map(e=>Math.round(e.getBoundingClientRect().width))})"""))


asyncio.run(main())
