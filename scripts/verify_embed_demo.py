# -*- coding: utf-8 -*-
"""发布页嵌入验收：iframe 加载、点击播放、频谱消息驱动 hero 点云。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9430
OUT = Path(r"F:\Audio\jazzamb-v3\data")

JS = r"""
(() => {
  const f = document.getElementById('demoIframe');
  const fr = document.getElementById('demoFrame');
  let inner = null;
  try { inner = f.contentDocument; } catch (e) {}
  const audio = inner ? inner.getElementById('demoAudio') : null;
  const cv = document.getElementById('iconCloud');
  const ctx = cv.getContext('2d');
  const px = ctx.getImageData(0, 0, cv.width, cv.height).data;
  let lit = 0;
  for (let i = 3; i < px.length; i += 4) if (px[i] > 40) lit++;
  return JSON.stringify({
    hasIframe: !!f,
    src: f ? f.getAttribute('src') : null,
    transform: f ? f.style.transform : null,
    frameH: fr ? fr.style.height : null,
    innerReady: !!inner,
    audioPaused: audio ? audio.paused : null,
    audioTime: audio ? +audio.currentTime.toFixed(2) : null,
    heroLit: lit
  });
})()
"""
JS_CLICK = "document.getElementById('demoIframe').contentDocument.getElementById('btnPlay').click(); 1"
JS_SCROLL = "document.getElementById('listen').scrollIntoView({behavior:'instant',block:'start'}); 1"


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "docs/index.html" in x.get("url", "")), None)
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

        await asyncio.sleep(1.5)
        before = await call(JS)
        print("载入:", json.dumps(before, ensure_ascii=False))

        await call(JS_CLICK, raw=True)
        await asyncio.sleep(3.2)
        after = await call(JS)
        print("播放:", json.dumps(after, ensure_ascii=False))

        await call(JS_SCROLL, raw=True)
        await asyncio.sleep(0.6)
        cid += 1
        await ws.send(json.dumps({"id": cid, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == cid:
                p = OUT / "embed-demo.png"
                p.write_bytes(base64.b64decode(m["result"]["data"]))
                print(f"截图: {p}")
                break

        checks = {
            "iframe 已加载": before["innerReady"],
            "等比缩放生效": bool(before["transform"]) and before["transform"] != "none",
            "点击后音频在播": after["audioPaused"] is False and after["audioTime"] > before["audioTime"],
            "hero 点云有内容": after["heroLit"] > 2000,
        }
        print()
        for k, v in checks.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print(f"  hero 亮像素 {before['heroLit']} → {after['heroLit']}；音频 {before['audioTime']}s → {after['audioTime']}s")
        ok = all(checks.values())
        print("RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
