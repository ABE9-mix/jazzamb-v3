# -*- coding: utf-8 -*-
"""对齐验证：模型中心 vs 横幅文字中心；+ 抓 poster。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9486
OUT = Path(r"F:\Audio\jazzamb-v3\data")

JS = r"""
(() => {
  const hero = document.querySelector('.hero');
  const hr = hero.getBoundingClientRect();
  const cs = getComputedStyle(hero, '::after');
  const fontSize = parseFloat(cs.fontSize);
  const top = parseFloat(cs.top);
  // banner 两行文字盒：top .. top + 1.04*fs*2  (line-height 1.04)
  const bannerTop = hr.top + top;
  const bannerBottom = bannerTop + fontSize * 1.04 * 2;
  const bannerCenterY = (bannerTop + bannerBottom) / 2;
  const bannerCenterX = hr.left + hr.width / 2;
  const c = document.getElementById('heroAmpCanvas');
  const r = c.getBoundingClientRect();
  const centerX = r.left + r.width / 2;
  const centerY = r.top + r.height / 2;
  return JSON.stringify({
    banner: { top: +bannerTop.toFixed(1), bottom: +bannerBottom.toFixed(1), cx: +bannerCenterX.toFixed(1), cy: +bannerCenterY.toFixed(1), fs: fontSize },
    canvas: { l: +r.left.toFixed(1), t: +r.top.toFixed(1), w: +r.width.toFixed(1), h: +r.height.toFixed(1), cx: +centerX.toFixed(1), cy: +centerY.toFixed(1) },
    dx: +(centerX - bannerCenterX).toFixed(2),
    dy: +(centerY - bannerCenterY).toFixed(2)
  });
})()
"""

POSTER_JS = r"""
(() => {
  window.__heroAmp._debug.composer.render();
  return document.getElementById('heroAmpCanvas').toDataURL('image/png');
})()
"""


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

        info = json.loads(await ev(JS))
        print(json.dumps(info, ensure_ascii=False, indent=1))
        print("  Δx=%.2f px  Δy=%.2f px  → %s" % (info["dx"], info["dy"], "对齐" if abs(info["dx"]) < 1 and abs(info["dy"]) < 1.5 else "未对齐"))

        data = await ev(POSTER_JS) or ""
        if data.startswith("data:image/png;base64,"):
            (OUT / "hero-amp-poster.png").write_bytes(base64.b64decode(data.split(",", 1)[1]))
            print("poster saved")


asyncio.run(main())
