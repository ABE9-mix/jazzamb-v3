# -*- coding: utf-8 -*-
"""hero3d 调试：控制台错误 + canvas alpha + 尺寸。"""
import asyncio
import json
import urllib.request
import sys

import websockets

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9482

JS = r"""
(() => {
  const c = document.getElementById('heroAmpCanvas');
  if (!c) return JSON.stringify({err:'no canvas'});
  const r = c.getBoundingClientRect();
  const gl = c.getContext('webgl2') || c.getContext('webgl');
  return JSON.stringify({
    css: [Math.round(r.width), Math.round(r.height)],
    px: [c.width, c.height],
    box: [Math.round(r.left), Math.round(r.top)],
    cls: document.getElementById('heroAmp').className
  });
})()
"""


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    if not t:
        print("no page tab:", [x.get("url") for x in tabs])
        return
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def call(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("method") == "Runtime.exceptionThrown":
                    print("EXC:", json.dumps(m["params"]["exceptionDetails"], ensure_ascii=False)[:500])
                if m.get("method") == "Runtime.consoleAPICalled":
                    args = m["params"].get("args", [])
                    txt = " ".join(str(a.get("value", a.get("description", ""))) for a in args)[:300]
                    print("CONSOLE", m["params"].get("type"), ":", txt)
                if m.get("id") == mine:
                    return m["result"]

        await call("Runtime.enable")
        await call("Log.enable")
        await asyncio.sleep(0.3)
        r = await call("Runtime.evaluate", {"expression": JS, "returnByValue": True})
        print(json.dumps(json.loads(r["result"]["value"]), ensure_ascii=False))
        await asyncio.sleep(4)


asyncio.run(main())
