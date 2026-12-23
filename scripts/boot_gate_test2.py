import asyncio, json, time, urllib.request, websockets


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
        # poll
        seen = {}
        for i in range(500):
            await asyncio.sleep(0.2)
            s = await ev('''JSON.stringify((()=>{var st=document.getElementById('stage'); var el=document.getElementById('bootScreen');
              var out={boot: !!el, lock: document.documentElement.classList.contains('boot-lock'), amp: st?st.dataset.amp:null};
              try{ var d=window.AmpAnim&&window.AmpAnim._debug; if(d&&typeof d.bakeStats==='function'){var bs=d.bakeStats(); out.sets=bs.sets.map(x=>x.name+':'+x.status).join(','); out.q=(d.ctx&&d.ctx.bake&&d.ctx.bake._bgQueue||[]).slice(0,4).map(j=>j.si).join('');} }catch(e){}
              return out;})())''')
            if not s:
                continue
            o = json.loads(s)
            tn = round(time.time() - t0, 2)
            key = (o.get('boot'), o.get('lock'), o.get('amp'))
            if key not in seen:
                seen[key] = tn
                print(tn, o)
            if o.get('boot') is False and o.get('lock') is False and o.get('amp') == 'ready':
                break
            if i > 450:
                break
        print('all transitions:', seen)


asyncio.run(main())
