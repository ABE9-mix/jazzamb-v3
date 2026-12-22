# -*- coding: utf-8 -*-
"""Juke 发布页 · 页面侧改动功能验收（CDP，Edge 9622 + 本地服务 5521）。

场景:
  fallback  无 query（headless 软件渲染 → 直接降级）：首屏静帧、demo 不预先加载、导航 03 后加载并可交互、滚轮转发
  force3d   ?force3d=1：3D ready、首屏无 demo 请求、滚轮吸附 01→02→03→04→03、05 hover 切换、06 下载
  window    ?force3d=1&demo=window：窗口模式 demo 进 03 才加载、布局正常
  edit      ?edit=1&force3d=1：调版脚本正常注入、无报错、进 03 后 demo 加载
  retry     注入“首次 GLB fetch 失败”：保留静帧并自动重挂成功
  blocked   CDP 屏蔽 GLB：重试一次后降级 fallback，静帧常显

用法: python scripts/perfpage_verify.py --scenario all
"""
import argparse
import asyncio
import json
import sys
import time
import urllib.request
from pathlib import Path

import websockets

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PORT = 9622
BASE = "http://127.0.0.1:5521/index.html"
OUT = Path(r"F:\Audio\jazzamb-v3\data\m3site")

RETRY_INJECT = r"""
(function(){
  if (!/[?&]perfretry=1/.test(location.search)) return;
  var of = window.fetch;
  var budget = 3;   /* 运行时内部对 GLB 有 2 次重试（共 3 次尝试）；耗尽后看页面层再重挂一次 */
  window.fetch = function (input, init) {
    var u = (typeof input === "string") ? input : ((input && input.url) || "");
    if (/amp_anim\.glb/.test(u) && (window.__perfRetryInjected || 0) < budget) {
      window.__perfRetryInjected = (window.__perfRetryInjected || 0) + 1;
      return Promise.reject(new TypeError("Failed to fetch"));
    }
    return of.apply(this, arguments);
  };
})();
"""


