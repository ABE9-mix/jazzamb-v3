# -*- coding: utf-8 -*-
"""重新抓 poster（当前 dpr 1.5 → 1260×504），并重置滚动。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9495
OUT = Path(r"F:\Audio\jazzamb-v3\data\hero-amp-poster.png")

JS = r"""
(() => {
  window.scrollTo({top: 0, behavior: 'instant'});
  return 1;
})()
"""

GRAB = r"""
(() => {
  const a = window.__heroAmp._debug;
  a.composer.render();
  const c = document.getElementById('heroAmpCanvas');
  return JSON.stringify({w: c.width, h: c.height, data: c.toDataURL('image/png')});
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
            await ws.send(json.dumps({"id": cid, "method": "Runtime.evaluate",
                                      "params": {"expression": expr, "returnByValue": True}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == cid:
                    return m["result"].get("result", {}).get("value")

        await ev(JS)
        await asyncio.sleep(2.5)
        v = await ev(GRAB)
        d = json.loads(v)
        print("canvas", d["w"], d["h"])
        if d["data"].startswith("data:image/png;base64,"):
            OUT.write_bytes(base64.b64decode(d["data"].split(",", 1)[1]))
            print("saved", OUT, OUT.stat().st_size)


asyncio.run(main())
