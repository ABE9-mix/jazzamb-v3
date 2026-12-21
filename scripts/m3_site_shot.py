# -*- coding: utf-8 -*-
"""Material 3 介绍页验收截图 + 运行时探针（CDP，独立端口，不碰 5400/5401）。

用法:
    python scripts/m3_site_shot.py            # 1440x900 + 390x844 全场景
    python scripts/m3_site_shot.py --only desktop
    python scripts/m3_site_shot.py --only mobile
输出:
    data/m3site/<name>.png  + 控制台探针 JSON 摘要（stdout）
"""
import argparse
import asyncio
import base64
import functools
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import websockets

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(r"F:\Audio\jazzamb-v3")
DOCS = ROOT / "docs"
OUT = ROOT / "data" / "m3site"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a, **k):
        pass


class Server:
    def __init__(self, directory, port):
        handler = functools.partial(QuietHandler, directory=str(directory))
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        try:
            self.httpd.shutdown()
        except Exception:
            pass


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="all")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--keep-open", action="store_true")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    web_port = free_port()
    dbg_port = free_port()
    server = Server(DOCS, web_port)
    server.start()

    profile = tempfile.mkdtemp(prefix="juke_m3_")
    cmd = [
        CHROME, "--headless=new", f"--remote-debugging-port={dbg_port}",
        f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
        "--hide-scrollbars", "--mute-audio", "--disable-extensions",
        "--enable-unsafe-swiftshader", "--use-angle=swiftshader",
        "--window-size=1440,900", "about:blank",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    tabs = None
    for _ in range(60):
        try:
            tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{dbg_port}/json", timeout=3).read())
            page = next((t for t in tabs if t.get("type") == "page"), None)
            if page:
                break
        except Exception:
            pass
        await asyncio.sleep(0.3)
    if not page:
        print("ERROR: chrome CDP not reachable")
        return 2

    base = f"http://127.0.0.1:{web_port}/index.html"
    errors, warns, netfails, logs = [], [], [], []

    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        def collect(m):
            method = m.get("method")
            p = m.get("params", {})
            if method == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                ex = (d.get("exception") or {}).get("description") or ""
                errors.append((d.get("text", "") + " " + ex).strip()[:400])
            elif method == "Runtime.consoleAPICalled":
                typ = p.get("type")
                text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:400]
                if typ in ("error", "assert"):
                    errors.append(f"console.{typ}: {text}")
                elif typ == "warning":
                    warns.append(text)
                else:
                    logs.append(text)
            elif method == "Log.entryAdded":
                e = p.get("entry", {})
                if e.get("level") == "error":
                    errors.append(f"[{e.get('source')}] {e.get('text','')[:400]}")
                elif e.get("level") == "warning":
                    warns.append(e.get("text", "")[:300])
            elif method == "Network.loadingFailed":
                if not p.get("canceled"):
                    netfails.append(f"{p.get('errorText')} {p.get('type','')}")

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if "id" in m and m.get("id") == mine:
                    if "error" in m:
                        raise RuntimeError(f"{method}: {m['error']}")
                    return m.get("result", {})
                collect(m)

        async def ev(expr, await_promise=False):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": await_promise})
            res = r.get("result", {})
            if res.get("subtype") == "error":
                raise RuntimeError(res.get("description", "eval error"))
            return res.get("value")

        async def shot(name, full=False):
            params = {"format": "png", "fromSurface": True, "captureBeyondViewport": full}
            r = await send("Page.captureScreenshot", params)
            f = out / name
            f.write_bytes(base64.b64decode(r["data"]))
            return str(f)

        await send("Page.enable")
        await send("Runtime.enable")
        await send("Log.enable")
        await send("Network.enable")

        async def set_view(w, h, mobile=False, dpr=1):
            await send("Emulation.setDeviceMetricsOverride", {
                "width": w, "height": h, "deviceScaleFactor": dpr, "mobile": mobile,
            })
            await send("Emulation.setTouchEmulationEnabled", {"enabled": mobile, "maxTouchPoints": 5 if mobile else 1})

        async def nav(url):
            await send("Page.navigate", {"url": url})
            # wait for load + amp ready
            for _ in range(120):
                await asyncio.sleep(0.25)
                try:
                    st = await ev("(() => { const s = window.__jukeStage; return s ? JSON.stringify({f: s.getFrame(), scene: document.body.dataset.scene, amp: document.getElementById('stage').dataset.amp}) : '' })()")
                    if st:
                        o = json.loads(st)
                        if o["f"].get("ready") or o["f"].get("failed"):
                            return o
                except Exception:
                    pass
            return {"timeout": True}

        async def scroll_to(sel):
            await ev(f"(() => {{ const el = document.querySelector({json.dumps(sel)}); if (el) window.scrollTo(0, Math.round(el.getBoundingClientRect().top + window.pageYOffset)); return !!el; }})()")
            await asyncio.sleep(0.6)

        async def state(extra=""):
            js = r"""(() => {
              const st = window.__jukeStage;
              const vis = [...document.querySelectorAll('.scene')].filter(s => getComputedStyle(s).visibility === 'visible').map(s => s.id);
              return JSON.stringify({
                scene: document.body.dataset.scene, amp: document.getElementById('stage').dataset.amp,
                frame: st ? st.getFrame() : null, p: st ? +st.getProgress().toFixed(3) : null,
                visibleScenes: vis, scrollW: document.documentElement.scrollWidth, innerW: innerWidth,
                scrollH: document.documentElement.scrollHeight,
                card: (() => { const c = document.getElementById('whyCard'); if (!c) return null; const r = c.getBoundingClientRect(); return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)}; })()
              });
            })()"""
            return json.loads(await ev(js))

        report = {}

        # ---------------- desktop ----------------
        if args.only in ("all", "desktop"):
            await set_view(1440, 900)
            for name, p in [("desktop-hero", 0), ("desktop-idea", 0.46), ("desktop-listen", 0.92), ("desktop-mid-idea", 0.20), ("desktop-mid-listen", 0.70)]:
                await nav(f"{base}?p={p}")
                await asyncio.sleep(2.2)
                path = await shot(f"{name}.png")
                st = await state()
                report[name] = st
                print(f"[shot] {path} :: {json.dumps(st, ensure_ascii=False)}")
            # 04+ sections
            await nav(base)
            for sel, name in [("#mechanism", "desktop-04-mechanism"), ("#scenes", "desktop-05-scenes"), ("#hardware", "desktop-06-hardware"), ("#download", "desktop-07-download")]:
                await scroll_to(sel)
                await asyncio.sleep(0.4)
                path = await shot(f"{name}.png")
                report[name] = await state()
                print(f"[shot] {path}")
            await ev("window.scrollTo(0, document.documentElement.scrollHeight)")
            await asyncio.sleep(0.5)
            path = await shot("desktop-08-footer.png")
            print(f"[shot] {path}")

        # ---------------- mobile ----------------
        if args.only in ("all", "mobile"):
            await set_view(390, 844, mobile=True, dpr=2)
            for name, p in [("mobile-hero", 0), ("mobile-idea", 0.46), ("mobile-listen", 0.92)]:
                await nav(f"{base}?p={p}")
                await asyncio.sleep(2.2)
                path = await shot(f"{name}.png")
                st = await state()
                report[name] = st
                print(f"[shot] {path} :: {json.dumps(st, ensure_ascii=False)}")
            await nav(base)
            for sel, name in [("#mechanism", "mobile-04-mechanism"), ("#scenes", "mobile-05-scenes"), ("#hardware", "mobile-06-hardware"), ("#download", "mobile-07-download")]:
                await scroll_to(sel)
                await asyncio.sleep(0.4)
                path = await shot(f"{name}.png")
                print(f"[shot] {path}")
            await ev("window.scrollTo(0, document.documentElement.scrollHeight)")
            await asyncio.sleep(0.5)
            path = await shot("mobile-08-footer.png")
            print(f"[shot] {path}")

        # ---------------- runtime error summary ----------------
        print("\n=== errors ===")
        for e in errors[:30]:
            print("ERR:", e)
        print("errors:", len(errors), "warns:", len(warns), "netfails:", len(netfails))
        for w in warns[:10]:
            print("WARN:", w)
        for n in netfails[:10]:
            print("NETFAIL:", n)
        (out / "report.json").write_text(json.dumps({"report": report, "errors": errors, "warns": warns, "netfails": netfails}, ensure_ascii=False, indent=1), encoding="utf-8")

    if not args.keep_open:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        server.stop()
        shutil.rmtree(profile, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
