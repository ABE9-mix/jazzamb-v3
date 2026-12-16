# -*- coding: utf-8 -*-
"""诊断：逐级关闭 pass，看哪个把 canvas alpha 弄脏。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9482

JS = r"""
(async () => {
  const a = window.__heroAmp;
  if (!a) return JSON.stringify({err: 'no heroAmp'});
  const dbg = a._debug;
  const c = document.getElementById('heroAmpCanvas');
  const gl = c.getContext('webgl2') || c.getContext('webgl');
  const read = () => {
    const p = new Uint8Array(4);
    gl.readPixels(3, 3, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, p);
    return Array.from(p);
  };
  const snap = () => {
    dbg.composer.render();
    return read();
  };
  const out = {};
  out.all = snap();
  dbg.bloom.enabled = false;
  out.noBloom = snap();
  dbg.gtao.enabled = false;
  out.noBlomNoGtao = snap();
  dbg.bloom.enabled = true;
  dbg.gtao.enabled = true;
  return JSON.stringify(out);
})()
"""


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        # reload first
        await ws.send(json.dumps({"id": 100, "method": "Page.reload", "params": {"ignoreCache": True}}))
        await asyncio.sleep(5)
        await ws.send(json.dumps({"id": 101, "method": "Runtime.evaluate",
                                  "params": {"expression": JS, "awaitPromise": True, "returnByValue": True}}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == 101:
                print(m["result"]["result"].get("value") or json.dumps(m["result"])[:500])
                break


asyncio.run(main())
