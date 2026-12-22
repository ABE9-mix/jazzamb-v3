# -*- coding: utf-8 -*-
"""Juke 发布页 · 页面侧加载性能 / 弱网对比测量（CDP，Edge 9622 + 本地服务 5521）。

用法:
  python scripts/perfpage_measure.py --label before --throttle-kbps 1200 --latency-ms 200
  python scripts/perfpage_measure.py --label after --throttle-kbps 1200 --latency-ms 200 --scroll-demo
  python scripts/perfpage_measure.py --label after-force3d --query "?force3d=1" --throttle-kbps 400 --latency-ms 300
  python scripts/perfpage_measure.py --label after-fallback --query "?fallback=1"

输出: data/m3site/perfpage-<label>.json 与 perfpage-<label>-*.png
"""
import argparse
import asyncio
import base64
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

INIT = r"""
(function(){
  var P = window.__perf = { t0: performance.now(), ampLog: [], errors: [], lcp: null, firstPosterAt: null, statusLog: [] };
  document.addEventListener('DOMContentLoaded', function(){
    try {
      var se = document.getElementById('stageStatusText');
      if (se) new MutationObserver(function(){ P.statusLog.push({ t: Math.round(performance.now()), v: se.textContent }); }).observe(se, { childList: true, characterData: true, subtree: true });
    } catch(e){}
  });
  try {
    var mo = new MutationObserver(function(){
      var st = document.getElementById('stage');
      if (!st) return;
      var v = st.dataset.amp;
      if (!P.ampLog.length || P.ampLog[P.ampLog.length-1].v !== v) P.ampLog.push({ v: v, t: Math.round(performance.now()) });
    });
    document.addEventListener('DOMContentLoaded', function(){
      var st = document.getElementById('stage');
      if (st) { P.ampLog.push({ v: st.dataset.amp, t: Math.round(performance.now()) }); mo.observe(st, { attributes: true, attributeFilter: ['data-amp'] }); }
    });
  } catch(e){}
  window.addEventListener('ampanim-ready', function(){ P.readyEventAt = Math.round(performance.now()); });
  window.addEventListener('ampanim-error', function(e){ P.errorEventAt = Math.round(performance.now()); P.errorEvent = String((e && e.detail && e.detail.message) || (e && e.detail) || e); });
  window.addEventListener('error', function(e){ if (e && e.message) P.errors.push('window.error: ' + e.message); }, true);
  window.addEventListener('unhandledrejection', function(e){ P.errors.push('unhandledrejection: ' + String(e.reason).slice(0,200)); });
  try {
    new PerformanceObserver(function(list){
      var es = list.getEntries(); var e = es[es.length-1];
      if (e) P.lcp = { t: Math.round(e.startTime), size: e.size, el: (e.element && (e.element.tagName + '.' + (e.element.className||''))) || e.url || '' };
    }).observe({ type: 'largest-contentful-paint', buffered: true });
  } catch(e){}
})();
"""

