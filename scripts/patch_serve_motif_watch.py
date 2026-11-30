# -*- coding: utf-8 -*-
"""给 serve.py 加 MotifWatcher：用户手机输入动机（current.json 变化）后自动重建整曲。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
s = io.open(p, encoding="utf-8").read()

# 1) 在 ServeRuntime 类后插入 MotifWatcher
anchor = "class ServeRuntime:"
assert anchor in s
# 找到 ServeRuntime 类定义结束（下一个顶层 class/def 前）——简化：插在 rebuild_whole_track 前
anchor2 = "def rebuild_whole_track(runtime: ServeRuntime, params: MusicalParams) -> dict:"
assert anchor2 in s
motif_watcher = '''class MotifWatcher(threading.Thread):
    """监听用户动机（data/motifs/current.json）变化，变化时触发整曲重建。"""

    def __init__(self, on_change: Callable[[], None], interval: float = 1.0):
        super().__init__(daemon=True)
        self.on_change = on_change
        self.interval = float(interval)
        self._stop_event = threading.Event()
        self.last_digest: Optional[str] = None

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                from jazzamb.engine.motif_bank import motif_digest
                d = motif_digest()
                if self.last_digest is not None and d != self.last_digest:
                    print(f"[serve] 动机变化 -> 重建整曲 (digest {self.last_digest} -> {d})", flush=True)
                    self.on_change()
                self.last_digest = d
            except Exception as e:
                print(f"[serve] MotifWatcher 错误: {type(e).__name__}: {e}", flush=True)
            self._stop_event.wait(self.interval)

    def stop(self) -> None:
        self._stop_event.set()


''' + anchor2
s = s.replace(anchor2, motif_watcher, 1)

# 2) 确保 typing 导入 Callable/Optional
if "from typing import" in s:
    import re
    m = re.search(r"from typing import ([^\n]+)", s)
    if m and "Callable" not in m.group(1):
        s = s.replace(m.group(0), m.group(0) + ", Callable", 1)
    if m and "Optional" not in m.group(1):
        s = s.replace(m.group(0), m.group(0) + ", Optional", 1)
else:
    s = s.replace("import threading", "import threading\nfrom typing import Callable, Optional", 1)

# 3) main 里启动 MotifWatcher
old_watch = '''    watcher = ParamWatcher(
        params_provider=_current_params,
        on_change=lambda new_params, old_sig, new_sig: rebuild_whole_track(runtime, new_params),
        interval=0.5,
    )
    watcher.start()'''
new_watch = '''    watcher = ParamWatcher(
        params_provider=_current_params,
        on_change=lambda new_params, old_sig, new_sig: rebuild_whole_track(runtime, new_params),
        interval=0.5,
    )
    watcher.start()

    motif_watcher = MotifWatcher(lambda: rebuild_whole_track(runtime, _current_params()), interval=1.0)
    motif_watcher.start()'''
assert old_watch in s
s = s.replace(old_watch, new_watch, 1)

# 4) finally 里 stop
s = s.replace("        watcher.stop()\n        player.stop()", "        watcher.stop()\n        motif_watcher.stop()\n        player.stop()", 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("MotifWatcher wired")
