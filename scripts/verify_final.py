# -*- coding: utf-8 -*-
"""线上验收：图标 / 粒子 / 频谱三项一起验。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9408
OUT = Path(r"F:\Audio\jazzamb-v3\data")

JS_PROBE = r"""
(() => {
  const tp = window.JukeFx && window.JukeFx.tsParticles;
  const c = tp ? tp.domItem(0) : null;
  const arr = c && c.particles && c.particles._array ? c.particles._array : [];
  let boosted = 0;
  for (const p of arr) if (p.__base !== undefined) boosted++;
  const cv = document.getElementById('liveSpectrum');
  const ctx = cv.getContext('2d');
  const px = ctx.getImageData(0, 0, cv.width, cv.height).data;
  let lit = 0, top = cv.height;
  for (let y = 0; y < cv.height; y++) {
    for (let x = 0; x < cv.width; x++) {
      if (px[(y * cv.width + x) * 4 + 3] > 40) { lit++; if (y < top) top = y; }
    }
  }
  return JSON.stringify({
    particles: arr.length,
    driven: boosted,
    iconPath: !!document.querySelector('.icon-tile svg path[d^="M4,2A1,1"]'),
    arcs: document.querySelectorAll('.icon-tile svg g path').length,
    time: document.getElementById('liveTime').textContent,
    paused: document.getElementById('livePlay').innerHTML.includes('M8 5v14'),
    specBar: cv.height - 26 - top,
    specLit: lit
  });
})()
"""
JS_CLICK = "document.getElementById('livePlay').click(); 1"
JS_SCROLL = "document.getElementById('listen').scrollIntoView({behavior:'instant',block:'start'}); 1"


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    target = next((t for t in tabs if "abe9-mix.github.io" in t.get("url", "")), None)
    if not target:
        print("找不到页面")
        return 2
    print("页面:", target["url"])

    async with websockets.connect(target["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def call(expr, raw=False):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": "Runtime.evaluate",
                                      "params": {"expression": expr, "returnByValue": True}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    v = m["result"]["result"].get("value")
                    return v if raw else json.loads(v)

        await asyncio.sleep(1.2)
        idle = await call(JS_PROBE)
        print("待机:", json.dumps(idle, ensure_ascii=False))

        if idle["paused"]:
            await call(JS_CLICK, raw=True)
        await asyncio.sleep(3.0)
        play = await call(JS_PROBE)
        print("播放:", json.dumps(play, ensure_ascii=False))

        await call(JS_SCROLL, raw=True)
        await asyncio.sleep(0.6)
        cid += 1
        await ws.send(json.dumps({"id": cid, "method": "Page.captureScreenshot",
                                  "params": {"format": "png"}}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == cid:
                (OUT / "final-live.png").write_bytes(base64.b64decode(m["result"]["data"]))
                break
        print(f"截图: {OUT / 'final-live.png'}")

        checks = {
            "MDI 萨克斯轮廓": idle["iconPath"],
            "两色声波弧线": idle["arcs"] == 2,
            "tsparticles 已加载": idle["particles"] > 0,
            "粒子被音频驱动": play["driven"] > 0 and play["driven"] == play["particles"],
            "频谱由音频驱动": play["specBar"] > idle["specBar"] + 20,
        }
        print()
        for k, v in checks.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print(f"  粒子 {idle['particles']} 个 · 频谱柱高 {idle['specBar']}px → {play['specBar']}px")
        ok = all(checks.values())
        print("RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
