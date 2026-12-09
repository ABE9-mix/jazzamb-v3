# -*- coding: utf-8 -*-
"""验收：iframe 嵌入 + 主题同步 + 播放 + 无报错。"""
import asyncio
import json
import urllib.request
from pathlib import Path

import websockets

PORT = 9460

JS = r"""
(() => {
  const f = document.getElementById('demoIframe');
  let inner = null;
  try { inner = f.contentDocument; } catch (e) {}
  const audio = inner ? inner.getElementById('demoAudio') : null;
  return JSON.stringify({
    pageTheme: document.documentElement.dataset.theme,
    innerTheme: inner ? inner.documentElement.dataset.theme : null,
    src: f ? f.getAttribute('src') : null,
    paused: audio ? audio.paused : null,
    time: audio ? +audio.currentTime.toFixed(2) : null
  });
})()
"""
JS_TOGGLE = "document.getElementById('themeToggle').click(); 1"
JS_CLICK = "document.getElementById('demoIframe').contentDocument.getElementById('btnPlay').click(); 1"


async def main() -> int:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    t = next((x for x in tabs if "abe9-mix.github.io" in x.get("url", "") or "docs/index.html" in x.get("url", "")), None)
    if not t:
        print("找不到页面")
        return 2
    errors = []
    async with websockets.connect(t["webSocketDebuggerUrl"], max_size=None) as ws:
        cid = 0

        async def send(method, params=None):
            nonlocal cid
            cid += 1
            mine = cid
            await ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("method") == "Runtime.exceptionThrown":
                    errors.append(json.dumps(m["params"]["exceptionDetails"], ensure_ascii=False)[:300])
                if m.get("id") == mine:
                    return m["result"]

        async def eval_js(expr):
            r = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            v = r.get("result", {}).get("value")
            return json.loads(v) if isinstance(v, str) else v

        await send("Runtime.enable")
        await send("Page.enable")
        await send("Page.reload", {"ignoreCache": True})
        await asyncio.sleep(3.5)

        a = await eval_js(JS)
        print("初始:", json.dumps(a, ensure_ascii=False))

        await eval_js(JS_TOGGLE)
        await asyncio.sleep(1.4)
        b = await eval_js(JS)
        print("切换后:", json.dumps(b, ensure_ascii=False))

        await eval_js(JS_CLICK)
        await asyncio.sleep(2.8)
        c = await eval_js(JS)
        print("播放:", json.dumps(c, ensure_ascii=False))

        checks = {
            "iframe 加载": a["innerTheme"] is not None,
            "初始主题一致": a["pageTheme"] == a["innerTheme"],
            "切换后主题同步": b["pageTheme"] != a["pageTheme"] and b["innerTheme"] == b["pageTheme"],
            "点击后音频在播": c["paused"] is False and c["time"] > 0,
            "无脚本报错": len(errors) == 0,
        }
        print()
        for k, v in checks.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        if errors:
            print("  报错:", errors[:3])
        ok = all(checks.values())
        print("RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1


raise SystemExit(asyncio.run(main()))
