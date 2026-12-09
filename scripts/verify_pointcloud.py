# -*- coding: utf-8 -*-
"""点云聚合过程取证：重载页面后按时间点连拍。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9413
OUT = Path(r"F:\Audio\jazzamb-v3\data")
# (标签, 距重载的秒数)
STAGES = [("scatter", 0.10), ("gathering", 0.55), ("settling", 1.10), ("settled", 2.60)]


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "_pctest" in x.get("url", "")), None)
    if not t:
        print("找不到测试页")
        return 2
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def call(method, params=None, raw=False):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    return m["result"] if raw else m["result"].get("result", {}).get("value")

        await call("Page.enable")
        await call("Runtime.enable")
        await call("Page.reload", {"ignoreCache": True})
        await asyncio.sleep(0.35)   # 等脚本执行

        t0 = asyncio.get_event_loop().time()
        for label, at in STAGES:
            now = asyncio.get_event_loop().time() - t0
            if at > now:
                await asyncio.sleep(at - now)
            info = json.loads(await call("Runtime.evaluate",
                                         {"expression": "JSON.stringify(window.__pc || {})",
                                          "returnByValue": True}))
            shot = await call("Page.captureScreenshot", {"format": "png"}, raw=True)
            p = OUT / f"pc-{label}.png"
            p.write_bytes(base64.b64decode(shot["data"]))
            print(f"{label:10s} t={at:.2f}s  progress={info.get('progress', 0):.2f}  "
                  f"count={info.get('count', 0)}  -> {p.name}")
        return 0


raise SystemExit(asyncio.run(main()))
