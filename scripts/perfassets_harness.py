# -*- coding: utf-8 -*-
"""perfassets 验证用 CDP 工具：本地 5522 服务 + Edge 9623 独立 profile。
用途：强网/弱网/重试/降级 加载指标 + 帧截图（隔离 canvas 页 或 docs/index.html）。
只管理自己的 5522 / 9623 端口与 %TEMP%\\edge-perfassets profile。

示例：
  python scripts/perfassets_harness.py --label base --shots 1,45,72,96 --wait-bg 25
  python scripts/perfassets_harness.py --label weak --weak --wait-bg 12
  python scripts/perfassets_harness.py --label retry-manifest --fail-once bake_index.json --wait-bg 20
"""
import argparse
import asyncio
import base64
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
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
OUT = ROOT / "data" / "animtest"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
WEB_PORT = 5522
DBG_PORT = 9623
PROFILE = Path(os.environ.get("TEMP", r"C:\Temp")) / "edge-perfassets"

ISO_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AmpAnim perfassets isolated</title>
<style>
 html,body{margin:0;height:100%;overflow:hidden;background:#0b0b0c}
 body{background-image:radial-gradient(125% 95% at 50% 34%,#1c1916 0%,#11100e 46%,#0b0b0c 100%)}
 #stage{position:fixed;inset:0;width:100%;height:100%;display:block}
</style></head><body>
<canvas id="stage"></canvas>
<script src="assets/js/amp-anim.js"></script>
<script>
window.__iso = { readyAt: null, error: null };
window.AmpAnim.mount(document.getElementById('stage'), {
  url: 'assets/models/amp_anim.glb',
  env: 'assets/env/studio_small_08_1k.hdr',
  bake: new URLSearchParams(location.search).get('bake') === '0' ? false : undefined,
  onReady: function () { window.__iso.readyAt = performance.now(); },
  onError: function (e) { window.__iso.error = String(e && e.message || e); }
});
</script></body></html>"""

WEAK_INIT_JS = r"""
(function(){
  try {
    var conn = { saveData: false, effectiveType: '2g', downlink: 0.25, rtt: 1400,
      addEventListener: function(){}, removeEventListener: function(){} };
    Object.defineProperty(navigator, 'connection', { configurable: true, get: function(){ return conn; } });
  } catch (e) {}
})();
"""

SAVE_DATA_INIT_JS = r"""
(function(){
  try {
    var conn = { saveData: true, effectiveType: '4g', downlink: 10, rtt: 50,
      addEventListener: function(){}, removeEventListener: function(){} };
    Object.defineProperty(navigator, 'connection', { configurable: true, get: function(){ return conn; } });
  } catch (e) {}
})();
"""

MEDIUM_INIT_JS = r"""
(function(){
  try {
    var conn = { saveData: false, effectiveType: '3g', downlink: 1.2, rtt: 350,
      addEventListener: function(){}, removeEventListener: function(){} };
    Object.defineProperty(navigator, 'connection', { configurable: true, get: function(){ return conn; } });
  } catch (e) {}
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
    if '/bake/' in url and (url.endswith('.jpg') or url.endswith('.webp')):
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


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.split('?')[0] == '/__perfassets_amp.html':
            body = ISO_HTML.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()


def start_server():
    h = functools.partial(Handler, directory=str(DOCS))
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', WEB_PORT), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--label', default='run')
    ap.add_argument('--path', default='/__perfassets_amp.html',
                    help='页面路径，如 /index.html?force3d=1')
    ap.add_argument('--shots', default='', help='逗号分隔帧号，如 1,45,72,96')
    ap.add_argument('--shot-mode', default='after-bg', choices=['ready', 'after-bg'],
                    help='ready 立刻截图 或 等后台加载完再截')
    ap.add_argument('--wait-bg', type=float, default=8.0)
    ap.add_argument('--weak', action='store_true', help='模拟 2g（effectiveType=2g, downlink=0.25）')
    ap.add_argument('--save-data', action='store_true', help='模拟 saveData=true')
    ap.add_argument('--medium', action='store_true', help='模拟 3g')
    ap.add_argument('--wait-all', action='store_true', help='等 bakeStats().bg.allLoaded 再截图')
    ap.add_argument('--wait-all-timeout', type=float, default=120.0)
    ap.add_argument('--jump-frame', type=int, default=0, help='ready 观察 wait-bg 后跳到该帧，再观察 jump-wait 秒（测弱网按需预取）')
    ap.add_argument('--jump-wait', type=float, default=6.0)
    ap.add_argument('--jump2-frame', type=int, default=0, help='第二次跳帧（可选）')
    ap.add_argument('--jump2-wait', type=float, default=6.0)
    ap.add_argument('--stage-shots', default='', help='index.html 上用 __jukeStage.setProgress(p,true) 截图，逗号分隔 p，如 0,0.46,0.88')
    ap.add_argument('--throttle-kbps', type=float, default=0)
    ap.add_argument('--latency-ms', type=float, default=0)
    ap.add_argument('--fail-once', default='', help='首次匹配该子串的请求返回 503，其余放行')
    ap.add_argument('--fail-status', type=int, default=503)
    ap.add_argument('--fail-times', type=int, default=1)
    ap.add_argument('--no-bake', action='store_true', help='隔离页 mount 时 bake=false（PBR 降级路径）')
    ap.add_argument('--ready-timeout', type=float, default=90.0)
    ap.add_argument('--width', type=int, default=1440)
    ap.add_argument('--height', type=int, default=900)
    ap.add_argument('--fresh', action='store_true', help='重启 Edge（清空 profile）')
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    srv = start_server()

    # 启动 Edge 9623（--fresh 时先优雅关闭旧实例并清空 profile；仅操作本脚本的 9623 / edge-perfassets）
    def dbg_ok():
        try:
            tabs = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{DBG_PORT}/json', timeout=2).read())
            return any(t.get('type') == 'page' for t in tabs)
        except Exception:
            return False

    async def launch_edge():
        if dbg_ok() and args.fresh:
            try:
                ver = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{DBG_PORT}/json/version', timeout=2).read())
                async with websockets.connect(ver['webSocketDebuggerUrl'], max_size=None) as bws:
                    await bws.send(json.dumps({'id': 1, 'method': 'Browser.close'}))
                    await asyncio.sleep(0.8)
            except Exception:
                pass
            if dbg_ok():
                subprocess.run(['powershell', '-NoProfile', '-Command',
                                "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -match 'edge-perfassets' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                await asyncio.sleep(1.0)
        if args.fresh and PROFILE.exists():
            shutil.rmtree(PROFILE, ignore_errors=True)
        PROFILE.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([
            EDGE, '--headless=new', f'--remote-debugging-port={DBG_PORT}',
            f'--user-data-dir={PROFILE}', '--no-first-run', '--no-default-browser-check',
            '--hide-scrollbars', '--mute-audio', '--disable-extensions',
            '--enable-unsafe-swiftshader', '--use-angle=swiftshader',
            f'--window-size={args.width},{args.height}', 'about:blank',
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    if args.fresh or not dbg_ok():
        await launch_edge()

    tab = None
    for _ in range(80):
        try:
            tabs = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{DBG_PORT}/json', timeout=2).read())
            tab = next((t for t in tabs if t.get('type') == 'page'), None)
            if tab:
                break
        except Exception:
            pass
        await asyncio.sleep(0.25)
    if not tab:
        print('ERROR: Edge CDP 9623 not reachable')
        return 2

    errs, warns, infos = [], [], []
    reqs, finished, failures = {}, {}, []
    T0 = [time.monotonic()]
    fail_left = [args.fail_times]
    fail_hits = []
    fetchq = []

    async with websockets.connect(tab['webSocketDebuggerUrl'], max_size=None) as ws:
        cid = 0
        pending = {}
        evq = asyncio.Queue()

        async def reader():
            try:
                async for raw in ws:
                    m = json.loads(raw)
                    if 'id' in m:
                        f = pending.pop(m['id'], None)
                        if f is not None and not f.done():
                            f.set_result(m)
                    else:
                        await evq.put(m)
            except Exception:
                pass

        rtask = asyncio.create_task(reader())

        def collect(m):
            method = m.get('method')
            p = m.get('params', {})
            if method == 'Runtime.exceptionThrown':
                d = p.get('exceptionDetails', {})
                errs.append((d.get('text', '') + ' ' + ((d.get('exception') or {}).get('description') or '')).strip()[:400])
            elif method == 'Runtime.consoleAPICalled':
                typ = p.get('type')
                text = ' '.join(str(a.get('value', a.get('description', ''))) for a in p.get('args', []))[:400]
                if typ in ('error', 'assert'):
                    errs.append('console.%s: %s' % (typ, text))
                elif typ == 'warning':
                    warns.append(text)
                else:
                    infos.append(text)
            elif method == 'Log.entryAdded':
                e = p.get('entry', {})
                if e.get('level') == 'error':
                    errs.append(('[%s] ' % e.get('source')) + e.get('text', '')[:400])
                elif e.get('level') == 'warning':
                    warns.append(e.get('text', '')[:400])
            elif method == 'Network.requestWillBeSent':
                rid = p.get('requestId')
                url = p.get('request', {}).get('url', '')
                reqs[rid] = {'url': url, 'kind': classify(url), 't': time.monotonic() - T0[0]}
            elif method == 'Network.loadingFinished':
                rid = p.get('requestId')
                info = reqs.get(rid)
                if info:
                    info['bytes'] = p.get('encodedDataLength', 0)
                    info['tDone'] = time.monotonic() - T0[0]
                    finished[rid] = info
            elif method == 'Network.loadingFailed':
                rid = p.get('requestId')
                info = reqs.get(rid, {})
                failures.append({'url': info.get('url'), 'err': p.get('errorText'), 'canceled': bool(p.get('canceled'))})
            elif method == 'Fetch.requestPaused':
                fetchq.append(p)

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            fut = asyncio.get_event_loop().create_future()
            pending[mine] = fut
            await ws.send(json.dumps({'id': mine, 'method': method, 'params': params or {}}))
            r = await fut
            if 'error' in r:
                raise RuntimeError('%s: %s' % (method, r['error']))
            return r.get('result', {})

        async def handle_fetch():
            while fetchq:
                p = fetchq.pop(0)
                rid = p.get('requestId')
                url = p.get('request', {}).get('url', '')
                pat = args.fail_once
                if pat and pat in url and fail_left[0] > 0:
                    fail_left[0] -= 1
                    fail_hits.append((url, args.fail_status, round(time.monotonic() - T0[0], 2)))
                    await send('Fetch.fulfillRequest', {
                        'requestId': rid, 'responseCode': args.fail_status,
                        'responseHeaders': [{'name': 'Content-Type', 'value': 'text/plain'}],
                        'body': base64.b64encode(b'temporary failure').decode(),
                    })
                else:
                    await send('Fetch.continueRequest', {'requestId': rid})

        async def pump(sec):
            end = time.monotonic() + sec
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    break
                try:
                    m = await asyncio.wait_for(evq.get(), timeout=min(0.05, left))
                    collect(m)
                    await handle_fetch()
                except asyncio.TimeoutError:
                    pass
            await handle_fetch()

        async def ev(expr):
            r = await send('Runtime.evaluate', {'expression': expr, 'returnByValue': True, 'awaitPromise': True})
            res = r.get('result', {})
            if res.get('subtype') == 'error':
                errs.append('eval: ' + str(res.get('description', ''))[:300])
            return res.get('value')

        await send('Runtime.enable')
        await send('Log.enable')
        await send('Network.enable')
        await send('Page.enable')
        await send('Network.setCacheDisabled', {'cacheDisabled': True})
        await send('Emulation.setDeviceMetricsOverride', {
            'width': args.width, 'height': args.height, 'deviceScaleFactor': 1, 'mobile': False})
        if args.weak:
            await send('Page.addScriptToEvaluateOnNewDocument', {'source': WEAK_INIT_JS})
        if args.save_data:
            await send('Page.addScriptToEvaluateOnNewDocument', {'source': SAVE_DATA_INIT_JS})
        if args.medium:
            await send('Page.addScriptToEvaluateOnNewDocument', {'source': MEDIUM_INIT_JS})
        if args.throttle_kbps and args.throttle_kbps > 0:
            await send('Network.emulateNetworkConditions', {
                'offline': False, 'latency': args.latency_ms,
                'downloadThroughput': args.throttle_kbps * 1024 / 8,
                'uploadThroughput': args.throttle_kbps * 1024 / 8,
            })
        if args.fail_once:
            await send('Fetch.enable', {'patterns': [{'urlPattern': '*' + args.fail_once + '*'}]})

        url = f'http://127.0.0.1:{WEB_PORT}{args.path}'
        if args.no_bake:
            url += ('&' if '?' in url else '?') + 'bake=0'
        sep = '&' if '?' in url else '?'
        url = url + sep + 'perfassets=' + str(int(time.time() * 1000))
        await send('Page.navigate', {'url': url})
        T0[0] = time.monotonic()
        reqs.clear()
        finished.clear()
        failures.clear()
        errs.clear()
        warns.clear()
        infos.clear()

        async def drain_for(sec):
            await pump(sec)

        ready = False
        deadline = time.monotonic() + args.ready_timeout
        while time.monotonic() < deadline:
            await pump(0.05)
            try:
                v = await ev('!!(window.AmpAnim && window.AmpAnim.ready === true)')
            except Exception:
                v = False
            if v:
                ready = True
                break
            e = await ev('(window.AmpAnim && window.AmpAnim.error) || (window.__iso && window.__iso.error) || ""')
            if e:
                errs.append('mount error: ' + str(e))
                break
        for _ in range(10):
            await pump(0.02)
            try:
                await send('Runtime.evaluate', {'expression': 'new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))', 'awaitPromise': True})
                break
            except Exception:
                pass

        def net_summary():
            by = {}
            for info in finished.values():
                k = by.setdefault(info['kind'], {'count': 0, 'bytes': 0})
                k['count'] += 1
                k['bytes'] += info.get('bytes', 0)
            return by

        ready_state = None
        try:
            raw = await ev("JSON.stringify((function(){var a=window.AmpAnim,d=a._debug||{},s=(d.bakeStats?d.bakeStats():null);return {ready:a.ready,error:a.error||null,frame:a.frame,bakeActive:!!d.bakeActive,stats:s,readyAt:window.__iso?window.__iso.readyAt:null};})())")
            ready_state = json.loads(raw) if raw else None
        except Exception as e:
            errs.append('state: ' + str(e))
        ready_net = net_summary()
        ready_bytes = sum(v['bytes'] for v in ready_net.values())
        ready_count = sum(v['count'] for v in ready_net.values())

        shots = [int(x) for x in args.shots.split(',') if x.strip()]
        shot_files = []
        if shots and (args.shot_mode == 'ready' or not ready):
            for f in shots:
                p = await take_shot(send, ev, args.label, f, OUT)
                if p:
                    shot_files.append(p)

        await drain_for(args.wait_bg)
        jumps = []
        for jf, jw in ((args.jump_frame, args.jump_wait), (args.jump2_frame, args.jump2_wait)):
            if not jf:
                continue
            await ev('window.AmpAnim.setFrame(%d); 1' % jf)
            await drain_for(jw)
            try:
                raw = await ev("JSON.stringify((function(){var a=window.AmpAnim,d=a._debug||{};return {frame:a.frame,stats:d.bakeStats?d.bakeStats():null};})())")
                js = json.loads(raw) if raw else {}
            except Exception:
                js = {}
            js['requestedFrame'] = jf
            js['net'] = net_summary()
            jumps.append(js)
        if args.wait_all and ready:
            wdead = time.monotonic() + args.wait_all_timeout
            while time.monotonic() < wdead:
                await pump(0.1)
                try:
                    st = await ev("(function(){var d=window.AmpAnim&&window.AmpAnim._debug;var s=d&&d.bakeStats?d.bakeStats():null;return !!(s&&s.bg&&(s.bg.allLoaded||s.bg.total===0));})()")
                except Exception:
                    st = False
                if st:
                    break
            await drain_for(0.3)
        # 等截图前再渲染
        if shots and args.shot_mode == 'after-bg' and ready:
            for f in shots:
                await ev('(function(){window.AmpAnim.setFrame(%d);return new Promise(function(r){requestAnimationFrame(function(){requestAnimationFrame(r);});});})()' % f)
                p = await take_shot(send, ev, args.label, f, OUT)
                if p:
                    shot_files.append(p)
            await ev('window.AmpAnim.setFrame(1); 1')

        stage_shot_files = []
        if args.stage_shots and ready:
            for ps in [x.strip() for x in args.stage_shots.split(',') if x.strip()]:
                try:
                    pv = float(ps)
                    ok = await ev('(function(){var s=window.__jukeStage;if(!s||!s.setProgress)return false;s.setProgress(%s,true);return true;})()' % pv)
                    if ok:
                        await pump(0.6)
                        try:
                            await send('Runtime.evaluate', {'expression': 'new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))', 'awaitPromise': True})
                        except Exception:
                            pass
                        res = await send('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': False})
                        p = OUT / ('perfassets_%s_stage_%s.png' % (args.label, ps.replace('.', '_')))
                        p.write_bytes(base64.b64decode(res['data']))
                        stage_shot_files.append(str(p))
                except Exception as e:
                    errs.append('stage-shot: ' + str(e))

        after_state = None
        try:
            raw = await ev("JSON.stringify((function(){var a=window.AmpAnim,d=a._debug||{},s=(d.bakeStats?d.bakeStats():null);return {ready:a.ready,error:a.error||null,frame:a.frame,bakeActive:!!d.bakeActive,stats:s};})())")
            after_state = json.loads(raw) if raw else None
        except Exception as e:
            errs.append('state2: ' + str(e))
        after_net = net_summary()
        try:
            netinfo = await ev("JSON.stringify((function(){var c=navigator.connection||{};return {et:c.effectiveType||null,dl:c.downlink||null,rtt:c.rtt||null,saveData:!!c.saveData};})())")
        except Exception:
            netinfo = None

        result = {
            'label': args.label,
            'path': args.path,
            'args': {k: v for k, v in vars(args).items() if k not in ('label', 'path')},
            'ready': ready,
            'ready_state': ready_state,
            'after_state': after_state,
            'jumps': jumps,
            'net_at_ready': {'count': ready_count, 'bytes': ready_bytes, 'by_kind': ready_net},
            'net_after': {'count': sum(v['count'] for v in after_net.values()),
                          'bytes': sum(v['bytes'] for v in after_net.values()), 'by_kind': after_net},
            'netinfo': netinfo,
            'fail_hits': fail_hits,
            'net_failures': failures[:20],
            'errors': errs[:20],
            'warnings': warns[:20],
            'infos': infos[-15:],
            'shots': [str(p) for p in shot_files],
            'stage_shots': stage_shot_files,
        }
        outp = OUT / ('perfassets_%s.json' % args.label)
        outp.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
        print(json.dumps({
            'label': args.label, 'ready': ready,
            'net_at_ready': result['net_at_ready'],
            'net_after': result['net_after'],
            'stats_ready': (ready_state or {}).get('stats'),
            'stats_after': (after_state or {}).get('stats'),
            'fail_hits': fail_hits,
            'jumps': [{'frame': j.get('requestedFrame'), 'net': j.get('net'), 'stats': j.get('stats')} for j in jumps],
            'errors': errs[:6],
            'warnings': warns[:8],
            'shots': [str(p) for p in shot_files],
        }, ensure_ascii=False, indent=1))
        rtask.cancel()


async def take_shot(send, ev, label, frame, outdir):
    try:
        await ev('(function(){window.AmpAnim.setFrame(%d);return new Promise(function(r){requestAnimationFrame(function(){requestAnimationFrame(r);});});})()' % frame)
        res = await send('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': False})
        data = base64.b64decode(res['data'])
        p = outdir / ('perfassets_%s_f%03d.png' % (label, frame))
        p.write_bytes(data)
        return p
    except Exception as e:
        print('shot failed', frame, e)
        return None


if __name__ == '__main__':
    asyncio.run(main())
