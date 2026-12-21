# -*- coding: utf-8 -*-
"""AmpAnim 首次加载性能测量（CDP）：mount→ready 用时、请求数/字节、后台渐进加载、
单帧渲染耗时、console 报错。配合 scripts/amp_anim_shot.py 做前后对比。

用法（http 5511 + Edge CDP 9530 已启动，docs/_amp_test.html 已放好）：
    python scripts/amp_anim_perf.py --label before
    python scripts/amp_anim_perf.py --label after --wait-bg 8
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

PORT = 9530
PAGE_URL = "http://127.0.0.1:5511/_amp_test.html"
OUT = Path(r"F:\Audio\jazzamb-v3\data\animtest")

INIT_SCRIPT = r"""
(function(){
  window.__perf = { navStart: performance.now(), t0: performance.now() };
  window.addEventListener('ampanim-ready', function(){
    window.__perf.readyAt = performance.now();
  });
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
    return 'other'


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--ready-timeout", type=float, default=90.0)
    ap.add_argument("--wait-bg", type=float, default=10.0, help="ready 后继续观察后台加载的秒数")
    ap.add_argument("--frames", default="1,24,48,72,96")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--query", default="", help="附加 URL 查询串，如 adaptive=0")
    ap.add_argument("--throttle-kbps", type=float, default=0, help="CDP 模拟下行带宽（kbps），0=不限")
    ap.add_argument("--latency-ms", type=float, default=0, help="CDP 模拟网络 RTT（ms）")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json", timeout=5).read())
    tab = next(x for x in tabs if "_amp_test" in x.get("url", "") and x.get("type") == "page")

    errs, warns, reqs, finished, failures = [], [], {}, {}, []
    inflight = set()
    evlog = []  # (t, kind, url)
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
                reqs[rid] = {"url": url, "kind": classify(url), "t": time.monotonic() - T0, "type": p.get("type")}
                inflight.add(rid)
                evlog.append((time.monotonic() - T0, "req", classify(url)))
            elif method == "Network.loadingFinished":
                rid = p.get("requestId")
                inflight.discard(rid)
                info = reqs.get(rid)
                if info:
                    info["bytes"] = p.get("encodedDataLength", 0)
                    info["tDone"] = time.monotonic() - T0
                    finished[rid] = info
                    evlog.append((time.monotonic() - T0, "done", info["kind"]))
            elif method == "Network.loadingFailed":
                rid = p.get("requestId")
                inflight.discard(rid)
                info = reqs.get(rid, {})
                failures.append({"url": info.get("url"), "err": p.get("errorText"), "canceled": bool(p.get("canceled"))})

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            fut = asyncio.get_event_loop().create_future()
            pending[mine] = fut
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if "id" in m:
                    f = pending.pop(m["id"], None)
                    if f is not None and not f.done():
                        f.set_result(m)
                    elif "id" == mine:
                        pass
                else:
                    collect(m)
                if fut.done():
                    break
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

        async def ev(expr, await_promise=False):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": await_promise})
            res = r.get("result", {})
            if res.get("subtype") == "error":
                errs.append("eval error: " + str(res.get("description", ""))[:300])
            return res.get("value")

        await send("Runtime.enable")
        await send("Log.enable")
        await send("Network.enable")
        await send("Page.enable")
        await send("Network.setCacheDisabled", {"cacheDisabled": True})
        if args.throttle_kbps and args.throttle_kbps > 0:
            await send("Network.emulateNetworkConditions", {
                "offline": False,
                "latency": args.latency_ms,
                "downloadThroughput": args.throttle_kbps * 1024 / 8,
                "uploadThroughput": args.throttle_kbps * 1024 / 8,
            })
        await send("Emulation.setDeviceMetricsOverride", {"width": args.width, "height": args.height, "deviceScaleFactor": 1, "mobile": False})
        await send("Emulation.setVisibleSize", {"width": args.width, "height": args.height})
        await send("Page.addScriptToEvaluateOnNewDocument", {"source": INIT_SCRIPT})

        # 标记导航开始
        nav_t = time.monotonic()
        done_nav = asyncio.get_event_loop().create_future()

        async def watch_nav():
            # 主动 pump 等待 loadEventFired
            pass

        q = ("perf=%d" % int(time.time() * 1000)) + (("&" + args.query) if args.query else "")
        nav_url = PAGE_URL + "?" + q
        await send("Page.navigate", {"url": nav_url})
        T0 = time.monotonic()
        reqs.clear(); finished.clear(); failures.clear(); inflight.clear(); evlog.clear()
        errs.clear(); warns.clear()

        deadline = time.monotonic() + args.ready_timeout
        ready = False
        ready_wall = None
        while time.monotonic() < deadline:
            await pump(0.02)
            try:
                v = await ev("!!(window.AmpAnim && AmpAnim.ready === true)")
            except Exception:
                v = False
            if v:
                ready = True
                ready_wall = time.monotonic() - T0
                break
        if not ready:
            print("ERROR: not ready", errs[:5])
            sys.exit(1)
        await pump(0.15)
        snap_ready = await ev(
            "JSON.stringify((function(){var a=window.AmpAnim;var d=a._debug||{};var p=d.perf||{};"
            "return {readyAt:window.__perf.readyAt, navAt:window.__perf.navStart, perf:p, hasPerf:!!(d.perf),"
            "bakeActive:!!d.bakeActive, frame:a.frame, dpr:d.ctx&&d.ctx.dpr, "
            "sets:(d.ctx&&d.ctx.bake&&d.ctx.bake.sets||[]).map(function(s){return {name:s.name,n:(s.textures?s.textures.size:0),status:s.status||''};}), "
            "canvas:(function(){var c=document.querySelector('canvas');return c?[c.width,c.height]:null;})()};})())"
        )

        # 此刻的网络快照（首屏就绪时）
        ready_req = list(finished.values())
        ready_inflight = [reqs[r] for r in inflight if r in reqs]

        # 资源计时（page performance.now 基准）：核心资源(js/glb/manifest/uv/a 套)就绪 → ready 的尾耗时
        rt_raw = await ev("JSON.stringify(performance.getEntriesByType('resource').map(function(r){return [r.name,r.startTime,r.responseEnd,r.transferSize];}))")
        rt = json.loads(rt_raw) if rt_raw else []
        core_kinds = ('js', 'glb', 'bake_manifest', 'bake_uv', 'bake_set_a')
        core_done = max([r[2] for r in rt if classify(r[0]) in core_kinds] or [0])
        http_done = max([r[2] for r in rt if r[0].startswith('http')] or [0])
        snap_ready_obj = json.loads(snap_ready) if snap_ready else {}
        ready_page_ms = snap_ready_obj.get("readyAt")
        resource_timing = {
            "core_resp_end_ms": round(core_done, 1),
            "http_resp_end_ms_at_snapshot": round(http_done, 1),
            "ready_at_ms": round(ready_page_ms, 1) if ready_page_ms else None,
            "core_to_ready_ms": round(ready_page_ms - core_done, 1) if ready_page_ms else None,
            "http_to_ready_ms": round(ready_page_ms - http_done, 1) if ready_page_ms else None,
        }

        # 观察后台加载
        await pump(args.wait_bg)
        snap_bg = await ev(
            "JSON.stringify((function(){var a=window.AmpAnim;var d=a._debug||{};var p=d.perf||{};"
            "return {readyAt:window.__perf.readyAt, perf:p, "
            "sets:(d.ctx&&d.ctx.bake&&d.ctx.bake.sets||[]).map(function(s){return {name:s.name,n:(s.textures?s.textures.size:0),status:s.status||''};}),"
            "dpr:d.ctx&&d.ctx.dpr, canvas:(function(){var c=document.querySelector('canvas');return c?[c.width,c.height]:null;})()};})())"
        )

        # 逐帧渲染耗时（当前已加载状态下）
        frames = [int(round(float(x))) for x in args.frames.split(",") if x.strip()]
        frame_ms = {}
        for f in frames:
            ms = await ev(
                "(function(){var t=performance.now(); AmpAnim.setFrame(%d); return performance.now()-t;})()" % f
            )
            frame_ms[str(f)] = round(ms, 2) if ms is not None else None
        await ev("AmpAnim.setFrame(1); 1")

        api_check = await ev(
            "(function(){var a=window.AmpAnim; a.scrub(0); var f0=a.frame; a.scrub(1); var f1=a.frame; a.scrub(0.5); var fm=a.frame;"
            "a.setFrame(1); return JSON.stringify({hasMount:typeof a.mount==='function',hasSetFrame:typeof a.setFrame==='function',"
            "hasScrub:typeof a.scrub==='function',scrub0:f0,scrubHalf:fm,scrub1:f1,afterSetFrame:a.frame});})()"
        )

        final_state = await ev(
            "JSON.stringify({ready: AmpAnim.ready, frame: AmpAnim.frame, error: AmpAnim.error, "
            "dpr:(AmpAnim._debug&&AmpAnim._debug.ctx&&AmpAnim._debug.ctx.dpr), "
            "canvas:(function(){var c=document.querySelector('canvas');return c?[c.width,c.height]:null;})()})"
        )

    # 汇总
    by_kind = {}
    for info in finished.values():
        k = by_kind.setdefault(info["kind"], {"count": 0, "bytes": 0})
        k["count"] += 1
        k["bytes"] += info.get("bytes", 0)
    ready_by_kind = {}
    for info in ready_req:
        k = ready_by_kind.setdefault(info["kind"], {"count": 0, "bytes": 0})
        k["count"] += 1
        k["bytes"] += info.get("bytes", 0)

    total_finished = sum(v["count"] for v in by_kind.values())
    ready_total = len(ready_req)

    def ms(x):
        return round(x, 1) if isinstance(x, (int, float)) else x

    result = {
        "label": args.label,
        "query": args.query,
        "throttle_kbps": args.throttle_kbps,
        "latency_ms": args.latency_ms,
        "url": nav_url,
        "ready_wall_s": ms(ready_wall),
        "ready_in_page_ms": ms(json.loads(snap_ready).get("readyAt")) if snap_ready else None,
        "ready_snapshot": json.loads(snap_ready) if snap_ready else None,
        "bg_snapshot": json.loads(snap_bg) if snap_bg else None,
        "at_ready": {
            "requests_finished": ready_total,
            "inflight": len(ready_inflight),
            "bytes": sum(v["bytes"] for v in ready_by_kind.values()),
            "by_kind": ready_by_kind,
        },
        "after_wait_bg": {
            "wait_s": args.wait_bg,
            "requests_finished": total_finished,
            "inflight": len(inflight),
            "bytes": sum(v["bytes"] for v in by_kind.values()),
            "by_kind": by_kind,
        },
        "frame_render_ms": frame_ms,
        "resource_timing": resource_timing,
        "api_check": json.loads(api_check) if api_check else None,
        "final_state": json.loads(final_state) if final_state else None,
        "console_errors": errs,
        "console_warnings": warns[:10],
        "network_failures": [f for f in failures if not f.get("canceled")],
        "timeline": {
            "first_req_t": round(min([i["t"] for i in finished.values() if "t" in i] or [0]), 2),
            "last_done_t": round(max([i.get("tDone", 0) for i in finished.values()] or [0]), 2),
        },
    }
    path = out / ("perf_%s.json" % args.label)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("label", "ready_wall_s", "ready_in_page_ms", "at_ready", "after_wait_bg", "frame_render_ms", "api_check", "final_state")}, ensure_ascii=False, indent=1))
    print("perf snapshot:", result["ready_snapshot"].get("perf") if result["ready_snapshot"] else None)
    print("sets@ready:", result["ready_snapshot"].get("sets") if result["ready_snapshot"] else None)
    print("sets@bg:", result["bg_snapshot"].get("sets") if result["bg_snapshot"] else None)
    print("console errors:", len(errs), errs[:5])
    print("console warnings:", len(warns), warns[:5])
    print("network failures:", len(result["network_failures"]), result["network_failures"][:3])
    print("saved:", path)


if __name__ == "__main__":
    asyncio.run(main())
