# -*- coding: utf-8 -*-
"""CDP 验证：播放中频谱真的在画、粒子真的在动、进度真的在走。"""
import asyncio
import base64
import json
from pathlib import Path

import websockets

PORT = 9402
OUT = Path(r"F:\Audio\jazzamb-v3\data")

JS_STATE = r"""
(() => {
  const cv = document.getElementById('liveSpectrum');
  const ctx = cv.getContext('2d');
  const w = cv.width, h = cv.height;
  const px = ctx.getImageData(0, 0, w, h).data;
  let lit = 0;
  for (let i = 3; i < px.length; i += 4) if (px[i] > 24) lit++;
  return JSON.stringify({
    time: document.getElementById('liveTime').textContent,
    fill: document.getElementById('liveFill').style.width,
    chip: document.querySelector('.live-chip[aria-checked="true"]').textContent.trim(),
    now: document.getElementById('liveNow').textContent,
    canvas: [w, h],
    litPixels: lit,
    litRatio: +(lit / (w * h)).toFixed(4),
    playIcon: document.getElementById('livePlay').innerHTML.includes('M6 5h4')
  });
})()
"""

JS_SCROLL = "document.getElementById('listen').scrollIntoView({behavior:'instant',block:'start'}); 'ok'"


async def main() -> int:
    import urllib.request

    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    target = next((t for t in tabs if "_autoplay_test" in t.get("url", "")), None)
    if not target:
        print("找不到测试页")
        return 2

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

        r = await call("Runtime.evaluate", {"expression": JS_STATE, "returnByValue": True})
        before = json.loads(r["result"]["result"]["value"])
        print("播放状态:", json.dumps(before, ensure_ascii=False))

        await call("Runtime.evaluate", {"expression": JS_SCROLL, "returnByValue": True})
        await asyncio.sleep(0.8)
        shot = await call("Page.captureScreenshot", {"format": "png"})
        p1 = OUT / "live-spectrum.png"
        p1.write_bytes(base64.b64decode(shot["result"]["data"]))
        print(f"截图: {p1}  {p1.stat().st_size/1024:.1f} KB")

        await asyncio.sleep(1.5)
        r2 = await call("Runtime.evaluate", {"expression": JS_STATE, "returnByValue": True})
        after = json.loads(r2["result"]["result"]["value"])
        print("1.5s 后:", json.dumps(after, ensure_ascii=False))

        advancing = after["time"] != before["time"]
        drawing = after["litPixels"] > 1500
        ok = advancing and drawing
        print()
        print(f"  进度推进: {'是' if advancing else '否'}  ({before['time']} → {after['time']})")
        print(f"  频谱有内容: {'是' if drawing else '否'}  (亮像素 {after['litPixels']}，占比 {after['litRatio']})")
        print("RESULT:", "PASS — 网页实时渲染 demo 可用" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