class Cdp:
    def __init__(self, ws):
        self.ws = ws
        self.cid = 0
        self.pending = {}
        self.events = []
        self.errors = []
        self.warns = []
        self.reqs = {}

    async def send(self, method, params=None):
        self.cid += 1
        mine = self.cid
        fut = asyncio.get_event_loop().create_future()
        self.pending[mine] = fut
        await self.ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
        while not fut.done():
            m = json.loads(await self.ws.recv())
            self._handle(m)
        r = fut.result()
        if "error" in r:
            raise RuntimeError("%s: %s" % (method, r["error"]))
        return r.get("result", {})

    def _handle(self, m):
        method = m.get("method"); p = m.get("params", {})
        if "id" in m:
            f = self.pending.pop(m["id"], None)
            if f is not None and not f.done():
                f.set_result(m)
            return
        self.events.append(method)
        if method == "Network.requestWillBeSent":
            self.reqs[p.get("requestId")] = p.get("request", {}).get("url", "")
        elif method == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            self.errors.append("exception: " + (d.get("text", "") + " " + ((d.get("exception") or {}).get("description") or "")).strip()[:240])
        elif method == "Runtime.consoleAPICalled":
            if p.get("type") in ("error", "assert"):
                txt = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:240]
                self.errors.append("console.error: " + txt)
            elif p.get("type") == "warning":
                txt = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:240]
                self.warns.append(txt)
        elif method == "Log.entryAdded":
            e = p.get("entry", {})
            if e.get("level") == "error":
                self.errors.append("[%s] %s" % (e.get("source"), e.get("text", "")[:240]))

    async def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                m = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=min(0.1, max(0.01, end - time.monotonic()))))
                self._handle(m)
            except asyncio.TimeoutError:
                pass

    async def ev(self, expr, await_promise=False):
        r = await self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": await_promise})
        res = r.get("result", {})
        if res.get("subtype") == "error":
            return {"__err": str(res.get("description", ""))[:300]}
        return res.get("value")

    async def js(self, expr, await_promise=False):
        v = await self.ev(expr, await_promise)
        try:
            return json.loads(v) if isinstance(v, str) else v
        except Exception:
            return v

    def demo_urls(self):
        return [u for u in self.reqs.values() if "/demo/" in u]

    async def wait_for(self, expr, timeout=30, interval=0.15):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            await self.pump(interval)
            v = await self.ev(expr)
            if v is True:
                return True
        return False

    async def navigate(self, url):
        self.reqs.clear(); self.errors.clear(); self.warns.clear()
        tok = url.split("t=")[-1] if "t=" in url else ""
        await self.send("Page.navigate", {"url": url})
        # 等新文档真正接管（避免在旧文档上做断言）
        if tok:
            await self.wait_for("location.href.indexOf('t=%s') >= 0 && document.readyState !== 'loading' && !!document.getElementById('stage')" % tok, timeout=20, interval=0.05)
        await self.pump(0.1)

    async def wheel(self, deltaY, x=700, y=450):
        await self.send("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": deltaY})
        await self.pump(0.1)

    async def demo_state_expr(self):
        return await self.js(r"""(function(){
          var f = document.getElementById('demoFrame'); if (!f) return JSON.stringify({ok:false});
          try {
            var w = f.contentWindow, d = f.contentDocument;
            var nv = w.performance.getEntriesByType('navigation')[0] || {};
            return JSON.stringify({
              ok: true, srcAttr: f.getAttribute('src'), dataSrc: f.getAttribute('data-src'), href: String(w.location.href),
              hasDemo: !!w.__jukeDemo, chips: d.querySelectorAll('#homeMoods md-filter-chip').length,
              loadDone: (nv.loadEventEnd || 0) > 0, readyState: d.readyState,
              dataDemo: document.documentElement.getAttribute('data-demo'),
              running: w.__jukeDemo ? !!w.__jukeDemo.running : null, atm: w.__jukeDemo ? w.__jukeDemo.atmosphere : null,
              transform: getComputedStyle(document.getElementById('demoWindow')).transform.slice(0, 40),
              iframeTransform: getComputedStyle(f).transform.slice(0, 40),
              rect: (function(){ var r = f.getBoundingClientRect(); return {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)}; })()
            });
          } catch (e) { return JSON.stringify({ok:false, err:String(e)}); }
        })()""")


