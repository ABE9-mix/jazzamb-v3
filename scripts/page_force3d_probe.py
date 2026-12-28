# -*- coding: utf-8 -*-
"""page-force3d CDP probe: load docs/index.html in Edge headless + SwiftShader without ?force3d.

Checks: loading -> ready only (never fallback), boot-lock wheel blocking, post-ready wheel snap to p=.46,
?p=.92 deep link, #bootSkip click release, error -> release, network 404s, console errors.
"""
import asyncio
import base64
import json
import time
import urllib.request

import websockets

CDP_HTTP = "http://127.0.0.1:9630"
PAGE_URL = "http://127.0.0.1:5511/index.html"
OUT_DIR = r"F:\Audio\jazzamb-v3\data\m3site"
REPORT = OUT_DIR + r"\force3d-report.json"

SNAP = r"""JSON.stringify((()=>{try{
  const st=document.getElementById('stage');
  const dbg=window.AmpAnim&&window.AmpAnim._debug;
  let sets=null;
  try{ if(dbg&&typeof dbg.bakeStats==='function'){const b=dbg.bakeStats(); if(b&&b.sets) sets=b.sets.map(x=>x.name+':'+x.status).join(',');} }catch(e){}
  return {readyState:document.readyState, boot:document.documentElement.classList.contains('boot-lock'), amp:st&&st.dataset.amp, stageScene:st&&st.dataset.scene,
          bootScreen:!!document.getElementById('bootScreen'), p:window.__jukeStage?window.__jukeStage.getProgress():null,
          ampAnim:!!(window.AmpAnim), ampReady:!!(window.AmpAnim&&window.AmpAnim.ready), ampError:window.AmpAnim?String(window.AmpAnim.error||''):'',
          sets, inner:[innerWidth,innerHeight], scrollY:Math.round(scrollY)};
}catch(err){return {error:String(err)}}})())"""

WHEEL = r"""JSON.stringify((()=>{ const e=new WheelEvent('wheel',{deltaY:120,bubbles:true,cancelable:true}); const ret=window.dispatchEvent(e);
  return {defaultPrevented:e.defaultPrevented, dispatchReturn:ret, scrollY:Math.round(scrollY), boot:document.documentElement.classList.contains('boot-lock'), amp:document.getElementById('stage').dataset.amp, p:window.__jukeStage?window.__jukeStage.getProgress():null}; })())"""

SKIP = r"""JSON.stringify((()=>{ const b=document.getElementById('bootSkip'); if(!b) return {noSkip:true}; b.click(); return {afterClick:true, boot:document.documentElement.classList.contains('boot-lock'), bootScreen:!!document.getElementById('bootScreen'), state: window.__bootHero? window.__bootHero.getState():null}; })())"""


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.cid = 0
        self.events = []

    async def send(self, method, params=None):
        self.cid += 1
        i = self.cid
        await self.ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
        while True:
            raw = await self.ws.recv()
            m = json.loads(raw)
            if m.get("id") == i:
                if "error" in m:
                    raise RuntimeError("%s -> %s" % (method, m["error"]))
                return m.get("result", {})
            if "method" in m:
                self.events.append(m)

    async def ev(self, expr):
        r = await self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        v = r.get("result", {}).get("value")
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return v
        return v


