# -*- coding: utf-8 -*-
"""HDRI 之后的对比度实验（暗色）。参数：env / exp / key / rim / spot / contrast。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9489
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
    ("A", dict(env=0.82, exp=0.98, key=1.6, rim=1.6, fill=0.12, spot=7, contrast=1.10, glow=0.32)),
    ("B", dict(env=0.60, exp=0.95, key=2.0, rim=1.8, fill=0.10, spot=8, contrast=1.14, glow=0.32)),
    ("C", dict(env=0.45, exp=0.95, key=2.4, rim=2.0, fill=0.08, spot=9, contrast=1.18, glow=0.32)),
]


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def ev(expr):
            nonlocal cid
            cid += 1
            await ws.send(json.dumps({"id": cid, "method": "Runtime.evaluate", "params": {"expression": expr, "returnByValue": True}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    return m["result"].get("result", {}).get("value")

        for name, cfg in CONFIGS:
            await ev(f"({SETUP})({json.dumps(cfg)})")
            await asyncio.sleep(0.5)
            cid += 1
            await ws.send(json.dumps({"id": cid, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    (OUT / f"hdr-conf-{name}.png").write_bytes(base64.b64decode(m["result"]["data"]))
                    break
            print("saved", name)


asyncio.run(main())
