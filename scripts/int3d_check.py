import asyncio, base64, json, urllib.request, websockets
from pathlib import Path


async def main():
    tabs = json.loads(urllib.request.urlopen('http://127.0.0.1:9632/json', timeout=10).read())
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

        s = await ev('JSON.stringify(window.AmpAnim._debug.bakeStats().lod)')
        print('lod:', str(s)[:600])
        r = await send('Page.captureScreenshot', {'format': 'png'})
        Path(r'F:\Audio\jazzamb-v3\data\m3site\int3d-after-ready-hd.png').write_bytes(base64.b64decode(r['data']))
        await ev('window.dispatchEvent(new WheelEvent("wheel",{deltaY:120,deltaMode:0,bubbles:true,cancelable:true})); 1')
        await asyncio.sleep(2.5)
        print('after wheel:', await ev('JSON.stringify({y:Math.round(scrollY), p:+window.__jukeStage.getProgress().toFixed(3), scene:document.getElementById("stage").dataset.scene})'))
        r = await send('Page.captureScreenshot', {'format': 'png'})
        Path(r'F:\Audio\jazzamb-v3\data\m3site\int3d-02.png').write_bytes(base64.b64decode(r['data']))


asyncio.run(main())
