# -*- coding: utf-8 -*-
"""在 9631 的当前页上 eval 一个 JS 表达式并打印结果。用法: python scripts/lod_eval_now.py "<expr>" """
import asyncio
import json
import sys
import urllib.request

import websockets


async def main(expr):
    tabs = json.loads(urllib.request.urlopen("http://127.0.0.1:9631/json/list", timeout=5).read())
    tab = [t for t in tabs if t.get("type") == "page" and not str(t.get("url", "")).startswith("edge://")][0]
    async with websockets.connect(tab["webSocketDebuggerUrl"], max_size=None) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                  "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == 1:
                print(json.dumps(m.get("result", {}).get("result", {}).get("value"), ensure_ascii=False)[:5000])
                break


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
