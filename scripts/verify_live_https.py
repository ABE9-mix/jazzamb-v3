# -*- coding: utf-8 -*-
"""在线页 CDP 验证：点击播放 → 频谱真的由 Web Audio 驱动。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9407
OUT = Path(r"F:\Audio\jazzamb-v3\data")

JS_CLICK = "document.getElementById('livePlay').click(); 'clicked'"
JS_STATE = r"""
(() => {
  const cv = document.getElementById('liveSpectrum');
  const ctx = cv.getContext('2d');
  const w = cv.width, h = cv.height;
  const px = ctx.getImageData(0, 0, w, h).data;
  let lit = 0, top = h;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const a = px[(y * w + x) * 4 + 3];
      if (a > 40) { lit++; if (y < top) top = y; }
    }
  }
  return JSON.stringify({
    time: document.getElementById('liveTime').textContent,
    fill: document.getElementById('liveFill').style.width,
    paused: document.getElementById('livePlay').innerHTML.includes('M8 5v14'),
    canvas: [w, h],
    litPixels: lit,
    topLitRow: top,
    barHeight: h - 26 - top
  });
})()
"""
JS_SCROLL = "document.getElementById('listen').scrollIntoView({behavior:'instant',block:'start'}); 'ok'"


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    target = next((t for t in tabs if "abe9-mix.github.io" in t.get("url", "")), None)
    if not target:
        print("找不到页面:", [t.get("url") for t in tabs])
        return 2
    print("页面:", target["url"])

    async with websockets.connect(target["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def call(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == mine:
                    return msg

        await call("Runtime.enable")
        await call("Page.enable")
        await asyncio.sleep(1.0)

        idle = json.loads((await call("Runtime.evaluate",
                            {"expression": JS_STATE, "returnByValue": True}))["result"]["result"]["value"])
        print("待机:", json.dumps(idle, ensure_ascii=False))

        await call("Runtime.evaluate", {"expression": JS_CLICK, "returnByValue": True})
        await asyncio.sleep(2.5)

        playing = json.loads((await call("Runtime.evaluate",
                              {"expression": JS_STATE, "returnByValue": True}))["result"]["result"]["value"])
        print("播放中:", json.dumps(playing, ensure_ascii=False))

        await call("Runtime.evaluate", {"expression": JS_SCROLL, "returnByValue": True})
        await asyncio.sleep(0.6)
        shot = await call("Page.captureScreenshot", {"format": "png"})
        p = OUT / "live-https.png"
        p.write_bytes(base64.b64decode(shot["result"]["data"]))
        print(f"截图: {p}  {p.stat().st_size/1024:.1f} KB")

        await asyncio.sleep(1.5)
        later = json.loads((await call("Runtime.evaluate",
                             {"expression": JS_STATE, "returnByValue": True}))["result"]["result"]["value"])
        print("1.5s 后:", json.dumps(later, ensure_ascii=False))

        advancing = later["time"] != playing["time"]
        tall = playing["barHeight"] > 12
        print()
        print(f"  进度推进: {'是' if advancing else '否'} ({playing['time']} → {later['time']})")
        print(f"  频谱柱高: {playing['barHeight']}px（待机 {idle['barHeight']}px）→ {'有起伏' if tall else '平的'}")
        ok = advancing and tall
        print("RESULT:", "PASS — 线上频谱由真实音频驱动" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
