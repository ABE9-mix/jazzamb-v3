# -*- coding: utf-8 -*-
"""发布页 hero 点云验收（真实时间）：聚合过程 + 兜底 SVG 是否让位。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9421
OUT = Path(r"F:\Audio\jazzamb-v3\data")
STAGES = [("scatter", 0.12), ("gathering", 0.60), ("settled", 2.80)]

JS = r"""
(() => {
  const tile = document.getElementById('iconTile');
  const cv = document.getElementById('iconCloud');
  const ctx = cv.getContext('2d');
  const px = ctx.getImageData(0, 0, cv.width, cv.height).data;
  let lit = 0, minX = cv.width, maxX = 0, minY = cv.height, maxY = 0;
  for (let y = 0; y < cv.height; y++) {
    for (let x = 0; x < cv.width; x++) {
      if (px[(y * cv.width + x) * 4 + 3] > 40) {
        lit++;
        if (x < minX) minX = x; if (x > maxX) maxX = x;
        if (y < minY) minY = y; if (y > maxY) maxY = y;
      }
    }
  }
  return JSON.stringify({
    clouded: tile.classList.contains('clouded'),
    canvas: [cv.width, cv.height],
    lit: lit,
    spreadX: Math.round(maxX - minX),
    spreadY: Math.round(maxY - minY),
    fallbackOpacity: getComputedStyle(document.querySelector('.icon-fallback')).opacity
  });
})()
"""


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "docs/index.html" in x.get("url", "")), None)
    if not t:
        print("找不到页面", [x.get("url") for x in tabs])
        return 2
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def call(method, params=None, raw=False):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    return m["result"] if raw else m["result"].get("result", {}).get("value")

        await call("Page.enable")
        await call("Runtime.enable")
        await call("Page.reload", {"ignoreCache": True})
        await asyncio.sleep(0.4)
        t0 = asyncio.get_event_loop().time()

        results = {}
        for label, at in STAGES:
            now = asyncio.get_event_loop().time() - t0
            if at > now:
                await asyncio.sleep(at - now)
            info = json.loads(await call("Runtime.evaluate", {"expression": JS, "returnByValue": True}))
            results[label] = info
            shot = await call("Page.captureScreenshot", {"format": "png"}, raw=True)
            p = OUT / f"hero-{label}.png"
            p.write_bytes(base64.b64decode(shot["data"]))
            print(f"{label:10s} t={at:.2f}s  lit={info['lit']:6d}  "
                  f"spread={info['spreadX']}x{info['spreadY']}  "
                  f"clouded={info['clouded']}  svg={info['fallbackOpacity']}")

        sc, st = results["scatter"], results["settled"]
        ok = (st["clouded"] and st["fallbackOpacity"] == "0"
              and st["spreadX"] < sc["spreadX"] * 0.75)
        print()
        print(f"  聚合：横向铺开 {sc['spreadX']}px → {st['spreadX']}px")
        print(f"  兜底 SVG 透明度：{st['fallbackOpacity']}")
        print("RESULT:", "PASS — 首屏由粒子聚合成图标" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
