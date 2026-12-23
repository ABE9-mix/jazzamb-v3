# -*- coding: utf-8 -*-
"""重拍 01/02/03 备用静态图：用当前 3D 运行时同画面（含 groundTitle 地面文字）截图 2880x1800 → 2560x1600 webp。
 - 隐藏 DOM 文本层（.scene / nav / rail / hero-ground / demo-window）后截 canvas。
 - 同时把 groundTitle 文字烘焙进静帧（新 UI 一致）。
"""
import asyncio, base64, json, urllib.request, websockets
from pathlib import Path
from PIL import Image

OUT = Path(r"F:\Audio\jazzamb-v3\docs\assets\img\fallback")
TMP = Path(r"F:\Audio\jazzamb-v3\data\fallback_reshoot")
TMP.mkdir(parents=True, exist_ok=True)

HIDE_CSS = ".stage-nav,.stage-rail,.stage-status,.scene,.demo-window,.hero-ground,#tunePanel,.boot-screen{visibility:hidden!important}"


async def main():
    tabs = json.loads(urllib.request.urlopen('http://127.0.0.1:9625/json', timeout=10).read())
    t = next(x for x in tabs if 'index.html' in x.get('url', ''))
    async with websockets.connect(t['webSocketDebuggerUrl'], max_size=None) as ws:
        cid = 0

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({'id': mine, 'method': method, 'params': params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get('id') == mine:
                    return m['result']

        async def ev(e):
            r = await send('Runtime.evaluate', {'expression': e, 'returnByValue': True})
            return r.get('result', {}).get('value')

        await send('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 900, 'deviceScaleFactor': 2, 'mobile': False})
        await asyncio.sleep(0.8)
        print('ready?', await ev('window.AmpAnim && window.AmpAnim.ready'))
        # ensure all sets loaded (we are in a force3d session after earlier probes — check)
        print(await ev('JSON.stringify(window.AmpAnim._debug.bakeStats().sets.map(s=>s.name+":"+s.status))'))
        # insert hide style
        await ev('''(function(){ if(document.getElementById('shot-hide')) return 1; var st=document.createElement('style'); st.id='shot-hide'; st.textContent=%s; document.head.appendChild(st); return 1; })()''' % json.dumps(HIDE_CSS))

        for p, frame, name in [(0, 1, 'f01'), (0.46, 72, 'f72'), (0.92, 96, 'f96')]:
            await ev('document.documentElement.style.scrollBehavior="auto"; window.__jukeStage.setProgress(%s, true); 1' % p)
            for i in range(60):
                await asyncio.sleep(0.25)
                fr = await ev('window.__jukeStage.getFrame()')
                if fr and abs(fr.get('shown', 0) - frame) < 0.3:
                    break
            await asyncio.sleep(1.0)
            res = await send('Page.captureScreenshot', {'format': 'png'})
            png = TMP / (name + '.png')
            png.write_bytes(base64.b64decode(res['data']))
            im = Image.open(png).convert('RGB')
            print(name, im.size)
            im2 = im.resize((2560, 1600), Image.LANCZOS)
            out = OUT / (name + '.webp')
            im2.save(out, 'WEBP', quality=80, method=6)
            print(name, 'saved', out.stat().st_size)

        # remove hide style, restore metric
        await ev('(function(){var s=document.getElementById("shot-hide"); if(s) s.remove(); return 1;})()')
        await send('Emulation.setDeviceMetricsOverride', {'width': 1440, 'height': 900, 'deviceScaleFactor': 1, 'mobile': False})


asyncio.run(main())
