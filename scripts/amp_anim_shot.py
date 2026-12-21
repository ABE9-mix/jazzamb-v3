# -*- coding: utf-8 -*-
"""AmpAnim 运行时验收：通过 CDP 重载测试页、逐帧调用 AmpAnim.setFrame 并截图。

用法（测试页 / Edge 已在 9530 上跑着时）：
    python scripts/amp_anim_shot.py
    python scripts/amp_anim_shot.py --frames 1,72,96
    python scripts/amp_anim_shot.py --no-reload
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
DEFAULT_FRAMES = (1, 24, 48, 72, 96)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", default=",".join(str(f) for f in DEFAULT_FRAMES))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--prefix", default="a")
    ap.add_argument("--no-reload", action="store_true", help="不刷新页面，直接对当前页面截图")
    ap.add_argument("--ready-timeout", type=float, default=60.0)
    ap.add_argument("--settle", type=float, default=0.35, help="每帧渲染后等待合成器出图的时间（秒）")
    ap.add_argument("--wait-bg", type=float, default=90.0,
                    help="等运行时后台渐进加载的其余烘焙套件全部就绪的最长秒数（0=不等；运行时无渐进加载时自动跳过）")
    ap.add_argument("--dpr", type=float, default=0.0,
                    help="可选：重新 mount 并固定 DPR（同时关闭自适应 DPR，如 1.5）；0=沿用页面自身 mount")
    args = ap.parse_args()

    frames = [int(round(float(x))) for x in args.frames.split(",") if x.strip()]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    def get_tab():
        tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json", timeout=5).read())
        return next((x for x in tabs if "_amp_test" in x.get("url", "") and x.get("type") == "page"), None)

    tab = None
    for _ in range(20):
        try:
            tab = get_tab()
            if tab:
                break
        except Exception:
            pass
        await asyncio.sleep(0.5)
    if not tab:
        print("ERROR: 找不到 _amp_test 标签页（CDP 端口 %d）" % args.port)
        sys.exit(2)

    errs, warns, logs, net_fails = [], [], [], []

    async with websockets.connect(tab["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        def collect(m):
            method = m.get("method")
            p = m.get("params", {})
            if method == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                txt = d.get("text", "")
                ex = (d.get("exception") or {}).get("description") or ""
                errs.append((txt + " " + ex).strip()[:500])
            elif method == "Runtime.consoleAPICalled":
                typ = p.get("type")
                text = " ".join(
                    str(a.get("value", a.get("description", ""))) for a in p.get("args", [])
                )[:500]
                if typ in ("error", "assert"):
                    errs.append("console.%s: %s" % (typ, text))
                elif typ == "warning":
                    warns.append(text)
                else:
                    logs.append("%s: %s" % (typ, text))
            elif method == "Log.entryAdded":
                e = p.get("entry", {})
                text = "[%s] %s %s" % (e.get("source"), e.get("level"), e.get("text", ""))
                if e.get("level") == "error":
                    errs.append(text[:500])
                elif e.get("level") == "warning":
                    warns.append(text[:500])
            elif method == "Network.loadingFailed":
                if not p.get("canceled"):
                    net_fails.append("%s %s" % (p.get("errorText"), p.get("type", "")))

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if "id" in m and m.get("id") == mine:
                    if "error" in m:
                        raise RuntimeError("%s: %s" % (method, m["error"]))
                    return m.get("result", {})
                collect(m)

        async def ev(expr, await_promise=False):
            r = await send("Runtime.evaluate", {
                "expression": expr,
                "returnByValue": True,
                "awaitPromise": await_promise,
            })
            res = r.get("result", {})
            if res.get("subtype") == "error":
                errs.append("eval error: " + str(res.get("description", ""))[:400])
            return res.get("value")

        async def pump(seconds):
            """在等待期间持续收 CDP 事件。"""
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=min(0.25, max(0.01, end - time.monotonic()))))
                    collect(m)
                except asyncio.TimeoutError:
                    pass

        async def capture(path):
            r = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
            path.write_bytes(base64.b64decode(r["data"]))

        await send("Runtime.enable")
        await send("Log.enable")
        await send("Network.enable")
        await send("Page.enable")
        await send("Emulation.setDeviceMetricsOverride", {
            "width": args.width, "height": args.height, "deviceScaleFactor": 1, "mobile": False,
        })
        await send("Emulation.setVisibleSize", {"width": args.width, "height": args.height})

        if not args.no_reload:
            await send("Network.setCacheDisabled", {"cacheDisabled": True})
            nav_url = PAGE_URL + "?t=%d" % int(time.time() * 1000)
            await send("Page.navigate", {"url": nav_url})
            # 丢弃导航前旧页面残留的 console/log 缓冲，只统计本次加载之后的事件
            errs.clear()
            warns.clear()
            logs.clear()
            net_fails.clear()

        # 等页面脚本就绪 + AmpAnim.ready
        deadline = time.monotonic() + args.ready_timeout
        ready = False
        while time.monotonic() < deadline:
            await pump(0.5)
            try:
                val = await ev("!!(window.AmpAnim && AmpAnim.ready === true)")
            except Exception:
                val = False
            if val:
                ready = True
                break

        # 可选：固定 DPR 重新 mount（关闭自适应 DPR，保证截图清晰度可复现）
        if ready and args.dpr > 0:
            await ev("(function(){var c=document.querySelector('canvas'); if(!c) return 0;"
                     "AmpAnim.mount(c,{url:'assets/models/amp_anim.glb',env:'assets/env/studio_small_08_1k.hdr',dpr:%s,adaptiveDpr:false}); return 1;})()" % args.dpr)
            deadline2 = time.monotonic() + args.ready_timeout
            while time.monotonic() < deadline2:
                await pump(0.4)
                if await ev("!!(window.AmpAnim && AmpAnim.ready === true)"):
                    break
            print("remount dpr=%s -> ready=%s" % (args.dpr, await ev("!!(window.AmpAnim && AmpAnim.ready === true)")))

        # 渐进加载运行时：等后台套件全部就绪（否则 72/96 帧仍用首屏套件顶替，画面不对）
        if ready and args.wait_bg > 0:
            t_bg = time.monotonic()
            bg_state = None
            while time.monotonic() - t_bg < args.wait_bg:
                await pump(0.4)
                bg_state = await ev(
                    "(function(){try{var d=window.AmpAnim&&AmpAnim._debug; if(!d||!d.bake) return 'no-bake';"
                    "var s=d.bakeStats?d.bakeStats():null; var bg=s&&s.bg; if(bg) return bg.allLoaded?'done':('bg '+bg.done+'/'+bg.total);"
                    "if(d.bake._bgAllLoaded) return 'done'; return 'waiting';}catch(e){return 'err';}})()"
                )
                if bg_state in ("done", "no-bake", "err"):
                    break
            print("bake sets: %s (%.1fs)" % (bg_state, time.monotonic() - t_bg))

        state = await ev("JSON.stringify({ready: !!(window.AmpAnim && AmpAnim.ready), frame: window.AmpAnim && AmpAnim.frame, "
                         "progress: window.AmpAnim && AmpAnim.progress, clips: window.AmpAnim && AmpAnim.animations, "
                         "error: window.AmpAnim && window.AmpAnim.error, hud: document.getElementById('hud') && document.getElementById('hud').textContent})")
        print("state:", state)
        if not ready:
            await capture(out / "_error.png")
            print("ERROR: AmpAnim.ready 在 %.1fs 内未变为 true；已保存 _error.png" % args.ready_timeout)
            print("console errors:", len(errs), errs[:6])
            print("console warnings:", len(warns), warns[:6])
            sys.exit(1)

        # API 契约自检：scrub(0)=1, scrub(1)=96, scrub(0.5) 插值，再回到首帧
        api_check = await ev(
            "(function(){var a=window.AmpAnim; a.scrub(0); var f0=a.frame; a.scrub(1); var f1=a.frame; a.scrub(0.5); var fm=a.frame;"
            "a.setFrame(1); return JSON.stringify({hasMount:typeof a.mount==='function',hasSetFrame:typeof a.setFrame==='function',"
            "hasScrub:typeof a.scrub==='function',scrub0:f0,scrubHalf:fm,scrub1:f1,afterSetFrame:a.frame});})()"
        )
        print("api:", api_check)

        for f in frames:
            t0 = time.monotonic()
            await ev("AmpAnim.setFrame(%d); 1" % f)
            # 两次 rAF 确保浏览器合成器已经取到新帧
            try:
                await ev("new Promise(function(r){requestAnimationFrame(function(){requestAnimationFrame(function(){r(1);});});})", await_promise=True)
            except Exception:
                pass
            await pump(args.settle)
            path = out / ("%s%03d.png" % (args.prefix, f))
            await capture(path)
            hud = await ev("document.getElementById('hud').textContent")
            print("shot %-22s %.2fs  frame=%s  hud=%s" % (path.name, time.monotonic() - t0, await ev("AmpAnim.frame"), hud))

        # 额外校验：透明通道（把临时页面底色换成显眼色，截一张到 _alpha_check.png）
        await ev("document.body.dataset.oldBg = document.body.style.background; "
                 "document.body.style.backgroundImage='none'; document.body.style.background='#c0392b'; "
                 "document.body.classList.add('alpha-check'); 1")
        await ev("AmpAnim.setFrame(1); 1")
        await pump(0.5)
        await capture(out / "_alpha_check.png")
        await ev("document.body.style.backgroundImage=document.body.dataset.oldBg || ''; "
                 "document.body.style.background=''; document.body.classList.remove('alpha-check'); "
                 "AmpAnim.setFrame(1); 1")
        await pump(0.3)

        # 最终再确认一遍状态
        final = await ev("JSON.stringify({ready: AmpAnim.ready, frame: AmpAnim.frame, progress: AmpAnim.progress})")
        print("final:", final)
        print("console errors:", len(errs), errs[:8])
        print("console warnings:", len(warns), warns[:8])
        if net_fails:
            print("network failures:", len(net_fails), net_fails[:8])
        if errs:
            sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
