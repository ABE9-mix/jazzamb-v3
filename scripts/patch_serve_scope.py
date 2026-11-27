# -*- coding: utf-8 -*-
"""Patch: build_generator 接受 orchestrator/history/last_timbres 参数（作用域修复）。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
s = io.open(p, encoding="utf-8").read()

old_sig = "def build_generator(fsm: SongformFSM):"
new_sig = ("def build_generator(fsm: SongformFSM, orchestrator: TimbreOrchestrator,\n"
           "                   history: HistoryWindow, last_timbres: dict):")
assert old_sig in s
s = s.replace(old_sig, new_sig, 1)

old_call = "    hot = MidiHotQueue(build_generator(fsm), target_size=2)"
new_call = "    hot = MidiHotQueue(build_generator(fsm, orchestrator, history, last_timbres), target_size=2)"
assert old_call in s
s = s.replace(old_call, new_call, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("serve scope patched")
