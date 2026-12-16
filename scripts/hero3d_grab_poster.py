# -*- coding: utf-8 -*-
"""从当前 hero canvas 取一张透明底 PNG 作为加载兜底图（hero-amp-poster.webp 的源）。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9491
OUT = Path(r"F:\Audio\jazzamb-v3\data\hero-amp-poster.png")

JS = r"""
(() => {
  const a = window.__heroAmp._debug;
  // 隐藏浮动：让 model 停在原位（把 pivot 位置恢复 0），然后渲染一次再取图
  a.composer.render();
  const c = document.getElementById('heroAmpCanvas');
  return c.toDataURL('image/png');
})()
"""


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                  "params": {"expression": JS, "returnByValue": True}}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == 1:
                v = m["result"]["result"].get("value") or ""
                if v.startswith("data:image/png;base64,"):
                    OUT.write_bytes(base64.b64decode(v.split(",", 1)[1]))
                    print("saved", OUT, OUT.stat().st_size)
                else:
                    print("failed:", json.dumps(m["result"])[:400])
                break


asyncio.run(main())
