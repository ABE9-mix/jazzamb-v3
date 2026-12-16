# -*- coding: utf-8 -*-
"""读 canvas 默认帧缓冲的 alpha：确认 EffectComposer 是否破坏了透明通道。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9482

JS = r"""
new Promise((resolve) => {
  requestAnimationFrame(() => {
    const c = document.getElementById('heroAmpCanvas');
    const gl = c.getContext('webgl2') || c.getContext('webgl');
    const out = {};
    const p = new Uint8Array(4);
    // 找一个空白角落 + 中间一点
    gl.readPixels(3, 3, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, p); out.corner = Array.from(p);
    gl.readPixels(Math.floor(c.width / 2), Math.floor(c.height / 2), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, p); out.center = Array.from(p);
    out.drawingBufferSize = [gl.drawingBufferWidth, gl.drawingBufferHeight];
    out.attrs = gl.getContextAttributes();
    resolve(JSON.stringify(out));
  });
})
"""


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                  "params": {"expression": JS, "awaitPromise": True, "returnByValue": True}}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == 1:
                print(json.dumps(m["result"], ensure_ascii=False)[:1000])
                break


asyncio.run(main())
