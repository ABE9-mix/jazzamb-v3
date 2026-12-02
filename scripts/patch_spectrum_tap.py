# -*- coding: utf-8 -*-
"""把 SpectrumTap 接进 RackPlayer，并开 /api/spectrum。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
s = io.open(p, encoding="utf-8").read()

# 1) import
anchor_imp = "from jazzamb.core.continuous_player import ContinuousPlayback"
if anchor_imp in s and "from jazzamb.output.spectrum import SpectrumTap" not in s:
    s = s.replace(anchor_imp, anchor_imp + "\nfrom jazzamb.output.spectrum import SpectrumTap", 1)

# 2) __init__ 里建 tap
old = """        self.runtime = runtime
        self.stream = None
        self.running = False"""
new = """        self.runtime = runtime
        # 实时频谱（供 UI 用；回调里只 memcpy，FFT 在独立线程）
        self.spectrum = SpectrumTap(samplerate=self.sr)
        self.stream = None
        self.running = False"""
assert old in s, "__init__ block"
s = s.replace(old, new, 1)

# 3) callback push
old = """    def _callback(self, outdata, frames, t, status):
        outdata[:] = self.playback.mix(frames)"""
new = """    def _callback(self, outdata, frames, t, status):
        outdata[:] = self.playback.mix(frames)
        try:
            self.spectrum.push(outdata[:, 0])
        except Exception:
            pass"""
assert old in s, "callback block"
s = s.replace(old, new, 1)

# 4) null loop push
old = """        while not self._stop_event.is_set():
            self.playback.mix(frames)
            nxt += block_sec"""
new = """        while not self._stop_event.is_set():
            block = self.playback.mix(frames)
            try:
                self.spectrum.push(block[:, 0])
            except Exception:
                pass
            nxt += block_sec"""
assert old in s, "null loop block"
s = s.replace(old, new, 1)

# 5) start / stop
old = """        self.running = True
        self._stop_event.clear()
        self._last_bar = 0
        self._last_version = 0"""
new = """        self.running = True
        self._stop_event.clear()
        self._last_bar = 0
        self._last_version = 0
        try:
            self.spectrum.start()
        except Exception:
            pass"""
assert old in s, "start block"
s = s.replace(old, new, 1)

old = """    def stop(self):
        self.running = False
        self._stop_event.set()"""
new = """    def stop(self):
        self.running = False
        self._stop_event.set()
        try:
            self.spectrum.stop()
        except Exception:
            pass"""
assert old in s, "stop block"
s = s.replace(old, new, 1)

# 6) /api/spectrum 路由：挂在 /api/rack/start 之前
anchor = '''    @webapp.app.post("/api/rack/start")'''
route = '''    @webapp.app.get("/api/spectrum")
    def _api_spectrum():
        """实时频谱快照（48 段 + RMS + 可选瀑布历史）。

        参数：
          history=1  附带最近 72 帧（约 2.4s），用于瀑布图
          n=36       历史帧数（默认 72，最大 72）
        """
        try:
            tap = getattr(player, "spectrum", None)
            if tap is None:
                return _json(ok=False, bands=[], rms=0.0, error="no spectrum tap")
            payload = tap.snapshot()
            payload["ok"] = True
            try:
                from flask import request as _rq
                if _rq.args.get("history") in ("1", "true", "yes"):
                    n = max(1, min(72, int(_rq.args.get("n", 72))))
                    payload["history"] = tap.history(n)
            except Exception:
                pass
            return _json(**payload)
        except Exception as exc:
            return _json(ok=False, bands=[], rms=0.0, error=f"{type(exc).__name__}: {exc}")

''' + anchor
assert anchor in s, "rack start anchor"
s = s.replace(anchor, route, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("spectrum integrated into serve.py")
