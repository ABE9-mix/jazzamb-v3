# -*- coding: utf-8 -*-
"""演示窗两层阴影取证：读计算样式 + 截深浅两版。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9470
OUT = Path(r"F:\Audio\jazzamb-v3\data")

JS = r"""
(() => {
  const f = document.getElementById('demoFrame');
  const cs = getComputedStyle(f);
  return JSON.stringify({
    theme: document.documentElement.dataset.theme,
    boxShadow: cs.boxShadow,
    radius: cs.borderRadius
  });
})()
"""
JS_SCROLL = "document.getElementById('listen').scrollIntoView({behavior:'instant',block:'center'}); 1"
JS_TOGGLE = "document.getElementById('themeToggle').click(); 1"


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "docs/index.html" in x.get("url", "")), None)
    if not t:
        print("找不到页面")
        return 2
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    return m["result"]

        async def eval_js(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            v = r.get("result", {}).get("value")
            return json.loads(v) if isinstance(v, str) else v

        async def shot(name):
            r = await send("Page.captureScreenshot", {"format": "png"})
            p = OUT / name
            p.write_bytes(base64.b64decode(r["data"]))
            return p

        await asyncio.sleep(1.5)
        await eval_js(JS_SCROLL)
        await asyncio.sleep(0.5)

        dark = await eval_js(JS)
        print("深色:", json.dumps(dark, ensure_ascii=False))
        print("  截图", await shot("frame-dark.png"))

        await eval_js(JS_TOGGLE)
        await asyncio.sleep(1.2)
        light = await eval_js(JS)
        print("浅色:", json.dumps(light, ensure_ascii=False))
        print("  截图", await shot("frame-light.png"))

        ok = ("0px 3px 0px" in dark["boxShadow"] and "76px" in dark["boxShadow"]
              and "0px 3px 0px" in light["boxShadow"] and "76px" in light["boxShadow"])
        print()
        print("RESULT:", "PASS — 两层阴影（硬 + 软）" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
