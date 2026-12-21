# -*- coding: utf-8 -*-
"""AmpAnim 降级路径验收：opts.bake=false（显式 PBR）与 bakeBase 缺失（烘焙自动退回 PBR）。
检查 HDRI/PMREM、灯组、阴影贴图、AO 是否仍按旧逻辑工作，截图并存 JSON。

用法：python scripts/amp_anim_fallback_check.py --label after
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
BASE = "http://127.0.0.1:5511/_amp_test_pbr.html"
OUT = Path(r"F:\Audio\jazzamb-v3\data\animtest")

INIT = r"""
(function(){ window.__perf = {}; window.addEventListener('ampanim-ready', function(){ window.__perf.readyAt = performance.now(); });
 window.addEventListener('ampanim-error', function(e){ window.__perf.error = String((e.detail && e.detail.message) || e.detail); }); })();
"""

STATE_EXPR = (
    "JSON.stringify((function(){var a=window.AmpAnim;var d=a._debug||{};var c=d.ctx||{};var r=d.renderer;"
    "var lights=d.lights||{};var env=d.scene&&d.scene.environment;"
    "return {ready:a.ready,error:a.error,frame:a.frame,readyAt:window.__perf.readyAt?+window.__perf.readyAt.toFixed(1):null,"
    "bakeActive:!!d.bakeActive, mode:(d.perf&&d.perf.mode)||'', hasEnv:!!env, envType:env?(env.isCubeTexture?'cube':(env.isTexture?'tex':'other')):'none',"
    "lights:Object.keys(lights), dirKeyShadow:!!(lights.key&&lights.key.castShadow), shadowMapEnabled:!!(r&&r.shadowMap.enabled),"
    "aoCount:d.aoApplied||0, dpr:c.dpr, canvas:[document.querySelector('canvas').width,document.querySelector('canvas').height],"
    "floor:!!d.bakeFloor, post:!!(c.post&&c.post.enabled), perf:(d.perf&&d.perf.marks)||null};})())"
)


async def run_case(tab_ws, args, name, url, expect_bake_active, out_dir):
    errs, warns = [], []

    async with websockets.connect(tab_ws, max_size=None) as ws:
        cid = 0
        pending = {}

        def collect(m):
            method = m.get("method")
            p = m.get("params", {})
            if method == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                errs.append((d.get("text", "") + " " + ((d.get("exception") or {}).get("description") or "")).strip()[:300])
            elif method == "Runtime.consoleAPICalled":
                typ = p.get("type")
                text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300]
                if typ in ("error", "assert"):
                    errs.append("console.%s: %s" % (typ, text))
                elif typ == "warning":
                    warns.append(text)
            elif method == "Log.entryAdded":
                e = p.get("entry", {})
                if e.get("level") == "error":
                    errs.append("[%s] %s" % (e.get("source"), e.get("text", "")[:300]))
                elif e.get("level") == "warning":
                    warns.append(e.get("text", "")[:300])

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            fut = asyncio.get_event_loop().create_future()
            pending[mine] = fut
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while not fut.done():
                m = json.loads(await ws.recv())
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
            while time.monotonic() < end:
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=min(0.1, max(0.01, end - time.monotonic()))))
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

        async def capture(path):
            r = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
            path.write_bytes(base64.b64decode(r["data"]))

        await send("Runtime.enable")
        await send("Log.enable")
        await send("Page.enable")
        await send("Network.enable")
        await send("Network.setCacheDisabled", {"cacheDisabled": True})
        await send("Emulation.setDeviceMetricsOverride", {"width": args.width, "height": args.height, "deviceScaleFactor": 1, "mobile": False})
        await send("Emulation.setVisibleSize", {"width": args.width, "height": args.height})
        await send("Page.addScriptToEvaluateOnNewDocument", {"source": INIT})
        await send("Page.navigate", {"url": url})
        errs.clear(); warns.clear()

        deadline = time.monotonic() + args.ready_timeout
        ready = False
        while time.monotonic() < deadline:
            await pump(0.1)
            try:
                if await ev("!!(window.AmpAnim && AmpAnim.ready === true)"):
                    ready = True
                    break
            except Exception:
                pass
        await pump(0.4)
        if not ready:
            await capture(out_dir / ("%s_%s_error.png" % (args.prefix, name)))
            state = await ev(STATE_EXPR)
            print("CASE", name, "NOT READY", state, errs[:4], warns[:4])
            return {"name": name, "ready": False, "errors": errs, "warnings": warns}

        await ev("AmpAnim.setFrame(1); 1")
        await pump(0.5)
        state = json.loads(await ev(STATE_EXPR))
        await capture(out_dir / ("%s%s.png" % (args.prefix, name)))
        api = await ev(
            "(function(){var a=window.AmpAnim; a.scrub(0); var f0=a.frame; a.scrub(1); var f1=a.frame; a.scrub(0.5); var fm=a.frame; a.setFrame(1);"
            "return JSON.stringify({scrub0:f0,scrubHalf:fm,scrub1:f1,frame:a.frame,hasMount:typeof a.mount==='function'});})()"
        )
        print("CASE", name, "readyAt=", state.get("readyAt"), "bakeActive=", state.get("bakeActive"), "mode=", state.get("mode"),
              "hasEnv=", state.get("hasEnv"), "lights=", len(state.get("lights") or []), "shadow=", state.get("shadowMapEnabled"),
              "ao=", state.get("aoCount"), "errors=", len(errs), "warnings=", len(warns))
        if warns:
            print("   warnings:", warns[:4])
        if errs:
            print("   errors:", errs[:4])
        return {
            "name": name, "ready": True, "state": state, "api": json.loads(api) if api else None,
            "expect_bake_active": expect_bake_active,
            "bake_matches": state.get("bakeActive") == expect_bake_active,
            "errors": errs, "warnings": warns,
        }


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="fallback")
    ap.add_argument("--prefix", default="fb_")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--ready-timeout", type=float, default=120.0)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=5).read())
    tab = next(x for x in tabs if "_amp_test" in x.get("url", "") and x.get("type") == "page")
    ws_url = tab["webSocketDebuggerUrl"]

    results = []
    # 1) 显式关闭烘焙 → PBR 降级路径（HDRI + PMREM + AO + 灯组 + 阴影）
    results.append(await run_case(ws_url, args, "pbr_nobake", BASE + "?bake=0&t=%d" % int(time.time() * 1000), False, out))
    # 2) 烘焙目录不存在 → 自动退回 PBR 降级路径（应有一条 warning）
    results.append(await run_case(ws_url, args, "pbr_fallback", BASE + "?bakeBase=assets/models/__missing_bake__/&t=%d" % int(time.time() * 1000), False, out))
    # 3) 正常烘焙（对照，同一页面）
    results.append(await run_case(ws_url, args, "bake_normal", BASE + "?t=%d" % int(time.time() * 1000), True, out))

    path = out / ("fallback_%s.json" % args.label)
    path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved:", path)


if __name__ == "__main__":
    asyncio.run(main())
