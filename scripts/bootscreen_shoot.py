# -*- coding: utf-8 -*-
"""boothero 启动屏验收：CDP 驱动 Edge headless（调试端口 9626），限速后截启动屏 / 退出中间态 / release 后页面。
用法: python scripts/bootscreen_shoot.py
前置: 5511 http.server 已起；Edge headless 9626 已起（profile %TEMP%\edge-boothero）。
"""
import asyncio, base64, json, time, urllib.request
from pathlib import Path

OUT = Path(r"F:\Audio\jazzamb-v3\data\m3site")
BASE = "http://127.0.0.1:5511/index.html"
CDP = "http://127.0.0.1:9626"
EVENTS = []


async def main():
    tabs = json.loads(urllib.request.urlopen(CDP + "/json", timeout=10).read())
    page = next(t for t in tabs if t.get("type") == "page")
    import websockets
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
        st = {"id": 0}

        async def send(method, params=None):
            st["id"] += 1
            mid = st["id"]
            await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mid:
                    if "error" in m:
                        raise RuntimeError("%s: %s" % (method, m["error"]))
                    return m.get("result", {})
                if "method" in m:
                    EVENTS.append(m)

        async def ev(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
            if "exceptionDetails" in r:
                return {"__err": str(r["exceptionDetails"])[:400]}
            return r.get("result", {}).get("value")

        async def shot(name):
            r = await send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
            (OUT / name).write_bytes(base64.b64decode(r["data"]))
            print("shot", name)

        async def metrics(w, h, mobile=False):
            await send("Emulation.setDeviceMetricsOverride", {
                "width": w, "height": h, "deviceScaleFactor": 1, "mobile": mobile,
            })

        async def throttle(on=True):
            await send("Network.enable")
            await send("Network.setCacheDisabled", {"cacheDisabled": True})
            await send("Network.emulateNetworkConditions", {
                "offline": False,
                "latency": 150 if on else 0,
                "downloadThroughput": int(1.2 * 1024 * 1024 / 8) if on else -1,
                "uploadThroughput": int(1.2 * 1024 * 1024 / 8) if on else -1,
            })

        await send("Page.enable")
        await send("Runtime.enable")
        await send("Log.enable")

        # ---------- A: 1440x900 启动屏（限速留住） ----------
        await metrics(1440, 900, False)
        await throttle(True)
        t0 = time.time()
        await send("Page.navigate", {"url": BASE + "?force3d=1&boothero=1&t=%d" % int(t0 * 1000)})
        # wait for boot screen present
        for _ in range(200):
            await asyncio.sleep(0.1)
            v = await ev("!!document.getElementById('bootScreen')")
            if v:
                break
        print("boot appears at %.2fs" % (time.time() - t0))
        for _ in range(300):
            await asyncio.sleep(0.1)
            if await ev("!!window.__bootHero"):
                break
        print("boot script ready at %.2fs" % (time.time() - t0))
        # wait some until entry animation mostly done but before cap
        await asyncio.sleep(1.9)
        s = await ev("""JSON.stringify({rs:document.readyState, boot:!!document.getElementById('bootScreen'),
          done:!!document.getElementById('bootScreen')&&document.getElementById('bootScreen').classList.contains('is-done'),
          lock:document.documentElement.classList.contains('boot-lock'), amp:document.getElementById('stage').dataset.amp,
          sw:innerWidth, sh:innerHeight, sy:scrollY,
          sl: (()=>{const e=document.querySelector('.boot-slogan');if(!e)return null;const r=e.getBoundingClientRect();return {x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height),fs:getComputedStyle(e).fontSize,lh:getComputedStyle(e).lineHeight}})(),
          chars:document.querySelectorAll('.boot-ch').length})""")
        print("BOOTSTATE", s)
        print("HEROSTATE", await ev("JSON.stringify(window.__bootHero && window.__bootHero.getState())"))
        await shot("boothero-1440.png")

        w = await ev("""(()=>{const e=new WheelEvent('wheel',{deltaY:600,deltaMode:0,bubbles:true,cancelable:true});const r=window.dispatchEvent(e);return JSON.stringify({dp:e.defaultPrevented,ret:r,sy:Math.round(scrollY)})})()""")
        print("WHEEL_LOCKED", w)

        # exit mid-state: click skip, wait 300ms, shot
        await ev("window.__t0=performance.now(); window.__removedAt=0; new MutationObserver(function(){ if(!document.getElementById('bootScreen')) window.__removedAt=performance.now(); }).observe(document.body,{childList:true,subtree:true}); 1")
        click_t = time.time()
        print("CLICK_IMMEDIATE", await ev("(()=>{document.getElementById('bootSkip').click(); return JSON.stringify({lock:document.documentElement.classList.contains('boot-lock'), done:document.getElementById('bootScreen').classList.contains('is-done'), exists:!!document.getElementById('bootScreen')})})()"))
        await asyncio.sleep(0.28)
        await shot("boothero-exit-1440.png")
        s2 = await ev("""JSON.stringify({boot:!!document.getElementById('bootScreen'),
            done:!!document.getElementById('bootScreen')&&document.getElementById('bootScreen').classList.contains('is-done'),
            lock:document.documentElement.classList.contains('boot-lock'),
            op: (()=>{const e=document.getElementById('bootScreen');return e?getComputedStyle(e).opacity:null})()})""")
        print("MIDSTATE", s2)
        # wait for removal
        for _ in range(100):
            await asyncio.sleep(0.05)
            if not await ev("!!document.getElementById('bootScreen')"):
                print("removed at %.0fms after click" % ((time.time() - click_t) * 1000))
                break
        await asyncio.sleep(0.4)
        print("REMOVED_MS", await ev("Math.round(window.__removedAt - window.__t0)"))
        print("AFTER", await ev("JSON.stringify({boot:!!document.getElementById('bootScreen'),lock:document.documentElement.classList.contains('boot-lock'),sy:Math.round(scrollY),h:innerHeight,doc:document.documentElement.scrollHeight, vis:getComputedStyle(document.getElementById('stage')).visibility, st: window.__bootHero && window.__bootHero.getState()})"))
        await shot("boothero-after-1440.png")

        # wheel after release: dispatch wheel -> progress should snap to ~.46
        await ev("""(()=>{const e=new WheelEvent('wheel',{deltaY:300,deltaMode:0,bubbles:true,cancelable:true});window.dispatchEvent(e);return e.defaultPrevented})()""")
        await asyncio.sleep(1.4)
        print("WHEEL_AFTER", await ev("JSON.stringify({p: window.__jukeStage ? +window.__jukeStage.getProgress().toFixed(2):null, sy:Math.round(scrollY)})"))

        # ---------- B: 390x844 ----------
        await metrics(390, 844, True)
        await throttle(True)
        t0 = time.time()
        await send("Page.navigate", {"url": BASE + "?force3d=1&boothero=2&t=%d" % int(t0 * 1000)})
        for _ in range(200):
            await asyncio.sleep(0.1)
            if await ev("!!document.getElementById('bootScreen')"):
                break
        print("boot appears 390 at %.2fs" % (time.time() - t0))
        for _ in range(300):
            await asyncio.sleep(0.1)
            if await ev("!!window.__bootHero"):
                break
        print("boot script ready 390 at %.2fs" % (time.time() - t0))
        await asyncio.sleep(1.9)
        print("BOOTSTATE390", await ev("""JSON.stringify({sw:innerWidth,sh:innerHeight,
          swd:document.documentElement.scrollWidth,
          sl:(()=>{const e=document.querySelector('.boot-slogan');const r=e.getBoundingClientRect();return {x:Math.round(r.x),w:Math.round(r.width),h:Math.round(r.height),fs:getComputedStyle(e).fontSize,right:Math.round(r.right)}})(),
          lines:[...document.querySelectorAll('.boot-line')].map(e=>{const r=e.getBoundingClientRect();return [Math.round(r.width),Math.round(r.height)]})})"""))
        await shot("boothero-390.png")
        await ev("document.getElementById('bootSkip').click(), 'clicked'")
        await asyncio.sleep(0.28)
        await shot("boothero-exit-390.png")
        await asyncio.sleep(1.2)
        print("AFTER390", await ev("JSON.stringify({boot:!!document.getElementById('bootScreen'),lock:document.documentElement.classList.contains('boot-lock'),doc:document.documentElement.scrollHeight})"))
        await shot("boothero-after-390.png")

        # ---------- C: fallback=1 快速 release ----------
        await throttle(False)
        await metrics(1440, 900, False)
        t0 = time.time()
        await send("Page.navigate", {"url": BASE + "?fallback=1&boothero=3&t=%d" % int(t0 * 1000)})
        rel = None
        for _ in range(200):
            await asyncio.sleep(0.05)
            if await ev("!!document.getElementById('bootScreen')"):
                break
        for _ in range(200):
            await asyncio.sleep(0.05)
            if not await ev("!!document.getElementById('bootScreen')"):
                rel = time.time() - t0
                break
        print("FALLBACK release at %.2fs" % (rel if rel is not None else -1))

        # ---------- D: ?p=0.92 deep link -> no boot screen ----------
        t0 = time.time()
        await send("Page.navigate", {"url": BASE + "?force3d=1&p=0.92&boothero=4&t=%d" % int(t0 * 1000)})
        for _ in range(200):
            await asyncio.sleep(0.1)
            if await ev("document.readyState === 'complete'"):
                break
        await asyncio.sleep(1.0)
        print("DEEPLINK", await ev("JSON.stringify({boot:!!document.getElementById('bootScreen'),lock:document.documentElement.classList.contains('boot-lock'),p:window.__jukeStage?+window.__jukeStage.getProgress().toFixed(2):null,sy:Math.round(scrollY)})"))

        # ---------- E: 不限速 force3d：从 ready 到 release 的耗时 ----------
        t0 = time.time()
        await send("Page.navigate", {"url": BASE + "?force3d=1&boothero=5&t=%d" % int(t0 * 1000)})
        released_at = None
        for _ in range(400):
            await asyncio.sleep(0.1)
            v = await ev("""JSON.stringify({boot:!!document.getElementById('bootScreen'),lock:document.documentElement.classList.contains('boot-lock'),amp:document.getElementById('stage').dataset.amp})""")
            o = json.loads(v)
            if not o["boot"] and not o["lock"] and released_at is None:
                released_at = time.time() - t0
                print("NORMAL release(+remove) at %.2fs" % released_at, o)
                break
        print("E_AMP", await ev("document.getElementById('stage').dataset.amp"))

        # console errors collected
        errs = []
        for m in EVENTS:
            if m.get("method") == "Runtime.exceptionThrown":
                errs.append(str(m["params"].get("exceptionDetails", {}))[:300])
            if m.get("method") == "Log.entryAdded" and m["params"]["entry"].get("level") == "error":
                errs.append(m["params"]["entry"].get("text", "")[:300])
            if m.get("method") == "Runtime.consoleAPICalled" and m["params"].get("type") == "error":
                errs.append(str(m["params"].get("args", []))[:300])
        print("CONSOLE_ERRORS", len(errs))
        for e in errs[:20]:
            print("  ", e)


asyncio.run(main())

