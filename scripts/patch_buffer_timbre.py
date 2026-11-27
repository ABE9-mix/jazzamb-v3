# -*- coding: utf-8 -*-
"""Patch buffer_pipeline.py: MidiSegment 携带 timbres，渲染时按分配的 program/gain。"""
import io

p = r"F:\Audio\jazzamb-v3\jazzamb\core\buffer_pipeline.py"
src = io.open(p, encoding="utf-8").read()
orig = src

# 1) MidiSegment 加 timbres 字段
src = src.replace(
    '    source: str = "transformer"\n    created_at: float = field(default_factory=time.time)',
    '    source: str = "transformer"\n    timbres: dict = field(default_factory=dict)\n    created_at: float = field(default_factory=time.time)',
    1,
)

# 2) _write_midi 接受 timbres
src = src.replace(
    "def _write_midi(events: List[NoteEvent], bpm: float, path: str):",
    "def _write_midi(events: List[NoteEvent], bpm: float, path: str, timbres: dict = None):",
    1,
)
src = src.replace(
    '        inst = pretty_midi.Instrument(program=prog.get(voice, 0),\n                                      is_drum=(voice == "drums"), name=voice)',
    '        t = (timbres or {}).get(voice)\n'
    '        program = int(t.program) if t is not None else prog.get(voice, 0)\n'
    '        g = float(t.gain) if t is not None else 1.0\n'
    '        inst = pretty_midi.Instrument(program=program,\n'
    '                                      is_drum=(voice == "drums"), name=voice)',
    1,
)
src = src.replace(
    '            inst.notes.append(pretty_midi.Note(velocity=int(e.velocity), pitch=int(e.pitch),\n                                                   start=float(start), end=float(end)))',
    '            vel = int(max(1, min(127, e.velocity * g)))\n'
    '            inst.notes.append(pretty_midi.Note(velocity=vel, pitch=int(e.pitch),\n'
    '                                                   start=float(start), end=float(end)))',
    1,
)

# 3) render_segment_with_tail 传 timbres
src = src.replace("    _write_midi(seg.events, seg.bpm, mid)", "    _write_midi(seg.events, seg.bpm, mid, timbres=seg.timbres)", 1)

# 4) MidiHotQueue._loop 创建 MidiSegment 时带 timbres
src = src.replace(
    '                    events=events,\n                    params=params,\n                    source=info.get("source", "transformer"),',
    '                    events=events,\n                    params=params,\n                    source=info.get("source", "transformer"),\n                    timbres=info.get("timbres", {}),',
    1,
)

assert src != orig, "no changes applied"
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
print("buffer_pipeline patched")
