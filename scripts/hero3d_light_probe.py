# -*- coding: utf-8 -*-
"""灯光调参探针：读出灯 + 场景环境强度，尝试若干配置并截图。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9483
OUT = Path(r"F:\Audio\jazzamb-v3\data")


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def ev(expr, awaitp=False):
            nonlocal cid
            cid += 1
            await ws.send(json.dumps({"id": cid, "method": "Runtime.evaluate",
                                      "params": {"expression": expr, "returnByValue": True, "awaitPromise": awaitp}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    r = m["result"].get("result", {})
                    return r.get("value")

        lights = await ev('JSON.stringify(window.__heroAmp._debug.scene.children.filter(o=>o.isLight).map(l=>({t:l.type, i:l.intensity, c:l.color?l.color.getHexString():null, p:l.position?l.position.toArray():null})))')
        print("lights:", lights)
        print("env:", await ev("window.__heroAmp._debug.scene.environmentIntensity"))
        print("exposure:", await ev("window.__heroAmp._debug.renderer.toneMappingExposure"))

        configs = [
            ("A", 0.55, 1.0, 0.8, 0.15, 3.0, 0.9),
            ("B", 0.40, 0.8, 0.7, 0.10, 2.0, 0.85),
            ("C", 0.70, 1.4, 1.0, 0.20, 4.0, 0.95),
        ]
        for name, env, key, rim, fill, spot, exp in configs:
            await ev(f"""
              (() => {{
                const d = window.__heroAmp._debug;
                d.scene.environmentIntensity = {env};
                d.renderer.toneMappingExposure = {exp};
                const ls = d.scene.children.filter(o => o.isLight);
                const dir = ls.filter(l => l.isDirectionalLight);
                const spot = ls.find(l => l.isSpotLight);
                if (dir[0]) dir[0].intensity = {key};
                if (dir[1]) dir[1].intensity = {rim};
                if (dir[2]) dir[2].intensity = {fill};
                if (spot) spot.intensity = {spot};
                return 1;
              }})()
            """)
            await asyncio.sleep(0.4)
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    p = OUT / f"hero3d-cfg-{name}.png"
                    p.write_bytes(base64.b64decode(m["result"]["data"]))
                    print("saved", p.name)
                    break
        await ev("window.__heroAmp._debug.composer.render()")


asyncio.run(main())