async def run_scenario(cdp, name, base, out):
    r = {"scenario": name}
    if name == "fallback":
        await cdp.send("Network.setBlockedURLs", {"urls": []})
        await cdp.navigate(base + "?fallback=1&t=%d" % int(time.time() * 1000))
        await cdp.wait_for("!!(document.getElementById('stage') && document.getElementById('stage').dataset.amp === 'fallback')", timeout=20)
        st = await cdp.js(r"""(function(){
          var st = document.getElementById('stage'); var img = document.querySelector('.stage-still[data-still="hero"]');
          var ss = getComputedStyle(document.querySelector('.stage-stills'));
          return JSON.stringify({amp: st.dataset.amp, op: ss.opacity, vis: ss.visibility, imgOk: !!(img.complete && img.naturalWidth > 0), status: document.getElementById('stageStatusText').textContent, demoDataSrc: document.getElementById('demoFrame').getAttribute('data-src'), demoHasSrc: document.getElementById('demoFrame').hasAttribute('src')});
        })()""")
        r["initial"] = st
        r["demo_reqs_before_03"] = len(cdp.demo_urls())
        # 进入 03：点右侧导航 03
        await cdp.ev("document.querySelector('.rail-labels [data-rail=\"listen\"]').click(); 1")
        ok = await cdp.wait_for("(function(){var f=document.getElementById('demoFrame'); try{var w=f.contentWindow,d=f.contentDocument;var nv=w.performance.getEntriesByType('navigation')[0]||{};return !!(f.getAttribute('src') && w.__jukeDemo && d.querySelectorAll('#homeMoods md-filter-chip').length>0 && (nv.loadEventEnd||0)>0);}catch(e){return false;}})()", timeout=30)
        r["demo_ready_after_nav"] = ok
        await cdp.pump(0.6)
        r["demo"] = await cdp.demo_state_expr()
        r["demo_reqs_after"] = len(cdp.demo_urls())
        inter = await cdp.js(r"""(function(){
          var f = document.getElementById('demoFrame'); var w = f.contentWindow, d = f.contentDocument; var out = {};
          var btn = d.getElementById('btnPlay'); if (btn) btn.click(); out.clickedPlay = !!btn;
          var chips = d.querySelectorAll('#homeMoods md-filter-chip'); out.chips = chips.length;
          try { for (var i = 0; i < chips.length; i++) { var mm = chips[i].getAttribute('data-mood'); if (mm && mm !== w.__jukeDemo.atmosphere) { chips[i].click(); out.clickedMood = mm; break; } } } catch(e) { out.moodErr = String(e); }
          return JSON.stringify(out);
        })()""")
        await cdp.pump(0.7)
        after = await cdp.js(r"""(function(){var f=document.getElementById('demoFrame'); var w=f.contentWindow, d=f.contentDocument; var a=d.getElementById('demoAudio'); return JSON.stringify({running: w.__jukeDemo.running, atm: w.__jukeDemo.atmosphere, audioPaused: a ? a.paused : null, audioSrc: a ? String(a.currentSrc).split('/').pop() : null});})()""")
        r["interaction"] = {"before": inter, "after": after}
        # 滚轮转发（iframe 内 wheel → 父页从 03 吸到 04）
        y0 = await cdp.ev("window.scrollY")
        w = await cdp.js(r"""(function(){var f=document.getElementById('demoFrame'); var w=f.contentWindow, d=f.contentDocument; var ev=new w.WheelEvent('wheel',{deltaY:120,deltaMode:0,bubbles:true,cancelable:true}); d.body.dispatchEvent(ev); return JSON.stringify({prevented:ev.defaultPrevented});})()""")
        await cdp.pump(1.3)
        y1 = await cdp.ev("window.scrollY")
        top04 = await cdp.ev("Math.round(document.getElementById('scenes').getBoundingClientRect().top + window.scrollY)")
        r["wheel_forward"] = {"y0": y0, "y1": y1, "top04": top04, "prevented": w.get("prevented") if isinstance(w, dict) else None, "moved_to_04": abs((y1 or 0) - (top04 or -1)) < 4}
    elif name == "force3d":
        await cdp.send("Network.setBlockedURLs", {"urls": []})
        await cdp.navigate(base + "?force3d=1&t=%d" % int(time.time() * 1000))
        ok = await cdp.wait_for("document.getElementById('stage') && document.getElementById('stage').dataset.amp === 'ready'", timeout=40)
        await cdp.pump(1.3)
        r["ready"] = ok
        r["demo_reqs_before_scroll"] = len(cdp.demo_urls())
        r["initial"] = await cdp.js(r"""(function(){var st=document.getElementById('stage'); var c=document.getElementById('ampCanvas'); var ss=getComputedStyle(document.querySelector('.stage-stills')); return JSON.stringify({amp: st.dataset.amp, scene: st.dataset.scene, canvasOpacity: getComputedStyle(c).opacity, stillsOpacity: ss.opacity, stillsVis: ss.visibility, demoHasSrc: document.getElementById('demoFrame').hasAttribute('src'), dataDemo: document.documentElement.getAttribute('data-demo')});})()""")
        r["stage_geom"] = await cdp.js("JSON.stringify({top: document.getElementById('stage').offsetTop, h: document.getElementById('stage').offsetHeight, ih: innerHeight, range: Math.max(1, document.getElementById('stage').offsetHeight - innerHeight)})")
        geom = r["stage_geom"]
        # wheel snap: 01 -> 02 -> 03 -> 04 -> 03(up)
        snaps = []
        for step, dy in enumerate([130, 130, 130, 130]):
            await cdp.wheel(dy)
            await cdp.pump(1.8)
            info = await cdp.js("JSON.stringify({y: window.scrollY, p: window.__jukeStage.getProgress(), scene: document.getElementById('stage').dataset.scene, demoHasSrc: document.getElementById('demoFrame').hasAttribute('src')})")
            snaps.append(info)
        await cdp.wheel(-130)
        await cdp.pump(2.2)
        snaps.append(await cdp.js("JSON.stringify({y: window.scrollY, p: window.__jukeStage.getProgress(), scene: document.getElementById('stage').dataset.scene})"))
        await cdp.wheel(-130)
        await cdp.pump(2.4)
        snaps.append(await cdp.js("JSON.stringify({y: window.scrollY, p: window.__jukeStage.getProgress(), scene: document.getElementById('stage').dataset.scene})"))
        await cdp.wheel(-130)
        await cdp.pump(2.6)
        snaps.append(await cdp.js("JSON.stringify({y: window.scrollY, p: window.__jukeStage.getProgress(), scene: document.getElementById('stage').dataset.scene})"))
        r["wheel_snaps"] = snaps
        # 05 hover 切换
        await cdp.ev("document.getElementById('scenes').scrollIntoView(); 1")
        await cdp.pump(0.5)
        rect = await cdp.js("(function(){var b=document.querySelector('.scene-pick[data-scene-key=\"bar\"]'); var r=b.getBoundingClientRect(); return JSON.stringify({x:Math.round(r.left+r.width/2), y:Math.round(r.top+r.height/2), top: Math.round(r.top), vis: r.top>=0 && r.bottom<=innerHeight});})()")
        hover_ok = False
        if rect and rect.get("vis"):
            await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": rect["x"], "y": rect["y"]})
            await cdp.pump(0.6)
            hover_ok = await cdp.ev("document.getElementById('scenes').getAttribute('data-scene') === 'bar'")
        r["scene_hover"] = {"rect": rect, "sceneSwitched": hover_ok, "dataScene": await cdp.ev("document.getElementById('scenes').getAttribute('data-scene')")}
        # 06 下载导航
        await cdp.ev("document.querySelector('[data-goto=\"download\"]').click(); 1")
        await cdp.pump(1.6)
        r["download_nav"] = await cdp.js("(function(){var d=document.getElementById('download'); var r=d.getBoundingClientRect(); return JSON.stringify({top: Math.round(r.top), scrollY: Math.round(window.scrollY), dlVisible: r.top >= -50 && r.top < innerHeight, dlRow: !!document.querySelector('#download .dl-row'), ghLink: (document.querySelector('#download a[href*=\"github.com\"]')||{}).href || null});})()")
        # 03 demo load via nav (after scroll to 06 first)
        await cdp.ev("document.querySelector('.nav-links [data-goto=\"listen\"]') ? (document.querySelector('.nav-links [data-goto=\"listen\"]').click(), 1) : 0")
        okd = await cdp.wait_for("(function(){var f=document.getElementById('demoFrame'); try{var w=f.contentWindow,d=f.contentDocument;var nv=w.performance.getEntriesByType('navigation')[0]||{};return !!(f.getAttribute('src') && w.__jukeDemo && d.querySelectorAll('#homeMoods md-filter-chip').length>0 && (nv.loadEventEnd||0)>0);}catch(e){return false;}})()", timeout=25)
        await cdp.pump(0.5)
        r["demo_after_nav"] = {"ok": okd, "state": await cdp.demo_state_expr(), "demo_reqs": len(cdp.demo_urls())}
    elif name == "window":
        await cdp.send("Network.setBlockedURLs", {"urls": []})
        await cdp.navigate(base + "?force3d=1&demo=window&t=%d" % int(time.time() * 1000))
        ok = await cdp.wait_for("document.getElementById('stage').dataset.amp === 'ready'", timeout=40)
        r["ready"] = ok
        r["demo_reqs_before"] = len(cdp.demo_urls())
        await cdp.ev("document.querySelector('.nav-links [data-goto=\"listen\"]').click(); 1")
        okd = await cdp.wait_for("(function(){var f=document.getElementById('demoFrame'); try{var w=f.contentWindow,d=f.contentDocument;var nv=w.performance.getEntriesByType('navigation')[0]||{};return !!(f.getAttribute('src') && w.__jukeDemo && (nv.loadEventEnd||0)>0);}catch(e){return false;}})()", timeout=25)
        await cdp.pump(0.5)
        r["demo"] = {"ok": okd, "state": await cdp.demo_state_expr(), "demo_reqs": len(cdp.demo_urls())}
    elif name == "edit":
        await cdp.send("Network.setBlockedURLs", {"urls": []})
        await cdp.navigate(base + "?edit=1&force3d=1&t=%d" % int(time.time() * 1000))
        ok = await cdp.wait_for("document.getElementById('stage').dataset.amp === 'ready'", timeout=40)
        await cdp.pump(0.8)
        r["ready"] = ok
        r["tune"] = await cdp.js("(function(){var t=document.body.innerText.indexOf('组件微调') >= 0; var panel=document.querySelector('[id*=tune],[class*=tune],[id*=edit]'); return JSON.stringify({panelText: t, panelEl: panel ? (panel.id || panel.className) : null, demoReqsBefore: 0});})()")
        r["demo_reqs_before"] = len(cdp.demo_urls())
        # 调版模式下点击导航是“选中组件”，这里直接滚到 03 验证 demo 触发
        await cdp.ev("window.__jukeStage.setProgress(0.92, true); 1")
        okd = await cdp.wait_for("!!document.getElementById('demoFrame').getAttribute('src')", timeout=10)
        r["demo_src_set"] = okd
        r["demo_loaded"] = await cdp.wait_for("(function(){var f=document.getElementById('demoFrame'); try{var w=f.contentWindow,d=f.contentDocument;var nv=w.performance.getEntriesByType('navigation')[0]||{};return !!(f.getAttribute('src') && w.__jukeDemo && (nv.loadEventEnd||0)>0);}catch(e){return false;}})()", timeout=25)
    elif name == "retry":
        await cdp.send("Network.setBlockedURLs", {"urls": []})
        await cdp.navigate(base + "?force3d=1&perfretry=1&t=%d" % int(time.time() * 1000))
        hist = []
        for _ in range(120):
            await cdp.pump(0.15)
            st = await cdp.js("JSON.stringify({t: Math.round(performance.now()), amp: document.getElementById('stage').dataset.amp, status: document.getElementById('stageStatusText').textContent, inj: window.__perfRetryInjected || 0, err: (window.AmpAnim && window.AmpAnim.error) || null})")
            if isinstance(st, dict):
                key = (st.get("amp"), st.get("status"), st.get("inj"))
                if not hist or (hist[-1].get("amp"), hist[-1].get("status"), hist[-1].get("inj")) != key:
                    hist.append(st)
                if st.get("amp") == "ready":
                    break
        r["hist"] = hist
        ok = await cdp.ev("document.getElementById('stage').dataset.amp === 'ready'")
        r["ready_after_retry"] = ok
        r["amp_log"] = await cdp.js("JSON.stringify(window.__perf ? window.__perf.ampLog : null)")
        r["retry_injected"] = await cdp.ev("window.__perfRetryInjected || 0")
        r["status"] = await cdp.ev("document.getElementById('stageStatusText').textContent")
        r["glb_requests"] = len([u for u in cdp.reqs.values() if "amp_anim.glb" in u])
        r["warnings"] = [w for w in cdp.warns][:6]
        r["frame"] = await cdp.js("JSON.stringify(window.__jukeStage.getFrame())")
    elif name == "blocked":
        await cdp.send("Network.setBlockedURLs", {"urls": ["*amp_anim.glb*"]})
        await cdp.navigate(base + "?force3d=1&t=%d" % int(time.time() * 1000))
        ok = await cdp.wait_for("document.getElementById('stage').dataset.amp === 'fallback'", timeout=25)
        r["fallback_after_block"] = ok
        r["log"] = await cdp.js("JSON.stringify(window.__perf ? window.__perf.ampLog : null)")
        r["frame"] = await cdp.js("JSON.stringify(window.__jukeStage.getFrame())")
        r["stills"] = await cdp.js("(function(){var ss=getComputedStyle(document.querySelector('.stage-stills')); var img=document.querySelector('.stage-still[data-still=\"hero\"]'); return JSON.stringify({op: ss.opacity, vis: ss.visibility, imgOk: !!(img.complete&&img.naturalWidth>0)});})()")
        await cdp.send("Network.setBlockedURLs", {"urls": []})
        # 降级后滚到 03 仍能加载 demo
        await cdp.ev("document.querySelector('.rail-labels [data-rail=\"listen\"]').click(); 1")
        okd = await cdp.wait_for("!!document.getElementById('demoFrame').getAttribute('src')", timeout=10)
        r["demo_src_after_fallback"] = okd
    elif name == "blockscript":
        await cdp.send("Network.setBlockedURLs", {"urls": ["*amp-anim.js*"]})
        await cdp.navigate(base + "?t=%d" % int(time.time() * 1000))
        ok = await cdp.wait_for("document.getElementById('stage').dataset.amp === 'fallback'", timeout=15)
        r["fallback_on_script_error"] = ok
        r["state"] = await cdp.js("(function(){var st=document.getElementById('stage'); var ss=getComputedStyle(document.querySelector('.stage-stills')); return JSON.stringify({amp: st.dataset.amp, status: document.getElementById('stageStatusText').textContent, stillsOpacity: ss.opacity, stillsVis: ss.visibility});})()")
        await cdp.send("Network.setBlockedURLs", {"urls": []})
    elif name == "deeplink":
        await cdp.send("Network.setBlockedURLs", {"urls": []})
        await cdp.navigate(base + "?force3d=1&p=0.92&t=%d" % int(time.time() * 1000))
        await cdp.wait_for("document.getElementById('demoFrame').hasAttribute('src')", timeout=10)
        await cdp.pump(0.4)
        r["deeplink"] = await cdp.js("(function(){var f=document.getElementById('demoFrame'); return JSON.stringify({scene: document.getElementById('stage').dataset.scene, amp: document.getElementById('stage').dataset.amp, p: window.__jukeStage.getProgress(), demoHasSrc: f.hasAttribute('src'), demoReqs: 0});})()")
        r["demo_reqs"] = len(cdp.demo_urls())
    r["console_errors"] = cdp.errors[:6]
    return r


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="all")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)

    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json/list", timeout=5).read())
    tab = next(x for x in tabs if x.get("type") == "page")
    names = ["fallback", "force3d", "window", "edit", "retry", "blocked", "blockscript", "deeplink"] if args.scenario == "all" else args.scenario.split(",")

    async with websockets.connect(tab["webSocketDebuggerUrl"], max_size=None) as ws:
        cdp = Cdp(ws)
        await cdp.send("Runtime.enable"); await cdp.send("Log.enable"); await cdp.send("Page.enable")
        await cdp.send("Network.enable"); await cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
        await cdp.send("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        await cdp.send("Emulation.setVisibleSize", {"width": 1440, "height": 900})
        await cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1, "connectionType": "none"})
        await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": RETRY_INJECT})
        results = []
        for n in names:
            try:
                res = await run_scenario(cdp, n, args.base, out)
            except Exception as e:
                res = {"scenario": n, "exception": repr(e)[:400]}
            results.append(res)
            print(json.dumps(res, ensure_ascii=False)) 
        (out / "perfpage-verify.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print("saved:", out / "perfpage-verify.json")


if __name__ == "__main__":
    asyncio.run(main())
