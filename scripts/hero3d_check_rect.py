# -*- coding: utf-8 -*-
"""检查 hero-amp 位置/尺寸 + 最终 pass 的 uniform。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9485

JS = r"""
(() => {
  const a = document.getElementById('heroAmp');
  const c = document.getElementById('heroAmpCanvas');
  const r = a.getBoundingClientRect();
  const rc = c.getBoundingClientRect();
  const dbg = window.__heroAmp && window.__heroAmp._debug;
  let passes = null;
  if (dbg) {
    passes = dbg.composer.passes.map(p => p.constructor.name + ':' + (p.enabled ? 'on' : 'off') + (p.uniforms && p.uniforms.uGlowStrength ? ' glow=' + p.uniforms.uGlowStrength.value : ''));
  }
  return JSON.stringify({
    amp: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
    canvas: [Math.round(rc.left), Math.round(rc.top), Math.round(rc.width), Math.round(rc.height)],
    passes
  });
})()
"""


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": JS, "returnByValue": True}}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == 1:
                print(m["result"]["result"].get("value"))
                break


asyncio.run(main())
