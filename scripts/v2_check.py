# -*- coding: utf-8 -*-
"""验收：hero 一屏 + 滚动吸附 + 试听区布局 + 模型联动。"""
import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9497
OUT = Path(r"F:\Audio\jazzamb-v3\data")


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
                    errors.append(json.dumps(m["params"]["exceptionDetails"], ensure_ascii=False)[:400])
                if m.get("id") == mine:
                    return m["result"]

        async def ev(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            v = r.get("result", {}).get("value")
            return v

        async def shot(name):
            r = await send("Page.captureScreenshot", {"format": "png"})
            (OUT / name).write_bytes(base64.b64decode(r["data"]))

        await send("Runtime.enable")
        await asyncio.sleep(2.5)

        print("layout1:", await ev("""JSON.stringify({
          ih: innerHeight, sw: innerWidth,
          heroH: document.querySelector('.hero').offsetHeight,
          stageH: document.querySelector('.hero-stage').offsetHeight,
          scrollH: document.documentElement.scrollHeight,
          listenTop: document.getElementById('listen').offsetTop
        })"""))
        await shot("v2-top.png")

        # 滚到 listen
        await ev('document.getElementById("listen").scrollIntoView({behavior:"instant"}); 1')
        await asyncio.sleep(1.5)
        print("listen rect:", await ev("""JSON.stringify((()=>{
          const g=document.querySelector('.listen-grid').getBoundingClientRect();
          const f=document.getElementById('demoFrame').getBoundingClientRect();
          const a=document.querySelector('.listen-amp').getBoundingClientRect();
          const c=document.getElementById('listenAmpCanvas').getBoundingClientRect();
          return {g:[Math.round(g.left),Math.round(g.top),Math.round(g.width),Math.round(g.height)],
            frame:[Math.round(f.left),Math.round(f.top),Math.round(f.width),Math.round(f.height)],
            amp:[Math.round(a.left),Math.round(a.top),Math.round(a.width),Math.round(a.height)],
            canvas:[Math.round(c.width),Math.round(c.height)]};
        })())"""))
        print("demo hook:", await ev("JSON.stringify(document.getElementById('demoIframe').contentWindow.__jukeDemo ? {v:document.getElementById('demoIframe').contentWindow.__jukeDemo.volume, r:document.getElementById('demoIframe').contentWindow.__jukeDemo.running, a:document.getElementById('demoIframe').contentWindow.__jukeDemo.atmosphere} : null)"))
        print("listenAmp:", await ev("JSON.stringify({exists: typeof listenAmp, knob: listenAmp && listenAmp._debug && listenAmp._debug.parts.knob ? +listenAmp._debug.parts.knob.rotation.y.toFixed(3) : null, btns: listenAmp && listenAmp._debug ? listenAmp._debug.parts.buttons.length : 0, atmo: listenAmp && listenAmp._debug ? listenAmp._debug.parts.atmo : null})"))
        await shot("v2-listen.png")

        # 改音量 → 旋钮
        await ev("""(()=>{const w=document.getElementById('demoIframe').contentWindow; const s=w.document.getElementById('volume'); s.value=30; s.dispatchEvent(new w.Event('input',{bubbles:true})); return 1;})()""")
        await asyncio.sleep(1.2)
        print("after vol 30:", await ev("JSON.stringify({demoVol: document.getElementById('demoIframe').contentWindow.__jukeDemo.volume, knob: +listenAmp._debug.parts.knob.rotation.y.toFixed(3), knobTarget: +listenAmp._debug.parts.knobTarget.toFixed(3)})"))

        # 改气氛 → 按键
        await ev("""(()=>{const w=document.getElementById('demoIframe').contentWindow; const el=w.document.querySelector('[data-mood="night"]'); if(el) el.click(); return !!el;})()""")
        await asyncio.sleep(1.0)
        print("after night:", await ev("JSON.stringify({atmoDemo: document.getElementById('demoIframe').contentWindow.__jukeDemo.atmosphere, atmo: listenAmp._debug.parts.atmo})"))

        # 播放 → 灯
        await ev("document.getElementById('demoIframe').contentWindow.document.getElementById('btnPlay').click(); 1")
        await asyncio.sleep(1.5)
        print("after play:", await ev("JSON.stringify({running: document.getElementById('demoIframe').contentWindow.__jukeDemo.running, glow: +listenAmp._debug.parts.glow.toFixed(2), em0: +listenAmp._debug.parts.buttons.map(b=>+b.mat.emissiveIntensity.toFixed(2))})"))

        await shot("v2-listen-active.png")
        print("errors:", len(errors), errors[:3])


asyncio.run(main())
