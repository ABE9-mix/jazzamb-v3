# -*- coding: utf-8 -*-
"""Material 3 介绍页深度验收：逐场景可访问性/布局探针、时间轴、导航、降级。
用法: python scripts/m3_site_audit.py
"""
import argparse
import asyncio
import functools
import http.server
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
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


AUDIT_JS = r"""(() => {
  const out = {fontSizes:{}, contrast:[], overflowX:[], textOverflow:[], tap:[]};
  const parse = (c) => { if(!c) return null; const m = c.match(/rgba?\(([^)]+)\)/); if(!m) return null; const p = m[1].split(/[,\s\/]+/).filter(Boolean).map(Number); return [p[0],p[1],p[2], p.length>3?p[3]:1]; };
  const lum = ([r,g,b]) => { const f = v => { v/=255; return v<=0.03928? v/12.92 : Math.pow((v+0.055)/1.055,2.4); }; return 0.2126*f(r)+0.7152*f(g)+0.0722*f(b); };
  const ratio = (a,b) => { const l1=lum(a), l2=lum(b); return (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05); };
  const blend = (fg,bg) => { const a=fg[3]; return [fg[0]*a+bg[0]*(1-a), fg[1]*a+bg[1]*(1-a), fg[2]*a+bg[2]*(1-a), 1]; };
  const bgOf = (el) => {
    const chain=[]; let n=el;
    while(n && n.nodeType===1){ chain.push(n); n=n.parentElement; }
    let bg=[11,14,18,1];
    for(let i=chain.length-1;i>=0;i--){ const c=getComputedStyle(chain[i]).backgroundColor; const p=parse(c); if(p && p[3]>0) bg=blend(p,bg); }
    return bg;
  };
  const isVisible = (el) => {
    if(!el.getClientRects().length) return false;
    let n=el; while(n && n.nodeType===1){ const cs=getComputedStyle(n); if(cs.visibility==='hidden'||cs.display==='none'||parseFloat(cs.opacity)===0) return false; n=n.parentElement; }
    return true;
  };
  const clipped = (el) => {
    let n=el.parentElement; while(n && n!==document.body){ const cs=getComputedStyle(n); if(cs.overflowX!=='visible') return true; n=n.parentElement; } return false;
  };
  const hasOwnText = (el) => [...el.childNodes].some(n=>n.nodeType===3 && n.textContent.trim().length);
  const all=[...document.querySelectorAll('body *')].filter(el => !['SCRIPT','STYLE','NOSCRIPT'].includes(el.tagName) && isVisible(el));
  const seen={};
  for(const el of all){
    const cs=getComputedStyle(el);
    if(hasOwnText(el)){
      seen[cs.fontSize]=(seen[cs.fontSize]||0)+1;
      const fg=parse(cs.color); const bg=bgOf(el);
      if(fg){ const r=ratio(fg[3]<1?blend(fg,bg):fg, bg); if(r<4.5) out.contrast.push({tag:el.tagName, cls:(''+el.className).slice(0,40), text:el.textContent.trim().slice(0,26), color:cs.color, bg:bg.map(v=>Math.round(v)), ratio:+r.toFixed(2)}); }
    }
    const r=el.getBoundingClientRect();
    if(r.width>0 && (r.right>innerWidth+1.5 || r.left<-1.5) && !clipped(el)) out.overflowX.push({tag:el.tagName, cls:(''+el.className).slice(0,40), left:Math.round(r.left), right:Math.round(r.right)});
    if(el.matches('a,button,[role=button],summary') && (r.height<24 || r.width<24)) out.tap.push({tag:el.tagName, cls:(''+el.className).slice(0,40), w:Math.round(r.width), h:Math.round(r.height), text:el.textContent.trim().slice(0,20)});
    if(hasOwnText(el) && el.scrollWidth>el.clientWidth+1 && cs.overflowX!=='visible') out.textOverflow.push({tag:el.tagName, cls:(''+el.className).slice(0,40), sw:el.scrollWidth, cw:el.clientWidth});
  }
  out.fontSizes=seen;
  out.scrollW=document.documentElement.scrollWidth; out.innerW=innerWidth;
  return JSON.stringify(out);
})()"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime-only", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    web_port = free_port()
    dbg_port = free_port()
    server = Server(DOCS, web_port)
    server.start()
    profile = tempfile.mkdtemp(prefix="juke_m3a_")
    cmd = [CHROME, "--headless=new", f"--remote-debugging-port={dbg_port}", f"--user-data-dir={profile}",
           "--no-first-run", "--no-default-browser-check", "--hide-scrollbars", "--mute-audio", "--disable-extensions",
           "--enable-unsafe-swiftshader", "--use-angle=swiftshader", "--window-size=1440,900", "about:blank"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    page = None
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
    errors, http_errors, netfails, warns = [], [], [], []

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
                text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300]
                if typ in ("error", "assert"):
                    errors.append(f"console.{typ}: {text}")
                elif typ == "warning":
                    warns.append(text)
            elif method == "Log.entryAdded":
                e = p.get("entry", {})
                if e.get("level") == "error":
                    errors.append(f"[{e.get('source')}] {e.get('text','')[:300]}")
            elif method == "Network.responseReceived":
                r = p.get("response", {})
                if r.get("status", 0) >= 400:
                    http_errors.append(f"{r.get('status')} {r.get('url')}")
            elif method == "Network.loadingFailed":
                if not p.get("canceled"):
                    netfails.append(f"{p.get('errorText')} {p.get('type','')} {p.get('blockedReason','')}")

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

        await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable"); await send("Network.enable")

        async def set_view(w, h, mobile=False, dpr=1):
            await send("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": dpr, "mobile": mobile})
            await send("Emulation.setTouchEmulationEnabled", {"enabled": mobile, "maxTouchPoints": 5 if mobile else 1})

        async def nav(url, wait_ready=True):
            await send("Page.navigate", {"url": url})
            for _ in range(160):
                await asyncio.sleep(0.25)
                try:
                    st = await ev("(() => { const s = window.__jukeStage; return s ? JSON.stringify({f: s.getFrame(), scene: document.body.dataset.scene, amp: document.getElementById('stage').dataset.amp}) : '' })()")
                    if st:
                        o = json.loads(st)
                        if not wait_ready or o["f"].get("ready") or o["f"].get("failed"):
                            return o
                except Exception:
                    pass
            return {"timeout": True}

        async def audit(tag):
            raw = await ev(AUDIT_JS)
            o = json.loads(raw)
            print(f"\n--- AUDIT {tag} :: fonts={sorted(o['fontSizes'].keys(), key=lambda x: float(x[:-2]))} (n={len(o['fontSizes'])}) scrollW={o['scrollW']} innerW={o['innerW']}")
            for k in ("contrast", "overflowX", "textOverflow", "tap"):
                if o[k]:
                    print(f"  {k} ({len(o[k])}):")
                    for it in o[k][:12]:
                        print("   ", json.dumps(it, ensure_ascii=False))
                else:
                    print(f"  {k}: 0")
            return o

        summary = {}

        # ===== 1) per-state audit =====
        for mode, w, h, mobile, dpr in ([] if args.runtime_only else [("desktop", 1440, 900, False, 1), ("mobile", 390, 844, True, 2)]):
            await set_view(w, h, mobile=mobile, dpr=dpr)
            for name, p in [("hero", 0), ("idea", 0.46), ("listen", 0.92)]:
                await nav(f"{base}?p={p}")
                await asyncio.sleep(2.0)
                summary[f"{mode}-{name}"] = await audit(f"{mode}-{name} p={p}")
            await nav(base)
            for sel in ["#mechanism", "#scenes", "#hardware", "#download"]:
                await ev(f"(() => {{ const el=document.querySelector({json.dumps(sel)}); window.scrollTo(0, Math.round(el.getBoundingClientRect().top + scrollY)); }})()")
                await asyncio.sleep(0.6)
                summary[f"{mode}-{sel}"] = await audit(f"{mode}-{sel}")
            await ev("window.scrollTo(0, document.documentElement.scrollHeight)")
            await asyncio.sleep(0.5)
            summary[f"{mode}-footer"] = await audit(f"{mode}-footer")

        # ===== 2) timeline probe (desktop) =====
        await set_view(1440, 900)
        await nav(base + "?p=0")
        await asyncio.sleep(0.8)
        timeline = []
        for i in range(0, 51):
            p = round(i * 0.02, 2)
            await ev(f"window.__jukeStage.setProgress({p}, true)")
            await asyncio.sleep(0.09)
            st = json.loads(await ev("JSON.stringify({p: window.__jukeStage.getProgress(), f: window.__jukeStage.getFrame(), scene: document.body.dataset.scene, rail: (document.querySelector('.rail-labels .is-on')||{}).textContent || '', nav: (document.querySelector('.nav-links .is-active')||{}).textContent || ''})"))
            timeline.append(st)
        print("\n--- TIMELINE (p, frame target, scene, rail, nav)")
        for st in timeline:
            print(f"  p={st['p']:.2f} f={st['f']['target']:6.1f} scene={st['scene']:<6} rail={st['rail']} nav={st['nav']}")

        # ===== 3) nav / cue clicks =====
        async def click_and_read(sel):
            before = json.loads(await ev("JSON.stringify({y: window.scrollY, scene: document.body.dataset.scene, p: window.__jukeStage.getProgress()})"))
            await ev(f"document.querySelector({json.dumps(sel)}).click()")
            await asyncio.sleep(1.6)
            after = json.loads(await ev("JSON.stringify({y: window.scrollY, scene: document.body.dataset.scene, p: window.__jukeStage.getProgress(), f: window.__jukeStage.getFrame().target})"))
            return {"sel": sel, "before": before, "after": after}
        await ev("window.scrollTo(0,0)")
        await asyncio.sleep(0.6)
        clicks = []
        clicks.append(await click_and_read(".scroll-cue"))
        clicks.append(await click_and_read('.nav-links a[data-goto="listen"]'))
        await asyncio.sleep(3.0)
        clicks.append({"note": "settle listen", **json.loads(await ev("JSON.stringify({scene: document.body.dataset.scene, p: window.__jukeStage.getProgress(), f: window.__jukeStage.getFrame().target, y: window.scrollY})"))})
        clicks.append(await click_and_read('.nav-links a[data-goto="idea"]'))
        await asyncio.sleep(3.0)
        clicks.append(await click_and_read('.nav-links a[data-goto="download"]'))
        await asyncio.sleep(2.0)
        clicks.append({"note": "download target", **json.loads(await ev("JSON.stringify({y: window.scrollY, target: Math.round(document.getElementById('download').getBoundingClientRect().top + window.scrollY), scene: document.body.dataset.scene, stageH: document.getElementById('stage').offsetHeight, range: window.__jukeStage ? document.getElementById('stage').offsetHeight - innerHeight : 0})"))})
        await ev("window.scrollTo(0,0)")
        await asyncio.sleep(0.5)
        clicks.append(await click_and_read(".next-cue"))
        print("\n--- CLICKS")
        for c in clicks:
            print("  ", json.dumps(c, ensure_ascii=False))

        # ===== 4) fallback (block amp-anim.js) =====
        await set_view(1440, 900)
        await send("Network.setBlockedURLs", {"urls": ["*amp-anim.js*"]})
        await nav(base)
        await asyncio.sleep(1.5)
        fb = json.loads(await ev("""(() => {
          const st = document.getElementById('stage'); const f = document.querySelector('.stage-fallback');
          const cs = getComputedStyle(f); const status = document.getElementById('stageStatus');
          return JSON.stringify({amp: st.dataset.amp, scene: st.dataset.scene, fallbackOpacity: cs.opacity, fallbackVisibility: cs.visibility, statusText: status.textContent.trim(), statusOpacity: getComputedStyle(status).opacity, frame: window.__jukeStage.getFrame()});
        })()"""))
        print("\n--- FALLBACK (blocked amp-anim.js):", json.dumps(fb, ensure_ascii=False))
        r = await send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
        (OUT / "desktop-fallback.png").write_bytes(__import__("base64").b64decode(r["data"]))
        await send("Network.setBlockedURLs", {"urls": []})

        print("\n=== console/errors ===")
        print("errors:", len(errors), "http>=400:", len(http_errors), "netfails:", len(netfails), "warns:", len(warns))
        for e in errors[:20]:
            print("ERR:", e)
        for h in http_errors[:20]:
            print("HTTP:", h)
        for n in netfails[:20]:
            print("NETFAIL:", n)
        (OUT / "audit.json").write_text(json.dumps({"summary": summary, "timeline": timeline, "clicks": clicks, "fallback": fb, "errors": errors, "http_errors": http_errors, "netfails": netfails}, ensure_ascii=False, indent=1), encoding="utf-8")

    try:
        proc.terminate(); proc.wait(timeout=5)
    except Exception:
        proc.kill()
    server.stop()
    shutil.rmtree(profile, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
