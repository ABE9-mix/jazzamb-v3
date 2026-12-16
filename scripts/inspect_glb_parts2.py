# -*- coding: utf-8 -*-
"""GLB 部件世界坐标包围盒（用 matrixWorld 变换局部盒），帮助找旋钮/灯条/按键。"""
import asyncio
import json
import urllib.request

import websockets

PORT = 9496

JS = r"""
(() => {
  const dbg = window.__heroAmp._debug;
  const out = [];
  dbg.scene.traverse((o) => {
    if (!o.isMesh || !o.geometry) return;
    o.geometry.computeBoundingBox();
    const bb = o.geometry.boundingBox;
    const V = bb.min.constructor;
    let minx=1e9,miny=1e9,minz=1e9,maxx=-1e9,maxy=-1e9,maxz=-1e9;
    const v = new V();
    for (const x of [bb.min.x, bb.max.x]) for (const y of [bb.min.y, bb.max.y]) for (const z of [bb.min.z, bb.max.z]) {
      v.set(x,y,z).applyMatrix4(o.matrixWorld);
      minx=Math.min(minx,v.x); maxx=Math.max(maxx,v.x);
      miny=Math.min(miny,v.y); maxy=Math.max(maxy,v.y);
      minz=Math.min(minz,v.z); maxz=Math.max(maxz,v.z);
    }
    out.push({
      n: o.name,
      p: o.material && o.material.userData && o.material.userData.mat ? o.material.userData.mat.preset : '',
      c: [ +((minx+maxx)/2).toFixed(3), +((miny+maxy)/2).toFixed(3), +((minz+maxz)/2).toFixed(3) ],
      s: [ +(maxx-minx).toFixed(3), +(maxy-miny).toFixed(3), +(maxz-minz).toFixed(3) ],
      v: o.geometry.attributes.position.count,
      par: o.parent ? o.parent.name : ''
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
                data = json.loads(m["result"]["result"]["value"])
                data.sort(key=lambda d: -d["s"][0] * d["s"][1])
                for d in data:
                    print("%-16s %-14s c=%s s=%s v=%d" % (d["n"], d["p"], d["c"], d["s"], d["v"]))
                break


asyncio.run(main())
