# -*- coding: utf-8 -*-
"""读 context attributes + 当前帧角落 alpha。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9485

JS = r"""
new Promise((resolve) => {
  const c = document.getElementById('heroAmpCanvas');
  const gl = c.getContext('webgl2') || c.getContext('webgl');
  requestAnimationFrame(() => {
    // 等一帧（页面自己在 rAF 里 render）
    requestAnimationFrame(() => {
      const p = new Uint8Array(4);
      gl.readPixels(40, 40, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, p);
      const q = new Uint8Array(4);
      gl.readPixels(Math.floor(c.width/2), Math.floor(c.height/2), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, q);
      resolve(JSON.stringify({
        attrs: gl.getContextAttributes(),
        corner: Array.from(p),
        center: Array.from(q),
        dims: [c.width, c.height]
      }));
    });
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
                print(m["result"]["result"].get("value") or json.dumps(m["result"])[:400])
                break


asyncio.run(main())
