# -*- coding: utf-8 -*-
"""点阵频谱取证：demo 播放中 + 待机两种状态。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9440
OUT = Path(r"F:\Audio\jazzamb-v3\data")

JS = r"""
(() => {
  const cv = document.getElementById('spectrum');
  const ctx = cv.getContext('2d');
  const px = ctx.getImageData(0, 0, cv.width, cv.height).data;
  let lit = 0, dim = 0;
  for (let i = 3; i < px.length; i += 4) {
    if (px[i] > 200) lit++;
    else if (px[i] > 10) dim++;
  }
  const a = document.getElementById('demoAudio');
  return JSON.stringify({
    canvas: [cv.width, cv.height],
    litDots: lit,
    dimDots: dim,
    paused: a ? a.paused : null,
    time: a ? +a.currentTime.toFixed(2) : null
  });
})()
"""
JS_CLICK = "document.getElementById('btnPlay').click(); 1"


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "demo/index.html" in x.get("url", "")), None)
    if not t:
        print("找不到页面", [x.get("url") for x in tabs])
        return 2
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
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
                    v = m["result"].get("result", {}).get("value")
                    return v if raw else json.loads(v)

        async def shot(name):
            cid2 = 0
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": "Page.captureScreenshot",
                                      "params": {"format": "png"}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    p = OUT / name
                    p.write_bytes(base64.b64decode(m["result"]["data"]))
                    return p

        await asyncio.sleep(1.2)
        idle = await call(JS)
        print("待机:", json.dumps(idle, ensure_ascii=False))
        print("  截图", await shot("dot-idle.png"))

        await call(JS_CLICK, raw=True)
        await asyncio.sleep(3.0)
        play = await call(JS)
        print("播放:", json.dumps(play, ensure_ascii=False))
        print("  截图", await shot("dot-play.png"))

        ok = (idle["litDots"] == 0 and idle["dimDots"] > 500
              and play["litDots"] > 300 and play["paused"] is False)
        print()
        print(f"  待机：亮 {idle['litDots']} / 暗 {idle['dimDots']}")
        print(f"  播放：亮 {play['litDots']} / 暗 {play['dimDots']}")
        print("RESULT:", "PASS — 网点阵列生效" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
