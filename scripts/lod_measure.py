# -*- coding: utf-8 -*-
"""LOD 运行时测量（CDP，独立 Edge 9631 + 本地 5527 测试页 / 5526 docs）。

用法:
  python scripts/lod_measure.py --label before-1200 --kbps 1200 --latency-ms 200
  python scripts/lod_measure.py --label after-1200 --kbps 1200 --latency-ms 200
  python scripts/lod_measure.py --label before-fast --kbps 0

输出 data/m3site/lod-<label>.json + lod-<label>-ready.png / -hd.png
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

OUT = Path(r"F:\Audio\jazzamb-v3\data\m3site")
DEFAULT_URL = "http://127.0.0.1:5527/data/lod_test.html"

SNAP = r"""
JSON.stringify((function(){
  var a = window.AmpAnim;
  var d = a && a._debug;
  var st = null;
  try { if (d && typeof d.bakeStats === 'function') st = d.bakeStats(); } catch (e) {}
  var sets = null;
  if (st && st.sets) sets = st.sets.map(function(s){ return {name: s.name, status: s.status, textures: s.textures, floor: s.floor, failed: s.failed, level: s.level}; });
  return {
    t: Math.round(performance.now()),
    ready: !!(a && a.ready), err: (a && a.error) || (window.__lod && window.__lod.err) || null,
    readyAt: window.__lod && window.__lod.readyAt || null,
    sets: sets,
    bg: st ? st.bg : null,
    lod: st ? st.lod : null,
    perf: st ? st.perf : null,
    dpr: st ? st.dpr : null,
    bootLocked: (window.__bootHero && window.__bootHero.getState) ? window.__bootHero.getState().locked : null,
    mem: st && st.sets ? st.sets.reduce(function(n,s){ return n + (s.textures||0); }, 0) : 0
  };
})())
"""

RES = r"""
JSON.stringify((function(){
  var out = [];
  var es = performance.getEntriesByType('resource');
  for (var i = 0; i < es.length; i++) {
    var e = es[i];
    out.push({ n: e.name.replace(/^.*\//, ''), u: e.name, s: Math.round(e.startTime), d: Math.round(e.duration), ts: e.transferSize || 0, db: e.decodedBodySize || 0 });
  }
  return { n: es.length, ts: es.reduce(function(a,e){return a + (e.transferSize||0);},0), db: es.reduce(function(a,e){return a + (e.decodedBodySize||0);},0), items: out };
})())
"""


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.i = 0
        self.pending = {}
        self.events = []
        self.reader_task = None

    async def reader(self):
        try:
            async for raw in self.ws:
                m = json.loads(raw)
                if "id" in m:
                    fut = self.pending.pop(m["id"], None)
                    if fut is not None and not fut.done():
                        fut.set_result(m)
                else:
                    self.events.append(m)
        except Exception:
            pass

    async def cmd(self, method, params=None, timeout=60):
        self.i += 1
        i = self.i
        fut = asyncio.get_running_loop().create_future()
        self.pending[i] = fut
        await self.ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
        r = await asyncio.wait_for(fut, timeout=timeout)
        if "error" in r:
            raise RuntimeError(method + ": " + json.dumps(r["error"]))
        return r.get("result", {}) or {}

    async def ev(self, expression, timeout=30):
        r = await self.cmd("Runtime.evaluate", {"expression": expression, "returnByValue": True}, timeout=timeout)
        if "exceptionDetails" in r:
            raise RuntimeError("eval exception: " + json.dumps(r["exceptionDetails"])[:300])
        return r.get("result", {}).get("value")


def find_tab(port):
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5).read())
    cand = [t for t in tabs if t.get("type") == "page" and not str(t.get("url", "")).startswith("edge://")]
    if not cand:
        cand = [t for t in tabs if t.get("type") == "page"]
    return cand[0]


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--kbps", type=float, default=0, help="下行 kbps；0 = 不限速")
    ap.add_argument("--latency-ms", type=float, default=0)
    ap.add_argument("--port", type=int, default=9631)
    ap.add_argument("--timeout-s", type=float, default=180)
    ap.add_argument("--no-shot", action="store_true")
    ap.add_argument("--shot-frames", default="", help="loop 结束后额外截帧，如 1,72")
    ap.add_argument("--shot-lod", action="store_true", help="在『全部套件 LOD、尚无 HD』时刻截 LOD 画面 f1/f72")
    ap.add_argument("--legacy-done", action="store_true", help="旧版 bundle（bakeStats.sets 无 level）：全 status=ready 即停")
    ap.add_argument("--stop-after-de", action="store_true", help="deReady 记录后即停（400kbps 长跑用）")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tab = find_tab(args.port)
    ws_url = tab["webSocketDebuggerUrl"]
    print("[lod_measure]", args.label, "->", ws_url[:110])

    async with websockets.connect(ws_url, max_size=None, ping_interval=None) as ws:
        cdp = CDP(ws)
        cdp.reader_task = asyncio.create_task(cdp.reader())
        await cdp.cmd("Page.enable")
        await cdp.cmd("Runtime.enable")
        await cdp.cmd("Log.enable")
        await cdp.cmd("Network.enable", {"maxTotalBufferSize": 64000000, "maxResourceBufferSize": 16000000})
        await cdp.cmd("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        await cdp.cmd("Network.setCacheDisabled", {"cacheDisabled": True})
        await cdp.cmd("Network.clearBrowserCache")
        if args.kbps > 0:
            await cdp.cmd("Network.emulateNetworkConditions", {
                "offline": False, "latency": args.latency_ms,
                "downloadThroughput": args.kbps * 1000 / 8,
                "uploadThroughput": 600000,
                "connectionType": "cellular3g",
            })
        else:
            await cdp.cmd("Network.emulateNetworkConditions", {
                "offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1,
            })

        t_start = time.time()
        await cdp.cmd("Page.navigate", {"url": args.url})

        samples = []
        marks = {}
        last_sig = None
        shot_ready = False
        shot_hd = False
        shot_lod = False

        async def snap():
            v = await cdp.ev(SNAP)
            return json.loads(v)

        deadline = time.time() + args.timeout_s
        last_seen = None
        while time.time() < deadline:
            try:
                s = await snap()
            except Exception as e:
                await asyncio.sleep(0.05)
                continue
            last_seen = s
            sig = (s.get("ready"), tuple([(x["name"], x["status"], x.get("level")) for x in (s.get("sets") or [])]),
                   (s.get("lod") or {}).get("level"), (s.get("lod") or {}).get("active"), (s.get("bg") or {}).get("allLoaded"))
            if sig != last_sig:
                samples.append(s)
                last_sig = sig
            if s.get("bootLocked") is False and "gateUnlock" not in marks:
                marks["gateUnlock"] = s["t"]
            if s.get("ready") and "ready" not in marks:
                marks["ready"] = s["t"]
                if not args.no_shot and not shot_ready:
                    shot_ready = True
                    shot = await cdp.cmd("Page.captureScreenshot", {"format": "png"})
                    (out / f"lod-{args.label}-ready.png").write_bytes(base64.b64decode(shot["data"]))
            if s.get("sets"):
                d = next((x for x in s["sets"] if x["name"] == "d"), None)
                e = next((x for x in s["sets"] if x["name"] == "e"), None)
                if d and e and d["status"] != "pending" and e["status"] != "pending" and "deReady" not in marks:
                    marks["deReady"] = s["t"]
                    if args.stop_after_de:
                        break
            lv = (s.get("lod") or {}).get("level")
            sets = s.get("sets") or []
            allhd = len(sets) == 6 and all(x.get("level") == 2 for x in sets)
            if allhd and "allHd" not in marks:
                marks["allHd"] = s["t"]
            lod_all = (len(sets) == 6 and all(x.get("level") == 1 for x in sets)
                       and (s.get("lod") or {}).get("allLoaded"))
            if args.shot_lod and lod_all and not shot_lod:
                shot_lod = True
                marks["lodAllAt"] = s["t"]
                shot = await cdp.cmd("Page.captureScreenshot", {"format": "png"})
                (out / f"lod-{args.label}-lod-f1.png").write_bytes(base64.b64decode(shot["data"]))
                await cdp.ev("window.AmpAnim.setFrame(72); 1")
                await asyncio.sleep(0.25)
                shot = await cdp.cmd("Page.captureScreenshot", {"format": "png"})
                (out / f"lod-{args.label}-lod-f72.png").write_bytes(base64.b64decode(shot["data"]))
                await cdp.ev("window.AmpAnim.setFrame(1); 1")
                await asyncio.sleep(0.05)
                print("shot lod", s["t"])
            if allhd and (s.get("bg") or {}).get("allLoaded"):
                marks["allHdAllLoaded"] = s["t"]
                if not args.no_shot and not shot_hd:
                    shot_hd = True
                    shot = await cdp.cmd("Page.captureScreenshot", {"format": "png"})
                    (out / f"lod-{args.label}-hd.png").write_bytes(base64.b64decode(shot["data"]))
                break
            legacy_done = (len(sets) == 6 and all(x.get("status") == "ready" for x in sets)
                           and (s.get("bg") or {}).get("allLoaded"))
            if args.legacy_done and legacy_done and "legacyDone" not in marks:
                marks["legacyDone"] = s["t"]
                break
            await asyncio.sleep(0.08)

        if args.shot_frames:
            for fs in args.shot_frames.split(","):
                f = int(fs)
                await cdp.ev(f"window.AmpAnim.setFrame({f}); 1")
                await asyncio.sleep(0.25)
                shot = await cdp.cmd("Page.captureScreenshot", {"format": "png"})
                (out / f"lod-{args.label}-f{f}.png").write_bytes(base64.b64decode(shot["data"]))
                print("shot", f)

        try:
            r = json.loads(await cdp.ev(RES))
        except Exception:
            r = None

        # error collection
        net_fin = [e for e in cdp.events if e.get("method") == "Network.loadingFinished"]
        net_bytes = sum(e.get("params", {}).get("encodedDataLength", 0) for e in net_fin)
        net_req = sum(1 for e in cdp.events if e.get("method") == "Network.requestWillBeSent")
        errs = []
        for ev in cdp.events:
            m = ev.get("method")
            p = ev.get("params", {})
            if m == "Runtime.exceptionThrown":
                errs.append("exception: " + json.dumps(p.get("exceptionDetails", {}).get("text", ""))[:200])
            elif m == "Log.entryAdded":
                ent = p.get("entry", {})
                if ent.get("level") == "error":
                    errs.append("log: " + str(ent.get("text", ""))[:200] + " @ " + str(ent.get("url", ""))[:200])
            elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
                errs.append("console.error: " + json.dumps(p.get("args", []))[:200])

        result = {
            "label": args.label, "url": args.url, "kbps": args.kbps, "latencyMs": args.latency_ms,
            "wallSeconds": round(time.time() - t_start, 1),
            "marks": marks,
            "final": last_seen if last_seen is not None else (samples[-1] if samples else None),
            "transitions": [
                {"t": s.get("t"), "ready": s.get("ready"), "lodLevel": (s.get("lod") or {}).get("level"),
                 "lodActive": (s.get("lod") or {}).get("active"),
                 "sets": [(x["name"], x["status"], x.get("level")) for x in (s.get("sets") or [])],
                 "bgAll": (s.get("bg") or {}).get("allLoaded")}
                for s in samples
            ],
            "resource": r,
            "net": {"requests": net_req, "loadingFinished": len(net_fin), "bytes": net_bytes},
            "errors": errs[:20],
            "consoleEventCount": len(cdp.events),
        }
        p = out / f"lod-{args.label}.json"
        p.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({"label": args.label, "marks": marks,
                          "resource": {"n": r["n"], "ts": r["ts"], "db": r["db"]} if r else None,
                          "errors": errs[:5], "finalLod": result["final"].get("lod") if result["final"] else None},
                         ensure_ascii=False))
        cdp.reader_task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
