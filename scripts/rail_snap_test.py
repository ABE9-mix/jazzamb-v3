# -*- coding: utf-8 -*-
"""验证：右侧 rail 01–06 高亮/点击；滚轮吸附起步速度。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9537
OUT = Path(r"F:\Audio\jazzamb-v3\data\m3site")


async def main():
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "index.html" in x.get("url", "")), None)
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0
        errors = []

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("method") == "Runtime.exceptionThrown":
                    errors.append(json.dumps(m["params"]["exceptionDetails"], ensure_ascii=False)[:300])
                if m.get("id") == mine:
                    return m["result"]

        async def ev(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("value")

        await send("Runtime.enable")
        await send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        for i in range(50):
            await asyncio.sleep(1)
            if await ev("window.AmpAnim && window.AmpAnim.ready && window.__jukeStage"):
                break
        await asyncio.sleep(1.5)
        print("rail items:", await ev("JSON.stringify([...document.querySelectorAll('.rail-item')].map(b=>b.textContent.trim()))"))
        print("on top:", await ev("document.querySelector('.rail-item.is-on') && document.querySelector('.rail-item.is-on').textContent.trim()"))
        r = await send("Page.captureScreenshot", {"format": "png"})
        (OUT / "rail-top.png").write_bytes(base64.b64decode(r["data"]))

        # 滚到各个 section，看 rail 激活
        for sel in ["#mechanism", "#scenes", "#download"]:
            await ev("(function(){document.documentElement.style.scrollBehavior='auto';var el=document.querySelector('" + sel + "');window.scrollTo(0, Math.round(el.getBoundingClientRect().top + window.scrollY) + 80);window.dispatchEvent(new Event('scroll'));})()")
            await asyncio.sleep(1.2)
            print(sel, "-> rail on:", await ev("document.querySelector('.rail-item.is-on') && document.querySelector('.rail-item.is-on').textContent.trim()"))
            if sel == "#mechanism":
                r = await send("Page.captureScreenshot", {"format": "png"})
                (OUT / "rail-mechanism.png").write_bytes(base64.b64decode(r["data"]))

        # 点击 rail 05 → 应该滚到 scenes
        await ev("document.querySelector('.rail-item[data-rail=\"scenes\"]').click()")
        await asyncio.sleep(1.5)
        print("after click rail 05:", await ev("JSON.stringify({y:Math.round(scrollY), top:Math.round(document.querySelector('#scenes').getBoundingClientRect().top), on:(document.querySelector('.rail-item.is-on')||{}).textContent})"))

        # 回到顶部，测滚轮吸附起步
        await ev("document.documentElement.style.scrollBehavior='auto'; window.scrollTo(0,0); 1")
        await asyncio.sleep(0.6)
        rr = await send("Runtime.evaluate", {"expression": """new Promise(function(resolve){
          var log=[]; var t0=performance.now(); var n=0;
          window.dispatchEvent(new WheelEvent('wheel',{deltaY:120,deltaMode:0,bubbles:true,cancelable:true}));
          function tick(){
            log.push([Math.round(performance.now()-t0), Math.round(scrollY)]);
            if(n++<40) requestAnimationFrame(tick); else resolve(JSON.stringify(log));
          }
          requestAnimationFrame(tick);
        })""", "returnByValue": True, "awaitPromise": True})
        res = rr.get("result", {}).get("value")
        await asyncio.sleep(0.5)
        # 打印前几帧
        try:
            arr = json.loads(res)
            print("wheel probe (first 12):", arr[:12])
            print("final:", arr[-1] if arr else None)
        except Exception as e:
            print("probe parse fail", res[:200], e)
        print("errors:", len(errors), errors[:3])


asyncio.run(main())
