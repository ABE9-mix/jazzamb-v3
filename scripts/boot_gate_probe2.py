import asyncio, json, time, urllib.request, websockets

def get_tab():
    tabs = json.loads(urllib.request.urlopen('http://127.0.0.1:9625/json', timeout=10).read())
    return next(x for x in tabs if 'index.html' in x.get('url', ''))

async def main():
    t = get_tab()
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
        async def ev(expr):
            r = await send('Runtime.evaluate', {'expression': expr, 'returnByValue': True})
            return r.get('result', {}).get('value')
        await send('Network.enable')
        await send('Network.setCacheDisabled', {'cacheDisabled': True})
        t0 = time.time()
        await send('Page.navigate', {'url': 'http://127.0.0.1:5511/index.html?force3d=1'})
        ready_at = None
        sets_at = {}
        all_at = None
        for i in range(400):
            await asyncio.sleep(0.25)
            s = await ev('''JSON.stringify((()=>{const d=window.AmpAnim&&window.AmpAnim._debug; if(!d||typeof d.bakeStats!=='function') return null; const st=d.bakeStats(); return {ready:!!window.AmpAnim.ready, sets:st.sets.map(x=>x.name+':'+x.status), bg:st.bg?{done:st.bg.done,total:st.bg.total,all:st.bg.allLoaded}:null};})())''')
            if not s or s == "null": continue
            o = json.loads(s)
            tnow = round(time.time() - t0, 2)
            if o.get('ready') and ready_at is None: ready_at = tnow
            for x in o.get('sets', []):
                n, st = x.split(':')
                if st in ('ready', 'failed') and n not in sets_at: sets_at[n] = tnow
            if o.get('bg') and o['bg'].get('all') and all_at is None: all_at = tnow
            if all_at: break
        print('ready_at', ready_at, 'sets_at', sets_at, 'all_at', all_at)

asyncio.run(main())
