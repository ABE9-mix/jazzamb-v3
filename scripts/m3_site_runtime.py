# -*- coding: utf-8 -*-
"""M3 介绍页运行时验收（轻量：无 WebGL 渲染负担下的滚动导航 + frameFor 映射 + 场景落点 + 降级）。"""
import asyncio, base64, functools, http.server, json, shutil, socket, subprocess, sys, tempfile, threading, urllib.request
from pathlib import Path
import websockets

ROOT = Path(r"F:\Audio\jazzamb-v3"); DOCS = ROOT / "docs"; OUT = ROOT / "data" / "m3site"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception: pass

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    wp, dp = free_port(), free_port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", wp), functools.partial(H, directory=str(DOCS)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    prof = tempfile.mkdtemp(prefix="juke_m3r_")
    proc = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={dp}", f"--user-data-dir={prof}",
        "--no-first-run", "--no-default-browser-check", "--hide-scrollbars", "--mute-audio", "--enable-unsafe-swiftshader",
        "--use-angle=swiftshader", "--window-size=1440,900", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    page = None
    for _ in range(60):
        try:
            tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{dp}/json", timeout=3).read())
            page = next((t for t in tabs if t.get("type") == "page"), None)
            if page: break
        except Exception: pass
        await asyncio.sleep(0.3)
    base = f"http://127.0.0.1:{wp}/index.html"
    errors = []
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0
        def collect(m):
            if m.get("method") == "Runtime.exceptionThrown":
                d = m.get("params", {}).get("exceptionDetails", {})
                errors.append(((d.get("text") or "") + " " + ((d.get("exception") or {}).get("description") or ""))[:300])
            if m.get("method") == "Runtime.consoleAPICalled" and m.get("params", {}).get("type") in ("error", "assert"):
                errors.append("console.error: " + " ".join(str(a.get("value", a.get("description", ""))) for a in m["params"].get("args", []))[:300])
        async def send(method, params=None):
            nonlocal cid
            cid += 1; mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == mine:
                    if "error" in m: raise RuntimeError(f"{method}: {m['error']}")
                    return m.get("result", {})
                collect(m)
        async def ev(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
            res = r.get("result", {})
            if res.get("subtype") == "error": raise RuntimeError(res.get("description", "eval error"))
            return res.get("value")
        async def nav(url, wait_ready=True):
            await send("Page.navigate", {"url": url})
            for _ in range(80):
                await asyncio.sleep(0.2)
                try:
                    st = await ev("(() => { const s = window.__jukeStage; return s ? JSON.stringify({ready: s.getFrame().ready, failed: s.getFrame().failed}) : '' })()")
                    if st:
                        o = json.loads(st)
                        if (not wait_ready) or o["ready"] or o["failed"]: return
                except Exception: pass
        await send("Page.enable"); await send("Runtime.enable"); await send("Network.enable")

        # 1) pure p -> frame table
        await send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        await send("Network.setBlockedURLs", {"urls": ["*amp-anim.js*"]})   # 降级模式：无 WebGL 负担，滚动/场景逻辑相同
        await nav(base)
        table = await ev("JSON.stringify([0,0.04,0.08,0.12,0.16,0.20,0.24,0.28,0.32,0.36,0.40,0.46,0.50,0.56,0.60,0.64,0.70,0.76,0.80,0.84,0.88,0.92,0.96,1].map(p => [p, +window.__jukeStage.frameFor(p).toFixed(2)]))")
        print("FRAME TABLE:", table)
        # 2) scene landing points via ?p=
        land = []
        for p in [0.0, 0.20, 0.36, 0.46, 0.55, 0.56, 0.70, 0.84, 0.92, 1.0]:
            await nav(f"{base}?p={p}", wait_ready=False)
            await asyncio.sleep(0.55)
            o = json.loads(await ev("JSON.stringify({p: +window.__jukeStage.getProgress().toFixed(3), scene: document.body.dataset.scene, target: +window.__jukeStage.getFrame().target.toFixed(2), shown: +window.__jukeStage.getFrame().shown.toFixed(2), rail: (document.querySelector('.rail-labels .is-on')||{}).textContent||'', nav: (document.querySelector('.nav-links .is-active')||{}).textContent||'', y: Math.round(scrollY)})"))
            land.append(o)
            print("LAND p=%s ->" % p, json.dumps(o, ensure_ascii=False))
        # 3) click navigation in fallback mode (prefers-reduced-motion => goto uses instant scroll, deterministic)
        await send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
        await nav(base, wait_ready=False); await asyncio.sleep(0.4)
        async def click(sel, wait=0.5):
            await ev(f"document.querySelector({json.dumps(sel)}).click()")
            await asyncio.sleep(wait)
            return json.loads(await ev("JSON.stringify({y: Math.round(scrollY), p: +window.__jukeStage.getProgress().toFixed(3), scene: document.body.dataset.scene, nav: (document.querySelector('.nav-links .is-active')||{}).textContent||''})"))
        clicks = {}
        clicks["scroll-cue"] = await click(".scroll-cue")
        clicks["nav-listen"] = await click('.nav-links a[data-goto="listen"]')
        clicks["nav-idea"] = await click('.nav-links a[data-goto="idea"]')
        clicks["next-cue"] = await click(".next-cue")
        await ev("window.scrollTo(0,0)"); await asyncio.sleep(0.3)
        clicks["nav-download"] = await click('.nav-links a[data-goto="download"]')
        dtgt = json.loads(await ev("JSON.stringify({y: Math.round(scrollY), target: Math.round(document.getElementById('download').getBoundingClientRect().top + scrollY), scene: document.body.dataset.scene})"))
        clicks["download-target"] = dtgt
        await ev("window.scrollTo(0,0)"); await asyncio.sleep(0.3)
        clicks["brand-top"] = await click(".nav-brand")
        print("CLICKS:", json.dumps(clicks, ensure_ascii=False, indent=1))
        # 4) fallback screenshot
        fb = json.loads(await ev("JSON.stringify({amp: document.getElementById('stage').dataset.amp, fbOpacity: getComputedStyle(document.querySelector('.stage-fallback')).opacity, fbVis: getComputedStyle(document.querySelector('.stage-fallback')).visibility, status: document.getElementById('stageStatus').textContent.trim()})"))
        print("FALLBACK:", json.dumps(fb, ensure_ascii=False))
        r = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
        (OUT / "desktop-fallback.png").write_bytes(base64.b64decode(r["data"]))
        print("ERRORS:", errors)
        (OUT / "runtime.json").write_text(json.dumps({"frameTable": json.loads(table), "land": land, "clicks": clicks, "fallback": fb, "errors": errors}, ensure_ascii=False, indent=1), encoding="utf-8")
    try: proc.terminate(); proc.wait(timeout=5)
    except Exception: proc.kill()
    srv.shutdown(); shutil.rmtree(prof, ignore_errors=True)

asyncio.run(main())
