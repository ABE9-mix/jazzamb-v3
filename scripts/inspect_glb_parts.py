# -*- coding: utf-8 -*-
"""检查 GLB：网格名称 / 材质 / 世界包围盒（找旋钮、灯条、按钮）。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9496

JS = r"""
(() => {
  const dbg = window.__heroAmp && window.__heroAmp._debug;
  if (!dbg) return JSON.stringify({err: 'no debug'});
  const THREE = null;
  const out = [];
  dbg.scene.traverse((o) => {
    if (!o.isMesh) return;
    if (!o.geometry) return;
    o.geometry.computeBoundingBox();
    const bb = o.geometry.boundingBox;
    // 用矩阵把局部 bbox 中心转到世界（简单用 o.getWorldPosition 近似 + 尺寸）
    const center = bb.getCenter(new (bb.min.constructor)());
    const size = bb.getSize(new (bb.min.constructor)());
    const wp = o.getWorldPosition(new (bb.min.constructor)());
    out.push({
      name: o.name,
      mat: o.material && o.material.name,
      preset: o.material && o.material.userData && o.material.userData.mat ? o.material.userData.mat.preset : (o.material && o.material.userData && Object.keys(o.material.userData).slice(0,3)),
      c: [ +(center.x + wp.x).toFixed(3), +(center.y + wp.y).toFixed(3), +(center.z + wp.z).toFixed(3) ],
      s: [ +size.x.toFixed(3), +size.y.toFixed(3), +size.z.toFixed(3) ],
      seg: o.geometry.attributes.position ? o.geometry.attributes.position.count : 0
    });
  });
  return JSON.stringify(out);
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
                v = m["result"]["result"].get("value")
                data = json.loads(v)
                data.sort(key=lambda d: (d.get("mat") or "", d.get("name") or ""))
                for d in data:
                    print(d)
                print("total", len(data))
                break


asyncio.run(main())
