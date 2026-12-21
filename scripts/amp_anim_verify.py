# -*- coding: utf-8 -*-
"""AmpAnim 渐进加载运行时验收：等全部烘焙套件后台加载完 → 逐帧截图 → 校验套件解析 →
可选自适应 DPR 压测（rAF 连续渲染）→ 输出 JSON。

用法（http 5511 + Edge CDP 9530 已启动，docs/_amp_test.html 已放好）：
    python scripts/amp_anim_verify.py --label after --out data/animtest/_perf_after --prefix a_
    python scripts/amp_anim_verify.py --label after --adaptive-test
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

PORT = 9530
PAGE_URL = "http://127.0.0.1:5511/_amp_test.html"
OUT = Path(r"F:\Audio\jazzamb-v3\data\animtest")

INIT_SCRIPT = r"""
(function(){
  window.__perf = { navStart: performance.now() };
  window.addEventListener('ampanim-ready', function(){ window.__perf.readyAt = performance.now(); });
  window.addEventListener('ampanim-error', function(e){
    window.__perf.errorAt = performance.now();
    window.__perf.error = String((e.detail && e.detail.message) || e.detail);
  });
})();
"""


def classify(url):
    if url.endswith('.glb'):
        return 'glb'
    if '.hdr' in url:
        return 'hdr'
    if 'bake_index.json' in url:
        return 'bake_manifest'
    if 'bake_uv.bin' in url:
        return 'bake_uv'
    if '/bake/' in url and url.endswith('.jpg'):
        seg = url.split('/bake/')[-1].split('/')[0]
        if len(seg) == 1 and seg.isalpha():
            return 'bake_set_' + seg
        return 'bake_img'
    if 'ao_index.json' in url or 'ao_uv.bin' in url or '/ao/' in url:
        return 'ao'
    if url.endswith('.js'):
        return 'js'
    if url.endswith('.html'):
        return 'html'
    if url.startswith('blob:'):
        return 'gltf_blob'
    return 'other'


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="verify")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--prefix", default="")
    ap.add_argument("--frames", default="1,24,48,72,96")
    ap.add_argument("--ready-timeout", type=float, default=90.0)
    ap.add_argument("--wait-all", type=float, default=180.0)
    ap.add_argument("--settle", type=float, default=0.3)
    ap.add_argument("--no-reload", action="store_true")
    ap.add_argument("--adaptive-test", action="store_true")
    ap.add_argument("--jump-test", action="store_true", help="ready 后立刻 setFrame(90)（f 套未加载）：验证顶替 + 优先加载 + 自动替换")
    ap.add_argument("--query", default="")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json", timeout=5).read())
    tab = next(x for x in tabs if "_amp_test" in x.get("url", "") and x.get("type") == "page")

    errs, warns, reqs, finished, failures = [], [], {}, {}, []
    inflight = set()
    T0 = time.monotonic()

    async with websockets.connect(tab["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0
        pending = {}

        def collect(m):
            method = m.get("method")
            p = m.get("params", {})
            if method == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                errs.append((d.get("text", "") + " " + ((d.get("exception") or {}).get("description") or "")).strip()[:400])
            elif method == "Runtime.consoleAPICalled":
                typ = p.get("type")
                text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:400]
                if typ in ("error", "assert"):
                    errs.append("console.%s: %s" % (typ, text))
                elif typ == "warning":
                    warns.append(text)
            elif method == "Log.entryAdded":
                e = p.get("entry", {})
                if e.get("level") == "error":
                    errs.append(("[%s] " % e.get("source")) + e.get("text", "")[:400])
                elif e.get("level") == "warning":
                    warns.append(e.get("text", "")[:400])
            elif method == "Network.requestWillBeSent":
                rid = p.get("requestId")
                url = p.get("request", {}).get("url", "")
                reqs[rid] = {"url": url, "kind": classify(url), "t": round(time.monotonic() - T0, 2)}
                inflight.add(rid)
            elif method == "Network.loadingFinished":
                rid = p.get("requestId")
                inflight.discard(rid)
                info = reqs.get(rid)
                if info:
                    info["bytes"] = p.get("encodedDataLength", 0)
                    info["tDone"] = round(time.monotonic() - T0, 2)
                    finished[rid] = info
            elif method == "Network.loadingFailed":
                rid = p.get("requestId")
                inflight.discard(rid)
                info = reqs.get(rid, {})
                if not p.get("canceled"):
                    failures.append({"url": info.get("url"), "err": p.get("errorText")})

        async def send(method, params=None, timeout=120.0):
            nonlocal cid
            cid += 1
            mine = cid
            fut = asyncio.get_event_loop().create_future()
            pending[mine] = fut
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            deadline = time.monotonic() + timeout
            while not fut.done():
                left = deadline - time.monotonic()
                if left <= 0:
                    raise RuntimeError("CDP timeout: %s" % method)
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=min(0.2, left)))
                except asyncio.TimeoutError:
                    continue
                if "id" in m:
                    f = pending.pop(m["id"], None)
                    if f is not None and not f.done():
                        f.set_result(m)
                else:
                    collect(m)
            r = fut.result()
            if "error" in r:
                raise RuntimeError("%s: %s" % (method, r["error"]))
            return r.get("result", {})

        async def pump(seconds):
            end = time.monotonic() + seconds
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    break
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=min(0.1, left)))
                    if "id" in m:
                        f = pending.pop(m["id"], None)
                        if f is not None and not f.done():
                            f.set_result(m)
                    else:
                        collect(m)
                except asyncio.TimeoutError:
                    pass

        async def ev(expr, await_promise=False, timeout=120.0):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": await_promise}, timeout=timeout)
            res = r.get("result", {})
            if res.get("subtype") == "error":
                errs.append("eval error: " + str(res.get("description", ""))[:300])
            return res.get("value")

        async def evj(expr, await_promise=False, timeout=120.0):
            v = await ev(expr, await_promise, timeout)
            return json.loads(v) if v else None

        async def capture(name):
            r = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
            path = out / name
            path.write_bytes(base64.b64decode(r["data"]))
            return path

        await send("Runtime.enable")
        await send("Log.enable")
        await send("Network.enable")
        await send("Page.enable")
        await send("Network.setCacheDisabled", {"cacheDisabled": True})
        await send("Emulation.setDeviceMetricsOverride", {"width": args.width, "height": args.height, "deviceScaleFactor": 1, "mobile": False})
        await send("Emulation.setVisibleSize", {"width": args.width, "height": args.height})
        await send("Page.addScriptToEvaluateOnNewDocument", {"source": INIT_SCRIPT})

        if not args.no_reload:
            reqs.clear(); finished.clear(); failures.clear(); inflight.clear(); errs.clear(); warns.clear()
            q = ("verify=%d" % int(time.time() * 1000)) + (("&" + args.query) if args.query else "")
            await send("Page.navigate", {"url": PAGE_URL + "?" + q})
            T0 = time.monotonic()

        # 等 ready
        deadline = time.monotonic() + args.ready_timeout
        ready = False
        while time.monotonic() < deadline:
            await pump(0.05)
            try:
                if await ev("!!(window.AmpAnim && AmpAnim.ready === true)"):
                    ready = True
                    break
            except Exception:
                pass
        await pump(0.15)
        if not ready:
            await capture("_error.png")
            print("ERROR: not ready", errs[:4], warns[:4])
            sys.exit(1)

        snap_ready = await evj(
            "JSON.stringify({readyAt:+((window.__perf&&window.__perf.readyAt)||0).toFixed(1),"
            "stats: AmpAnim._debug.bakeStats(), frame: AmpAnim.frame, "
            "hasDebug: !!(window.AmpAnim && AmpAnim._debug)})"
        )
        ready_finished = list(finished.values())
        ready_inflight = [reqs[r] for r in inflight if r in reqs]
        # 首帧（刚 ready 的瞬间，只有首屏套件）：截图留档，用来核对"首屏清晰度"
        await capture("%sready_001.png" % args.prefix)

        # 可选：ready 后立刻跳到未加载的 frame 90，验证顶替 → 优先加载 → 加载完自动替换
        jump_result = None
        if args.jump_test:
            jt0 = time.monotonic()
            await ev("AmpAnim.setFrame(90); 1")
            await pump(0.05)
            first = await evj(
                "JSON.stringify((function(){var d=AmpAnim._debug;var bk=d.ctx.bake;"
                "return {frame:AmpAnim.frame, rawKey:bk._rawKey||'', resolvedKey:bk._resolvedKey||'',"
                "sets:bk.sets.map(function(s){return s.name+':'+s.status+':'+s.textures.size;})};})())"
            )
            await capture("%sready_jump90_substitute.png" % args.prefix)
            replaced_at = None
            while time.monotonic() - jt0 < 60.0:
                await pump(0.25)
                cur = await evj(
                    "JSON.stringify((function(){var d=AmpAnim._debug;var bk=d.ctx.bake;"
                    "return {frame:AmpAnim.frame, rawKey:bk._rawKey||'', resolvedKey:bk._resolvedKey||'',"
                    "sets:bk.sets.map(function(s){return s.name+':'+s.status+':'+s.textures.size;})};})())"
                )
                if cur.get("resolvedKey") == cur.get("rawKey") and cur.get("rawKey"):
                    replaced_at = round(time.monotonic() - jt0, 2)
                    jump_result = {"immediate": first, "afterReplace": cur, "replace_s": replaced_at}
                    break
            if jump_result is None:
                jump_result = {"immediate": first, "afterReplace": cur, "replace_s": None, "timeout": True}
            await pump(0.2)
            await capture("%sready_jump90_replaced.png" % args.prefix)
            await ev("AmpAnim.setFrame(1); 1")
            print("jump-test: immediate resolved=%s -> replaced at %ss (raw=%s)" % (
                first.get("resolvedKey"), replaced_at, jump_result["afterReplace"].get("rawKey")))

        # 等全部套件后台加载完
        t_wait0 = time.monotonic()
        all_loaded = False
        last_stats = None
        while time.monotonic() - T0 < args.wait_all and (time.monotonic() - t_wait0) < args.wait_all:
            st = await evj("JSON.stringify(window.AmpAnim._debug.bakeStats ? AmpAnim._debug.bakeStats() : null)")
            last_stats = st
            if st is None or (st.get("bg") and st["bg"].get("allLoaded")):
                all_loaded = True
                break
            await pump(0.4)
        await pump(0.2)
        snap_all = await evj(
            "JSON.stringify({stats: AmpAnim._debug.bakeStats(), sets: (AmpAnim._debug.ctx.bake.sets||[]).map(function(s){return {name:s.name,status:s.status,n:s.textures.size,floor:!!s.floorTx,floor2:!!s.floorTex,failed:s.failed};}),"
            "canvas:[document.querySelector('canvas').width, document.querySelector('canvas').height], frame: AmpAnim.frame})"
        )
        all_finished = list(finished.values())

        # API 契约自检
        api_check = await evj(
            "(function(){var a=window.AmpAnim; a.scrub(0); var f0=a.frame; a.scrub(1); var f1=a.frame; a.scrub(0.5); var fm=a.frame;"
            "var t0=performance.now(); a.setTime(2); var ft=a.frame; var hasS=a.scrubProgress===a.scrub; a.setFrame(1);"
            "return JSON.stringify({hasMount:typeof a.mount==='function',hasSetFrame:typeof a.setFrame==='function',"
            "hasScrub:typeof a.scrub==='function',hasSetTime:typeof a.setTime==='function',scrubProgressAlias:hasS,"
            "scrub0:f0,scrubHalf:fm,scrub1:f1,setTime2:ft,afterSetFrame:a.frame});})()"
        )

        # 逐帧截图 + 套件解析校验
        frames = [int(round(float(x))) for x in args.frames.split(",") if x.strip()]
        frame_info = {}
        for f in frames:
            await ev("AmpAnim.setFrame(%d); 1" % f)
            try:
                await ev("new Promise(function(r){requestAnimationFrame(function(){requestAnimationFrame(function(){r(1);});});})", await_promise=True, timeout=60)
            except Exception:
                pass
            await pump(args.settle)
            info = await evj(
                "JSON.stringify((function(){var d=AmpAnim._debug;var bk=d.ctx.bake;"
                "return {frame:AmpAnim.frame, dpr:d.ctx.dpr, canvas:[document.querySelector('canvas').width,document.querySelector('canvas').height],"
                "rawKey:bk._rawKey||'', resolvedKey:bk._resolvedKey||'', weights:[+bk.weights.value.x.toFixed(3),+bk.weights.value.y.toFixed(3),+bk.weights.value.z.toFixed(3)],"
                "adaptiveDrops:(d.adaptive?d.adaptive.drops.length:0), lastSyncMs:d.adaptive?d.adaptive.lastSyncMs:0, lastPaintMs:d.adaptive?d.adaptive.lastPaintMs:0};})())"
            )
            page = await capture("%s%03d.png" % (args.prefix, f))
            frame_info[str(f)] = info
            print("shot %-24s frame=%s raw=%s resolved=%s dpr=%s drops=%s" % (
                page.name, info.get("frame"), info.get("rawKey"), info.get("resolvedKey"),
                info.get("dpr"), info.get("adaptiveDrops")))

        # 自适应 DPR 压测：连续 rAF 渲染（模拟页面滚动时的逐帧 setFrame）
        adaptive_result = None
        if args.adaptive_test:
            before_ad = await evj("JSON.stringify({dpr: AmpAnim._debug.ctx.dpr, drops: AmpAnim._debug.adaptive.drops.slice(), enabled: AmpAnim._debug.adaptive.enabled})")
            try:
                loop_res = await ev(
                    "(function(){return new Promise(function(resolve){"
                    "var i=0, n=18, t0=performance.now(), maxMs=0;"
                    "function step(){ var a=performance.now(); AmpAnim.setFrame(18 + (i*4)%76); var c=performance.now()-a; if(c>maxMs) maxMs=c; i++;"
                    "  if(i<n){ requestAnimationFrame(step); } else {"
                    "    var ad=AmpAnim._debug.adaptive;"
                    "    resolve(JSON.stringify({frames:n, totalMs:+(performance.now()-t0).toFixed(1), maxSyncMs:+maxMs.toFixed(1), dpr:AmpAnim._debug.ctx.dpr,"
                    "      drops:ad.drops.slice(), slowStreak:ad.slowStreak, paintStreak:ad.paintStreak, lastPaintMs:ad.lastPaintMs, lastSyncMs:ad.lastSyncMs,"
                    "      canvas:[document.querySelector('canvas').width, document.querySelector('canvas').height]}));"
                    "  } }"
                    "requestAnimationFrame(step); });})()",
                    await_promise=True, timeout=120,
                )
                adaptive_result = {"before": before_ad, "after": json.loads(loop_res) if loop_res else None}
            except Exception as e:
                adaptive_result = {"before": before_ad, "error": str(e)}
            await ev("AmpAnim.setFrame(1); 1")
            await pump(0.4)
            await capture("%sadaptive_after.png" % args.prefix)
            print("adaptive:", json.dumps(adaptive_result, ensure_ascii=False))

        final = await evj("JSON.stringify({ready: AmpAnim.ready, frame: AmpAnim.frame, error: AmpAnim.error, stats: AmpAnim._debug.bakeStats()})")

    def summarize(items):
        by = {}
        for it in items:
            k = by.setdefault(it["kind"], {"count": 0, "bytes": 0})
            k["count"] += 1
            k["bytes"] += it.get("bytes", 0)
        return {
            "requests": sum(v["count"] for v in by.values()),
            "bytes": sum(v["bytes"] for v in by.values()),
            "by_kind": by,
        }

    res = {
        "label": args.label,
        "ready_at_ms": snap_ready.get("readyAt") if snap_ready else None,
        "ready_snapshot": snap_ready,
        "at_ready_network": summarize(ready_finished),
        "at_ready_inflight": len(ready_inflight),
        "all_loaded": all_loaded,
        "all_loaded_network": summarize(all_finished),
        "all_loaded_snapshot": snap_all,
        "api_check": api_check,
        "jump_test": jump_result,
        "frames": frame_info,
        "adaptive_test": adaptive_result,
        "final": final,
        "console_errors": errs,
        "console_warnings": warns[:10],
        "network_failures": failures,
    }
    path = out / ("verify_%s.json" % args.label)
    path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("ready_ms:", res["ready_at_ms"], "| at_ready:", res["at_ready_network"]["requests"], "req", res["at_ready_network"]["bytes"], "B",
          "| all_loaded:", res["all_loaded"], res["all_loaded_network"]["requests"], "req", res["all_loaded_network"]["bytes"], "B")
    print("api:", json.dumps(api_check, ensure_ascii=False))
    print("console errors:", len(errs), errs[:5])
    print("console warnings:", len(warns), warns[:5])
    print("network failures:", len(failures), failures[:3])
    print("saved:", path)


if __name__ == "__main__":
    asyncio.run(main())
