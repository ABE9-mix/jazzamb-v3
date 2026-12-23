import asyncio, base64, json, time, urllib.request, websockets
from pathlib import Path

OUT = Path(r"F:\Audio\jazzamb-v3\data\m3site")


async def run(ws, cid_box):
    pass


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

        await send('Network.setCacheDisabled', {'cacheDisabled': True})
        t0 = time.time()
        await send('Page.navigate', {'url': 'http://127.0.0.1:5511/index.html?force3d=1&t=%d' % int(t0)})
        await asyncio.sleep(0.7)
        print('early:', await ev('JSON.stringify({boot: !!document.getElementById("bootScreen"), lock: document.documentElement.classList.contains("boot-lock")})'))
        r = await send('Page.captureScreenshot', {'format': 'png'})
        Path(OUT / 'boot-screen-lock.png').write_bytes(base64.b64decode(r['data']))

        # skip button test
        print('skip click:', await ev('document.getElementById("bootSkip").click(), JSON.stringify({lock: document.documentElement.classList.contains("boot-lock"), boot: !!document.getElementById("bootScreen")})'))
        await asyncio.sleep(0.8)
        print('after skip:', await ev('JSON.stringify({boot: !!document.getElementById("bootScreen"), lock: document.documentElement.classList.contains("boot-lock")})'))

        # fallback path: navigate ?fallback=1 -> should release at once
        t1 = time.time()
        await send('Page.navigate', {'url': 'http://127.0.0.1:5511/index.html?fallback=1&t=%d' % int(t1)})
        for i in range(100):
            await asyncio.sleep(0.2)
            s = await ev('JSON.stringify({boot: !!document.getElementById("bootScreen"), lock: document.documentElement.classList.contains("boot-lock"), amp: document.getElementById("stage").dataset.amp})')
            o = json.loads(s)
            if not o['boot'] and not o['lock']:
                print('fallback release at', round(time.time() - t1, 2), o)
                break
        print('fallback amp:', await ev('document.getElementById("stage").dataset.amp'))

        # deep link p=0.92 -> boot gone without lock
        t2 = time.time()
        await send('Page.navigate', {'url': 'http://127.0.0.1:5511/index.html?force3d=1&p=0.92&t=%d' % int(t2)})
        await asyncio.sleep(1.5)
        print('deeplink:', await ev('JSON.stringify({boot: !!document.getElementById("bootScreen"), lock: document.documentElement.classList.contains("boot-lock"), y: Math.round(scrollY), p: +window.__jukeStage.getProgress().toFixed(2)})'))


asyncio.run(main())
