# -*- coding: utf-8 -*-
"""材质对比度实验：改灯/环境/对比度并抓图对比。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9485
OUT = Path(r"F:\Audio\jazzamb-v3\data")

SETUP = r"""
(args) => {
  const d = window.__heroAmp._debug;
  const ls = d.scene.children.filter(o => o.isLight);
  const dir = ls.filter(l => l.isDirectionalLight);
  const spot = ls.find(l => l.isSpotLight);
  d.scene.environmentIntensity = args.env;
  d.renderer.toneMappingExposure = args.exp;
  dir[0].intensity = args.key;
  dir[1].intensity = args.rim;
  dir[2].intensity = args.fill;
  if (spot) spot.intensity = args.spot;
  const fp = d.composer.passes[d.composer.passes.length - 1];
  fp.uniforms.uContrast.value = args.contrast;
  fp.uniforms.uGlowStrength.value = args.glow;
  return 1;
}
"""

CONFIGS = [
    ("v1", dict(env=1.0, exp=1.0, key=1.25, rim=0.9, fill=0.25, spot=5, contrast=1.06, glow=0.26)),
    ("v2", dict(env=0.72, exp=0.95, key=1.9, rim=1.25, fill=0.15, spot=6, contrast=1.12, glow=0.26)),
    ("v3", dict(env=0.82, exp=0.98, key=1.6, rim=1.6, fill=0.12, spot=7, contrast=1.10, glow=0.32)),
]


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def ev(expr, args=None):
            nonlocal cid
            cid += 1
            params = {"expression": expr, "returnByValue": True}
            if args is not None:
                params = {"expression": f"({SETUP})({json.dumps(args)})", "returnByValue": True}
            await ws.send(json.dumps({"id": cid, "method": "Runtime.evaluate", "params": params}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    return m["result"].get("result", {}).get("value")

        for name, cfg in CONFIGS:
            await ev(None, cfg)
            await asyncio.sleep(0.5)
            cid += 1
            await ws.send(json.dumps({"id": cid, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    (OUT / f"h3d-contrast-{name}.png").write_bytes(base64.b64decode(m["result"]["data"]))
                    break
            print("saved", name)

        # restore v1
        await ev(None, CONFIGS[0][1])


asyncio.run(main())