STATE = r"""
JSON.stringify((function(){
  var st = document.getElementById('stage');
  var still = document.querySelector('.stage-still[data-still="hero"]');
  var stills = document.querySelector('.stage-stills');
  var cs = stills ? getComputedStyle(stills) : null;
  var ifr = document.getElementById('demoFrame');
  var p = window.__perf || {};
  var nav = performance.getEntriesByType('navigation')[0] || {};
  return {
    amp: st ? st.dataset.amp : null,
    scene: st ? st.dataset.scene : null,
    stillsOpacity: cs ? cs.opacity : null, stillsVis: cs ? cs.visibility : null,
    heroStill: still ? { complete: still.complete, nw: still.naturalWidth, src: still.currentSrc.split('/').pop() } : null,
    demoAttrSrc: ifr ? ifr.getAttribute('src') : null,
    demoDataSrc: ifr ? ifr.getAttribute('data-src') : null,
    dataDemo: document.documentElement.getAttribute('data-demo'),
    ampLog: p.ampLog || [], readyEventAt: p.readyEventAt || null, errorEventAt: p.errorEventAt || null,
    errorEvent: p.errorEvent || null, lcp: p.lcp || null, errors: p.errors || [],
    statusLog: p.statusLog || [],
    domContentLoaded: nav.domContentLoadedEventEnd ? Math.round(nav.domContentLoadedEventEnd) : null,
    loadEvent: nav.loadEventEnd ? Math.round(nav.loadEventEnd) : null,
    fontStatus: (document.fonts && document.fonts.status) || null,
    juke: window.__jukeStage ? window.__jukeStage.getFrame() : null
  };
})())
"""

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--query", default="")
    ap.add_argument("--throttle-kbps", type=float, default=0, help="下行 kbps；0=不限速")
    ap.add_argument("--upload-kbps", type=float, default=600)
    ap.add_argument("--latency-ms", type=float, default=0)
    ap.add_argument("--run-ms", type=float, default=60000, help="最长观察时间")
    ap.add_argument("--ready-timeout", type=float, default=55000)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--scroll-demo", action="store_true", help="ready/超时后滚到 03 验证 demo")
    ap.add_argument("--no-scroll", action="store_true")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--base", default=BASE)
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)

    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json/list", timeout=5).read())
    tab = next(x for x in tabs if x.get("type") == "page")
    ws_url = tab["webSocketDebuggerUrl"]

    reqs = {}
    req_order = []
    events = []
    errors = []
    warns = []
    cid = 0
    pending = {}

    async with websockets.connect(ws_url, max_size=None) as ws:
        async def send(method, params=None, session=None):
            nonlocal cid
            cid += 1
            mine = cid
            fut = asyncio.get_event_loop().create_future()
            pending[mine] = fut
            msg = {"id": mine, "method": method, "params": params or {}}
            await ws.send(json.dumps(msg))
            while not fut.done():
                m = json.loads(await ws.recv())
                if "id" in m:
                    f = pending.pop(m["id"], None)
                    if f is not None and not f.done():
                        f.set_result(m)
                else:
                    handle(m)
            r = fut.result()
            if "error" in r:
                raise RuntimeError("%s: %s" % (method, r["error"]))
            return r.get("result", {})

        def handle(m):
            method = m.get("method"); p = m.get("params", {})
            if method == "Network.requestWillBeSent":
                rid = p.get("requestId"); u = p.get("request", {}).get("url", "")
                kind = p.get("type", "")
                reqs[rid] = {"url": u, "type": kind, "start": p.get("timestamp", 0), "status": None, "bytes": 0, "end": None, "fromCache": False}
                req_order.append(rid)
            elif method == "Network.responseReceived":
                rid = p.get("response", {}).get("url") and p.get("requestId")
                if rid in reqs:
                    r = p.get("response", {})
                    reqs[rid]["status"] = r.get("status")
                    reqs[rid]["mime"] = r.get("mimeType")
                    reqs[rid]["fromCache"] = bool(r.get("fromDiskCache") or r.get("fromMemoryCache"))
                    reqs[rid]["encLenHdr"] = r.get("encodedDataLength", 0)
            elif method == "Network.loadingFinished":
                rid = p.get("requestId")
                if rid in reqs:
                    reqs[rid]["bytes"] = p.get("encodedDataLength", 0)
                    reqs[rid]["end"] = p.get("timestamp", 0)
            elif method == "Network.loadingFailed":
                rid = p.get("requestId")
                if rid in reqs:
                    reqs[rid]["failed"] = p.get("errorText", "failed")
            elif method == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                errors.append((d.get("text", "") + " " + ((d.get("exception") or {}).get("description") or "")).strip()[:300])
            elif method == "Runtime.consoleAPICalled":
                typ = p.get("type")
                text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300]
                if typ in ("error", "assert"):
                    errors.append("console.%s: %s" % (typ, text))
                elif typ == "warning":
                    warns.append(text)
            elif method == "Log.entryAdded":
                e = p.get("entry", {})
                if e.get("level") == "error":
                    errors.append("[%s] %s" % (e.get("source"), e.get("text", "")[:300]))

        async def pump(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=min(0.1, max(0.01, end - time.monotonic()))))
                    if "id" in m:
                        f = pending.pop(m["id"], None)
                        if f is not None and not f.done():
                            f.set_result(m)
                    else:
                        handle(m)
                except asyncio.TimeoutError:
                    pass

        async def ev(expr, await_promise=False):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": await_promise})
            res = r.get("result", {})
            if res.get("subtype") == "error":
                errors.append("eval: " + str(res.get("description", ""))[:300])
            return res.get("value")

        async def state():
            v = await ev(STATE)
            return json.loads(v) if v else {}

        async def capture(name):
            try:
                r = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
                path = out / ("perfpage-%s-%s.png" % (args.label, name))
                path.write_bytes(base64.b64decode(r["data"]))
                return str(path.name)
            except Exception as e:
                return "capture-failed: %s" % e

        await send("Runtime.enable"); await send("Log.enable"); await send("Page.enable")
        await send("Network.enable"); await send("Network.setCacheDisabled", {"cacheDisabled": True})
        await send("Emulation.setDeviceMetricsOverride", {"width": args.width, "height": args.height, "deviceScaleFactor": 1, "mobile": False})
        await send("Emulation.setVisibleSize", {"width": args.width, "height": args.height})
        await send("Page.addScriptToEvaluateOnNewDocument", {"source": INIT})
        if args.throttle_kbps > 0:
            await send("Network.emulateNetworkConditions", {
                "offline": False, "latency": args.latency_ms,
                "downloadThroughput": args.throttle_kbps * 1024 / 8,
                "uploadThroughput": args.upload_kbps * 1024 / 8,
                "connectionType": "cellular3g",
            })
        else:
            await send("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1, "connectionType": "none"})

        url = args.base + args.query
        t_start = time.monotonic()
        errors.clear()
        await send("Page.navigate", {"url": url})

        # ---- phase 1: wait for poster visible + amp ready ----
        first_poster_at = None
        first_amp_ready_at = None
        poster_shot = None
        deadline = time.monotonic() + args.ready_timeout
        last = {}
        while time.monotonic() < deadline:
            await pump(0.12)
            try:
                last = await state()
            except Exception:
                continue
            if first_poster_at is None and last.get("heroStill") and last["heroStill"].get("complete") and last["heroStill"].get("nw", 0) > 0 \
               and last.get("stillsOpacity") not in (None, "0") and float(last.get("stillsOpacity") or 0) >= 0.85 and last.get("stillsVis") == "visible":
                first_poster_at = round((time.monotonic() - t_start) * 1000)
                poster_shot = await capture("poster")
            if last.get("amp") in ("ready", "fallback", "error"):
                if last.get("amp") == "ready":
                    first_amp_ready_at = round((time.monotonic() - t_start) * 1000)
                break
        t_amp_state = round((time.monotonic() - t_start) * 1000)
        st_at_break = last
        await pump(1.2)
        st_after = await state()
        shot_ready = await capture("ready")

        def summarize_reqs():
            rows = []
            for rid in req_order:
                r = reqs[rid]
                rows.append({"url": __import__("re").sub(r"^https?://[^/]+/", "", r["url"]), "type": r["type"], "status": r["status"],
                             "bytes": r.get("bytes") or r.get("encLenHdr") or 0, "failed": r.get("failed"),
                             "start_ms": round((r["start"] - base_ts) * 1000) if base_ts else None,
                             "end_ms": round((r["end"] - base_ts) * 1000) if (r.get("end") and base_ts) else None})
            return rows

        # timestamp base: navigation request start
        nav_ts = None
        for rid in req_order:
            u = reqs[rid]["url"]
            if "/demo/" not in u and "/assets/" not in u and ("index.html" in u or "perfpage-before.html" in u):
                nav_ts = reqs[rid]["start"]; break
        base_ts = nav_ts

        def agg(rows):
            by = {}
            for r in rows:
                u = r["url"]
                if u.startswith("demo/"): k = "demo"
                elif u.endswith(".js"): k = "js"
                elif u.endswith(".woff2"): k = "font"
                elif u.endswith(".glb"): k = "glb"
                elif u.endswith(".hdr"): k = "hdr"
                elif "/bake/" in u or "bake_index" in u or "bake_uv" in u: k = "bake"
                elif "/ao/" in u or "ao_index" in u or "ao_uv" in u: k = "ao"
                elif u.endswith(".webp") or u.endswith(".jpg") or u.endswith(".png") or u.endswith(".svg"): k = "img"
                elif u.endswith(".html") or "?" in u and u.split("?")[0].endswith(".html"): k = "html"
                else: k = "other"
                b = by.setdefault(k, {"n": 0, "bytes": 0})
                b["n"] += 1; b["bytes"] += r["bytes"] or 0
            tot = {"n": len(rows), "bytes": sum((r["bytes"] or 0) for r in rows)}
            return by, tot

        rows_phase1 = summarize_reqs()
        by1, tot1 = agg(rows_phase1)

        # ---- phase 2: optional scroll to 03 and verify demo ----
        phase2 = None
        if args.scroll_demo and not args.no_scroll:
            demo_before = {"n": sum(1 for r in rows_phase1 if r["url"].startswith("demo/"))}
            t_scroll = round((time.monotonic() - t_start) * 1000)
            # scroll to listen via hook / anchor
            await ev("(window.__jukeStage && window.__jukeStage.setProgress) ? (window.__jukeStage.setProgress(0.92, true), 'ok') : (document.getElementById('listen').scrollIntoView(), 'fallback')")
            t_demo_start = time.monotonic()
            demo_ready_at = None
            demo_wait_info = {}
            for _ in range(400):
                await pump(0.2)
                st2 = await state()
                probe = await ev("(function(){var f=document.getElementById('demoFrame'); if(!f) return JSON.stringify({ok:false,why:'noframe'}); try { var w=f.contentWindow, d=f.contentDocument; if(!w||!d) return JSON.stringify({ok:false,why:'nodoc'}); var ld=false; try { var nv=w.performance.getEntriesByType('navigation')[0]; ld=!!(nv && nv.loadEventEnd>0); } catch(e){} return JSON.stringify({ok: !!(w.__jukeDemo && d.querySelectorAll('#homeMoods md-filter-chip').length>0 && ld), loadDone: ld, href: String(w.location.href), hasDemo: !!w.__jukeDemo, chips: d.querySelectorAll('#homeMoods md-filter-chip').length, demoRunning: w.__jukeDemo ? !!w.__jukeDemo.running : null, demoAtm: w.__jukeDemo ? w.__jukeDemo.atmosphere : null, readyState: d.readyState}); } catch(e){ return JSON.stringify({ok:false,why:'err:'+e}); } })()")
                demo_wait_info = json.loads(probe) if probe else {}
                if demo_wait_info.get("ok"):
                    demo_ready_at = round((time.monotonic() - t_demo_start) * 1000)
                    break
            await pump(0.8)
            shot_demo = await capture("demo")
            inter = await ev(r"""(function(){
              var f = document.getElementById('demoFrame');
              var d = f && f.contentDocument; if (!d) return JSON.stringify({ok:false, why:'no doc'});
              var out = { ok: true, url: f.contentWindow.location.href, dataDemo: document.documentElement.getAttribute('data-demo') };
              var w = f.contentWindow;
              out.before = w.__jukeDemo ? { running: !!w.__jukeDemo.running, atmosphere: w.__jukeDemo.atmosphere } : null;
              var btn = d.getElementById('btnPlay');
              out.hasBtn = !!btn;
              try { if (btn) btn.click(); } catch(e) { out.clickErr = String(e); }
              // 切气氛：点第二张心情胶囊
              var chips = d.querySelectorAll('#homeMoods md-filter-chip');
              out.chips = chips.length;
              var pickIdx = -1;
              for (var ci = 0; ci < chips.length; ci++) { var mm = (chips[ci].getAttribute('data-mood') || '').trim(); if (mm && mm !== (w.__jukeDemo && w.__jukeDemo.atmosphere)) { pickIdx = ci; break; } }
              try { if (pickIdx >= 0) { chips[pickIdx].click(); out.clickedChip = (chips[pickIdx].getAttribute('data-mood') || '').trim(); } } catch(e) { out.chipErr = String(e); }
              // elementFromPoint at iframe center -> the iframe itself
              var r = f.getBoundingClientRect();
              var el = document.elementFromPoint(Math.max(1, Math.min(innerWidth-1, r.left + r.width/2)), Math.max(1, Math.min(innerHeight-1, r.top + r.height/2)));
              out.hit = el ? (el.tagName + '#' + el.id) : null;
              out.rect = {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)};
              out.y0 = window.scrollY;
              return JSON.stringify(out);
            })()""")
            await pump(0.7)
            inter2 = await ev(r"""(function(){
              var f = document.getElementById('demoFrame'); var d = f && f.contentDocument; var w = f && f.contentWindow;
              var out = { y: window.scrollY, scrollP: window.__jukeStage ? window.__jukeStage.getProgress() : null };
              out.demoState = w && w.__jukeDemo ? { running: !!w.__jukeDemo.running, atmosphere: w.__jukeDemo.atmosphere } : null;
              var audio = d && d.getElementById('demoAudio');
              out.audioPlaying = audio ? !audio.paused : null;
              // wheel 转发：在 iframe 文档里派发滚轮，应被父页面 interceptWheel 接走（从 03 继续向下 → 04）
              try {
                var yBefore = window.scrollY;
                var ev = new w.WheelEvent('wheel', { deltaY: 120, deltaMode: 0, bubbles: true, cancelable: true });
                d.body.dispatchEvent(ev);
                out.wheelDispatched = true; out.wheelPrevented = ev.defaultPrevented; out.wheelYBefore = yBefore;
              } catch(e) { out.wheelErr = String(e); }
              return JSON.stringify(out);
            })()""")
            await pump(1.2)
            inter3 = await ev(r"""(function(){
              return JSON.stringify({ y: window.scrollY, scrollP: window.__jukeStage ? window.__jukeStage.getProgress() : null,
                scroll02Top: Math.round((document.getElementById('scenes') || {}).getBoundingClientRect ? document.getElementById('scenes').getBoundingClientRect().top + window.scrollY : -1) });
            })()""")
            await pump(0.2)
            rows_all = summarize_reqs()
            by_all, tot_all = agg(rows_all)
            phase2 = {
                "t_scroll_ms": t_scroll, "demo_ready_ms": demo_ready_at,
                "interact": json.loads(inter) if inter else None,
                "after": json.loads(inter2) if inter2 else None,
                "after_wheel": json.loads(inter3) if inter3 else None,
                "demo_wait": demo_wait_info,
                "shot": shot_demo,
                "demo_reqs_total": sum(1 for r in rows_all if r["url"].startswith("demo/")),
                "demo_bytes_total": sum((r["bytes"] or 0) for r in rows_all if r["url"].startswith("demo/")),
                "totals_all": tot_all, "by_kind_all": by_all,
                "demo_req_list": [r for r in rows_all if r["url"].startswith("demo/")][:40],
            }

        res = {
            "label": args.label, "url": url, "throttle_kbps": args.throttle_kbps, "latency_ms": args.latency_ms,
            "first_poster_ms": first_poster_at, "amp_state_at_break": st_at_break.get("amp") if st_at_break else None,
            "amp_break_ms": t_amp_state, "amp_ready_ms": first_amp_ready_at,
            "state_after": {k: st_after.get(k) for k in ("amp", "ampLog", "statusLog", "readyEventAt", "errorEventAt", "errorEvent", "lcp", "errors", "domContentLoaded", "loadEvent", "fontStatus", "juke")},
            "phase1": {"totals": tot1, "by_kind": by1, "reqs": rows_phase1},
            "phase2": phase2,
            "console_errors": errors,
            "console_warnings": warns[:10],
            "shots": {"poster": poster_shot, "ready": shot_ready},
        }
        p = out / ("perfpage-%s.json" % args.label)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({
            "label": args.label, "first_poster_ms": first_poster_at, "amp": res["amp_state_at_break"], "amp_break_ms": t_amp_state,
            "amp_ready_ms": first_amp_ready_at, "lcp": (st_after.get("lcp") or {}),
            "phase1_totals": tot1, "phase1_by_kind": by1,
            "phase2": ({"demo_ready_ms": phase2["demo_ready_ms"], "demo_wait": phase2.get("demo_wait"), "interact": phase2["interact"], "after": phase2["after"], "after_wheel": phase2.get("after_wheel"),
                        "demo_reqs_total": phase2["demo_reqs_total"], "demo_bytes_total": phase2["demo_bytes_total"]} if phase2 else None),
            "console_errors": errors[:5], "console_warnings": warns[:5], "saved": str(p),
        }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
