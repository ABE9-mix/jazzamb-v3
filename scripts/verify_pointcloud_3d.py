# -*- coding: utf-8 -*-
"""三维管线自检：喂真三维点云（环面），验证深度/透视/相机旋转。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9412
OUT = Path(r"F:\Audio\jazzamb-v3\data")


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "_pc3d" in x.get("url", "")), None)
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

        await asyncio.sleep(1.6)
        stat = json.loads(await call("Runtime.evaluate",
                                     {"expression": "JSON.stringify(window.__stat)", "returnByValue": True}))
        print("三维点云统计:", json.dumps(stat, ensure_ascii=False))

        for yaw, name in ((0.0, "yaw0"), (1.3, "yaw1_3")):
            await call("Runtime.evaluate", {"expression": f"window.__pc.camera.yaw = {yaw}; 1"})
            await asyncio.sleep(0.5)
            shot = await call("Page.captureScreenshot", {"format": "png"}, raw=True)
            p = OUT / f"pc3d-{name}.png"
            p.write_bytes(base64.b64decode(shot["data"]))
            print("  截图", p.name)

        ok = stat["sizeMax"] > stat["sizeMin"] * 1.15
        print()
        print(f"  深度跨度 {stat['depthMin']} → {stat['depthMax']}")
        print(f"  投影尺寸 {stat['sizeMin']} → {stat['sizeMax']} → {'有透视' if ok else '无透视'}")
        print("RESULT:", "PASS — 三维管线可用" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
