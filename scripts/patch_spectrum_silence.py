# -*- coding: utf-8 -*-
"""给 SpectrumTap 加 silence()：停止播放时自然衰减到基线。"""
import io

p1 = r"F:\Audio\jazzamb-v3\jazzamb\output\spectrum.py"
s = io.open(p1, encoding="utf-8").read()

s = s.replace(
    "        self._running = False\n        self._thread: Optional[threading.Thread] = None",
    "        self._running = False\n        self._silence = False\n        self._thread: Optional[threading.Thread] = None",
    1,
)
s = s.replace(
    "            if data is not None:\n                self._analyse(data)",
    "            if data is None and self._silence:\n                data = np.zeros(self.fft_size, dtype=np.float32)\n            if data is not None:\n                self._analyse(data)",
    1,
)
s = s.replace(
    "    # ---------------- 生命周期 ----------------\n    def start(self) -> None:",
    "    # ---------------- 生命周期 ----------------\n    def silence(self) -> None:\n        \"\"\"让频谱自然衰减到基线（播放停止时调用）。\"\"\"\n        self._silence = True\n\n    def start(self) -> None:",
    1,
)
s = s.replace(
    "        self._ts = time.time()\n        self._frames += 1",
    "        self._ts = time.time()\n        if self._silence and float(np.max(self._values)) < 0.004:\n            self._silence = False\n        self._frames += 1",
    1,
)
io.open(p1, "w", encoding="utf-8", newline="\n").write(s)

p2 = r"F:\Audio\jazzamb-v3\serve.py"
t = io.open(p2, encoding="utf-8").read()
t = t.replace(
    "        self._stop_event.set()\n        try:\n            self.spectrum.stop()\n        except Exception:\n            pass",
    "        self._stop_event.set()\n        try:\n            self.spectrum.silence()   # 不杀线程：让它自己衰减到基线\n        except Exception:\n            pass",
    1,
)
io.open(p2, "w", encoding="utf-8", newline="\n").write(t)
print("silence() added")
