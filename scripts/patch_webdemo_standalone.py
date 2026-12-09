# -*- coding: utf-8 -*-
"""把 webdemo/server.py 改成不依赖 serve.py 的独立实现（避免拖入 sounddevice/播放器）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\webdemo\server.py")
s = p.read_text(encoding="utf-8")

old_import = '''from jazzamb.contracts import MusicalParams  # noqa: E402
from jazzamb.engine.arrangement import build_arrangement  # noqa: E402'''
new_import = '''from jazzamb.contracts import MusicalParams  # noqa: E402
from jazzamb.engine.arrangement import build_arrangement, ArrangementGenerator  # noqa: E402
from jazzamb.core.stem_rack import render_stem  # noqa: E402
from jazzamb.output.render import read_wav  # noqa: E402'''
assert old_import in s
s = s.replace(old_import, new_import, 1)

old_mix = '''def _mix_to_wav(plan, by_section: Dict) -> bytes:
    from serve import assemble_full_tracks  # 复用已验证的拼接逻辑

    tracks = assemble_full_tracks(plan, by_section, sr=SR, tail_sec=1.8)'''
new_mix = '''def _assemble(plan, by_section: Dict, tail_sec: float = 1.8) -> Dict[str, np.ndarray]:
    """按小节偏移把各段 stem 拼成整曲时间线（与 serve.assemble_full_tracks 同逻辑）。"""
    from jazzamb.contracts import NoteEvent  # noqa: F401

    spb = 60.0 / plan.params.bpm
    nominal = 0
    for sec in plan.sections:
        nominal = max(nominal, int(round((sec.bar_end) * 4 * spb * SR)))
    total = nominal + int(round(tail_sec * SR))
    roles = ["drums", "bass", "comp", "pad", "lead"]
    tracks = {r: np.zeros((total, 2), dtype=np.float32) for r in roles}
    for sec in plan.sections:
        offset = int(round((sec.bar_start - 1) * 4 * spb * SR))
        for role, stem in by_section.get(sec.index, {}).items():
            path = stem.get("path")
            if not path:
                continue
            audio, _sr = read_wav(path)
            end = min(offset + len(audio), total)
            if end > offset:
                tracks[role][offset:end] += audio[: end - offset]
    return tracks


def _mix_to_wav(plan, by_section: Dict) -> bytes:
    tracks = _assemble(plan, by_section)'''
assert old_mix in s
s = s.replace(old_mix, new_mix, 1)

old_gen = '''    plan = build_arrangement(params.style, params, total_bars=bars)
    from serve import ParallelArrangementGenerator

    gen = ParallelArrangementGenerator(plan, seed=None, backend="rag")
    stems = gen.batch_generate()
    by_section: Dict[int, Dict[str, dict]] = {}
    for s in stems:
        by_section.setdefault(s["section"], {})[s["role"]] = s'''
new_gen = '''    plan = build_arrangement(params.style, params, total_bars=bars)
    gen = ArrangementGenerator(plan, seed=None, backend="rag")

    from concurrent.futures import ThreadPoolExecutor
    from jazzamb.output.timbre_orchestrator import TimbreOrchestrator

    orch = TimbreOrchestrator(seed=None)
    timbres = orch.assign_all(plan.style, params.warmth, params.airiness, 0.5)
    jobs = []
    for sec in plan.sections:
        for role in sec.active_roles:
            jobs.append((sec, role, gen._events_for(sec, role)))

    out_dir = Path(os.environ.get("JAZZAMB_DEMO_DIR", "/tmp/juke-demo"))
    out_dir.mkdir(parents=True, exist_ok=True)

    def _render(job):
        sec, role, events = job
        name = f"{key}_{sec.index:02d}_{role}.wav"
        info = render_stem(role, events, sec.bars, params.bpm, str(out_dir / name),
                           timbre=timbres.get(role))
        info["section"] = sec.index
        info["role"] = role
        return info

    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
        stems = list(pool.map(_render, jobs))
    by_section: Dict[int, Dict[str, dict]] = {}
    for s in stems:
        by_section.setdefault(s["section"], {})[s["role"]] = s'''
assert old_gen in s
s = s.replace(old_gen, new_gen, 1)

p.write_text(s, encoding="utf-8")
print("server.py 独立化完成")