def summarize(events, since=0):
    ev = events[since:]
    reqs, resps, fails, cons, excs, logs = [], [], [], [], [], []
    for m in ev:
        meth = m.get("method")
        p = m.get("params", {})
        if meth == "Network.requestWillBeSent":
            reqs.append(p.get("request", {}).get("url", ""))
        elif meth == "Network.responseReceived":
            r = p.get("response", {})
            resps.append({"url": r.get("url", ""), "status": r.get("status"), "mime": r.get("mimeType", "")})
        elif meth == "Network.loadingFailed":
            fails.append({"errorText": p.get("errorText"), "type": p.get("type"), "url": p.get("requestId")})
        elif meth == "Runtime.consoleAPICalled":
            cons.append({"type": p.get("type"), "text": " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:500]})
        elif meth == "Runtime.exceptionThrown":
            excs.append(str(p.get("exceptionDetails", {}).get("exception", {}).get("description", p.get("exceptionDetails", {}).get("text", "")))[:500])
        elif meth == "Log.entryAdded":
            e = p.get("entry", {})
            logs.append({"level": e.get("level"), "text": str(e.get("text", ""))[:500]})
    return {"requestCount": len(reqs), "responseCount": len(resps), "requestUrls": reqs, "responseList": resps,
            "failures": fails, "console": cons, "exceptions": excs, "logs": logs}


async def main():
    req = urllib.request.Request(CDP_HTTP + "/json/new?about:blank", method="PUT")
    urllib.request.urlopen(req, timeout=10).read()
    time.sleep(0.3)
    tabs = json.loads(urllib.request.urlopen(CDP_HTTP + "/json/list", timeout=10).read())
    t = next(x for x in tabs if x.get("type") == "page" and x.get("url") == "about:blank")
    report = {}
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cdp = CDP(ws)
        await cdp.send("Page.enable")
        await cdp.send("Runtime.enable")
        await cdp.send("Network.enable")
        await cdp.send("Log.enable")
        await cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})

        # ---------- scenario 1: plain load (no ?force3d) ----------
        e0 = len(cdp.events)
        t0 = time.time()
        await cdp.send("Page.navigate", {"url": PAGE_URL})
        states = []
        seen = None
        t_loading = None
        t_ready = None
        t_unlock = None
        wheel_loading = None
        last = None
        while time.time() - t0 < 100:
            s = await cdp.ev(SNAP)
            if not isinstance(s, dict):
                await asyncio.sleep(0.15)
                continue
            key = (s.get("readyState"), s.get("boot"), s.get("amp"), s.get("bootScreen"), s.get("p"))
            if key != last:
                states.append({"t": round(time.time() - t0, 2), **s})
                last = key
            if s.get("amp") == "loading" and t_loading is None and s.get("ampAnim") and s.get("p") is not None:
                t_loading = round(time.time() - t0, 2)
                wheel_loading = await cdp.ev(WHEEL)
                await asyncio.sleep(0.2)
                wheel_loading["scrollY_after"] = (await cdp.ev("window.scrollY"))
                wheel_loading["p_after"] = (await cdp.ev("window.__jukeStage ? window.__jukeStage.getProgress() : null"))
            if s.get("amp") == "ready" and t_ready is None:
                t_ready = round(time.time() - t0, 2)
            if s.get("amp") == "ready" and s.get("boot") is False and t_unlock is None:
                t_unlock = round(time.time() - t0, 2)
                break
            await asyncio.sleep(0.15)

        main_summary = summarize(cdp.events, e0)
        report["main"] = {"t_loading": t_loading, "t_ready": t_ready, "t_unlock": t_unlock,
                          "wheel_loading": wheel_loading, "states": states,
                          "ampValuesSeen": sorted(set(str(x.get("amp")) for x in states)),
                          "hasFallbackText": any("fallback" in str(x) for x in states),
                          "net": main_summary}
        report["main"]["netSummary"] = {"requests": main_summary["requestCount"], "responses": main_summary["responseCount"],
                                         "non200": [r for r in main_summary["responseList"] if r["status"] != 200],
                                         "fallbackReq": [u for u in main_summary["requestUrls"] if "fallback" in u],
                                         "consoleErrors": [c for c in main_summary["console"] if c["type"] == "error"],
                                         "exceptions": main_summary["exceptions"],
                                         "logsError": [l for l in main_summary["logs"] if l["level"] == "error"],
                                         "failures": main_summary["failures"]}

        # screenshot at ready (hero)
        rs = await cdp.send("Page.captureScreenshot", {"format": "png"})
        open(OUT_DIR + r"\force3d-ready-1440.png", "wb").write(base64.b64decode(rs["data"]))

        # wait for boot screen DOM removal after fade
        for _ in range(60):
            bs = await cdp.ev("!!document.getElementById('bootScreen')")
            if bs is False:
                break
            await asyncio.sleep(0.2)
        report["main"]["bootScreenGoneAfterUnlock"] = (bs is False)
        report["main"]["postUnlock"] = await cdp.ev(SNAP)

        # ---------- scenario 1b: wheel after ready -> expect p=0.46 ----------
        wp = await cdp.ev(WHEEL)
        prog = []
        tt = time.time()
        while time.time() - tt < 20:
            await asyncio.sleep(0.5)
            s = await cdp.ev(SNAP)
            prog.append({"t": round(time.time() - tt, 2), "p": s.get("p"), "scrollY": s.get("scrollY"), "scene": s.get("stageScene")})
            if s.get("p") is not None and s.get("p") > 0.44:
                break
        post = await cdp.ev(SNAP)
        report["wheel_after_ready"] = {"event": wp, "after": post, "progression": prog}
        rs = await cdp.send("Page.captureScreenshot", {"format": "png"})
        open(OUT_DIR + r"\force3d-idea-1440.png", "wb").write(base64.b64decode(rs["data"]))

        # ---------- scenario 2: ?p=0.92 deep link ----------
        await cdp.send("Page.navigate", {"url": PAGE_URL + "?p=0.92"})
        t1 = time.time()
        deep = None
        while time.time() - t1 < 30:
            d = await cdp.ev(SNAP)
            if isinstance(d, dict) and d.get("p") is not None and d.get("p", 0) > 0.85:
                deep = d
                break
            await asyncio.sleep(0.15)
        report["deeplink"] = {"state": deep,
                              "bootScreenNull": (await cdp.ev("document.getElementById('bootScreen')===null")),
                              "bootLock": (await cdp.ev("document.documentElement.classList.contains('boot-lock')"))}
        rs = await cdp.send("Page.captureScreenshot", {"format": "png"})
        open(OUT_DIR + r"\force3d-deeplink-92-1440.png", "wb").write(base64.b64decode(rs["data"]))

        # ---------- scenario 3: #bootSkip click releases immediately ----------
        await cdp.send("Page.navigate", {"url": PAGE_URL})
        t2 = time.time()
        pre = None
        while time.time() - t2 < 30:
            d = await cdp.ev(SNAP)
            if isinstance(d, dict) and d.get("amp") == "loading" and d.get("boot") is True and d.get("p") is not None:
                pre = d
                break
            await asyncio.sleep(0.1)
        sk = await cdp.ev(SKIP)
        postskip = await cdp.ev(SNAP)
        report["bootskip"] = {"before": pre, "click": sk, "after": postskip}

        # ---------- scenario 4: block amp-anim.js -> error state releases boot ----------
        await cdp.send("Network.setBlockedURLs", {"urls": ["*amp-anim.js*"]})
        e3 = len(cdp.events)
        await cdp.send("Page.navigate", {"url": PAGE_URL})
        t3 = time.time()
        errst = None
        while time.time() - t3 < 20:
            d = await cdp.ev(SNAP)
            if isinstance(d, dict) and d.get("amp") == "error":
                errst = d
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)
        errafter = await cdp.ev(SNAP)
        for _ in range(30):
            if await cdp.ev("document.getElementById('bootScreen')===null"):
                break
            await asyncio.sleep(0.2)
        errfinal = await cdp.ev(SNAP)
        report["error_state"] = {"whenError": errst, "after": errafter, "final": errfinal,
                                  "netFailures": summarize(cdp.events, e3)["failures"][:5],
                                  "statusText": await cdp.ev("document.getElementById('stageStatusText') ? document.getElementById('stageStatusText').textContent : null")}
        rs = await cdp.send("Page.captureScreenshot", {"format": "png"})
        open(OUT_DIR + r"\force3d-error-1440.png", "wb").write(base64.b64decode(rs["data"]))
        await cdp.send("Network.setBlockedURLs", {"urls": []})

        # ---------- scenario 5: loading screenshot from fresh nav (fast, before ready) ----------
        await cdp.send("Page.navigate", {"url": PAGE_URL})
        t4 = time.time()
        shot = None
        while time.time() - t4 < 20:
            d = await cdp.ev(SNAP)
            if isinstance(d, dict) and d.get("amp") == "loading":
                shot = d
                break
            await asyncio.sleep(0.02)
        rs = await cdp.send("Page.captureScreenshot", {"format": "png"})
        open(OUT_DIR + r"\force3d-loading-1440.png", "wb").write(base64.b64decode(rs["data"]))
        report["loading_shot_state"] = shot

    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("REPORT", REPORT)
    print("main t_loading", report["main"]["t_loading"], "t_ready", report["main"]["t_ready"], "t_unlock", report["main"]["t_unlock"])
    print("amps seen", report["main"]["ampValuesSeen"])
    print("wheel_loading", report["main"]["wheel_loading"])
    print("net summary", json.dumps(report["main"]["netSummary"], ensure_ascii=False)[:2000])
    print("wheel_after_ready", json.dumps(report.get("wheel_after_ready", {}), ensure_ascii=False)[:1200])
    print("deeplink", json.dumps(report.get("deeplink", {}), ensure_ascii=False)[:800])
    print("bootskip", json.dumps(report.get("bootskip", {}), ensure_ascii=False)[:800])
    print("error_state", json.dumps(report.get("error_state", {}), ensure_ascii=False)[:800])


if __name__ == "__main__":
    asyncio.run(main())
