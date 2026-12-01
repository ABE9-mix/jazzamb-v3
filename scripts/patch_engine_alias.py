# -*- coding: utf-8 -*-
"""给 serve.py 的 5400 加上 /engine/* 别名，使手机页面无论从 5400 还是 5401 打开都能控制引擎。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
s = io.open(p, encoding="utf-8").read()

anchor = '''    @webapp.app.post("/api/rack/stop")
    def _api_rack_stop():
        player.stop()
        state.running = False
        return _json(ok=True, running=False)
'''
assert anchor in s, "rack stop route not found"

addition = anchor + '''
    # ---- /engine/* 别名（手机页面从 5400 打开时也能直接控制，无需跨端口）----
    @webapp.app.get("/engine/status")
    def _engine_status_alias():
        pos = runtime.playback.position() if getattr(runtime, "playback", None) else {}
        ap = dict(getattr(runtime.plan.params, "__dict__", {}) or {})
        return _json(
            running=bool(player.running),
            style=str(ap.get("style") or runtime.plan.style),
            bpm=int(round(float(ap.get("bpm") or 0))),
            bar=int(pos.get("bar") or 0),
            stage=str((runtime.cond.log[-1]["stage"] if runtime.cond.log else "") or ""),
            wall_clock_sec=round(float(pos.get("wall_clock_sec") or 0.0), 2),
        )

    @webapp.app.post("/engine/start")
    def _engine_start_alias():
        if not player.running:
            player.start()
        state.running = True
        return _json(ok=True, running=True)

    @webapp.app.post("/engine/stop")
    def _engine_stop_alias():
        player.stop()
        state.running = False
        return _json(ok=True, running=False)
'''

s = s.replace(anchor, addition, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("engine aliases added to serve.py")