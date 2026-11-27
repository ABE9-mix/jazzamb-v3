# -*- coding: utf-8 -*-
"""JazzAmbient v3 一键启动：双层缓冲（Transformer 真实推理）+ 双 Deck + Material WebUI。

数据流：
  MidiHotQueue（后台 Transformer 推理 / RAG 兜底）
    → WavPreRenderBuffer（FluidSynth 渲染，nominal + 1.8s 尾音）
    → DeckEngine（名义时长小节对齐切换，tail 参与 crossfade）
    → WebUI 实时状态
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

from jazzamb.contracts import MusicalParams
from jazzamb.core.deck import DeckEngine
from jazzamb.core.buffer_pipeline import MidiHotQueue, WavPreRenderBuffer
from jazzamb.engine.transformer_backend import TransformerBackend
from jazzamb.engine.artistic import ArtisticPostProcessor
from jazzamb.engine.songform import SongformFSM
from jazzamb.contracts import SongformState
from jazzamb.mood.guardrails import apply_jazz_guardrails
from jazzamb.output.timbre_orchestrator import TimbreOrchestrator
from jazzamb.engine.style_blueprint import get_blueprint, StyleBorrower, HistoryWindow
from jazzamb.engine.song_arc import SongArc
from jazzamb.engine.long_context import LongContext
from jazzamb.engine.harmony import progression_for
from jazzamb.output.render import read_wav

OUT = ROOT / "data" / "segments" / "serve"
OUT.mkdir(parents=True, exist_ok=True)


def params_from_state(state) -> MusicalParams:
    """从 WebUI 状态取「目标参数」（冷启动 mapper，直接输出目标值）。

    注意：不能用 state.params——它是平滑中的中间值，每帧都在变，
    会导致 refill 持续判定"参数变化"并反复清空队列。
    """
    mood = getattr(state, "mood", None)
    if mood is not None:
        try:
            from jazzamb.mood.mapper import MoodMapper
            p = MoodMapper().map(mood)   # 每次新实例 = 冷启动 → 直接目标值
            p.bars_per_segment = 4
            return p
        except Exception:
            pass
    p = dict(state.params or {})
    return MusicalParams(
        style=p.get("style", "jp_club_jazz"),
        bpm=int(p.get("bpm", 112)),
        swing=float(p.get("swing", 0.0)),
        density=float(p.get("density", 0.5)),
        airiness=float(p.get("airiness", 0.55)),
        warmth=float(p.get("warmth", 0.6)),
        tension=float(p.get("tension", 0.3)),
        bars_per_segment=4,
    )


def _same_params(a: MusicalParams, b: MusicalParams, tol: float = 0.03) -> bool:
    """判断两个参数是否一致（用于校验 WAV 片段是否属于当前参数）。"""
    return (a.style == b.style and int(a.bpm) == int(b.bpm)
            and abs(a.airiness - b.airiness) < tol
            and abs(a.warmth - b.warmth) < tol
            and abs(a.tension - b.tension) < tol)


def build_generator(fsm: SongformFSM, orchestrator: TimbreOrchestrator,
                   history: HistoryWindow, last_timbres: dict,
                   song_arc: SongArc = None, long_ctx: LongContext = None):
    """曲式状态机 → 爵士护栏 → 节奏和声底座 + Transformer 主奏。"""

    def gen(params: MusicalParams):
        # 1) 曲式状态机规划本段（state / role / bars）
        plan = fsm.next_plan(params=params)
        bars = int(plan.bars)
        # 2) 爵士护栏清洗（所有参数必须经过）
        guarded = apply_jazz_guardrails(plan.params, {"scenario": "runtime"})
        p = guarded.params
        # 2.5) 宏观蓝图 + 动态音色分配（TimbreOrchestrator）
        bp = get_blueprint(p.style)
        energy01 = max(0.0, min(1.0, (float(p.density) - 0.2) / 0.6))
        timbres = orchestrator.assign_all(p.style, p.warmth, p.airiness, energy01,
                                          prev=last_timbres.get("current"))
        if orchestrator.relay_decision(plan.state.value, plan.meta.get("bar_start", 1)):
            timbres["lead"] = orchestrator.relay_lead(p.style, timbres["lead"],
                                                       p.warmth, p.airiness, energy01)
            print(f"[serve] timbre relay -> lead={timbres['lead'].name}")
        last_timbres["current"] = timbres
        history.push(p.style, "|".join(c.name for c in progression_for(p.style, 4)),
                     p.density, timbres["lead"].name)
        if guarded.adjustments:
            short = [f"{a['field']}:{a['before']}->{a['after']}" for a in guarded.adjustments]
            print(f"[serve] guardrails: {short}")
        # 3) 节奏与和声底座（VARIATION_IMPROV 加节奏 fill）
        from jazzamb.engine.rhythm import generate_rhythm_harmony
        improv = plan.state == SongformState.VARIATION_IMPROV
        arc_pos = (fsm.total_bars + 1) if song_arc is not None else 1
        density_scale = song_arc.density_at(arc_pos) if song_arc is not None else 1.0
        rhythm = generate_rhythm_harmony(p, bars, improv=improv, density_scale=density_scale)
        # 4) 主奏：Transformer 真实推理 + 艺术后处理
        try:
            backend = TransformerBackend.instance()
            raw, info = backend.generate(p, bars=bars)
            proc = ArtisticPostProcessor(p, seed=int(time.time() * 1000) % 100000).process(raw, bars)
            info["bar_count"] = bars
            info["source"] = "transformer"
            info["songform_state"] = plan.state.value
            info["songform_role"] = plan.role.value
            # 动机识别（lead 前 4 音的音程+节奏指纹）
            if long_ctx is not None and len(proc) >= 4:
                first = proc[:4]
                ivs = tuple(int(first[i + 1].pitch - first[i].pitch) for i in range(len(first) - 1))
                rhythm_fp = tuple(round(n.duration, 2) for n in first)
                motif_id = long_ctx.register_motif(ivs, rhythm_fp, arc_pos)
                lead_t = orchestrator.assign_for_motif(motif_id, p.style, p.warmth,
                                                         p.airiness, energy01, long_ctx)
                new_t, relayed = orchestrator.maybe_relay(
                    long_ctx, arc_pos, plan.state.value, lead_t, p.style,
                    p.warmth, p.airiness, energy01,
                    is_new_motif=long_ctx.is_new_motif(motif_id))
                if relayed:
                    lead_t = new_t
                    long_ctx.bind_timbre(motif_id, new_t.name)
                    print(f"[serve] motif relay {motif_id} -> {new_t.name}")
                timbres["lead"] = lead_t
                info["motif_id"] = motif_id
                long_ctx.record_segment(arc_pos, arc_pos + bars - 1, plan.state.value,
                                        density_scale, lead_t.name, motif_id)
            info["timbres"] = timbres
            info["style_blueprint"] = bp.style
            info["density_scale"] = round(density_scale, 3)
            return rhythm + proc, info
        except Exception as e:
            print(f"[serve] Transformer 失败，RAG 兜底: {type(e).__name__}: {e}")
            from jazzamb.engine.lead import generate_lead
            return rhythm + generate_lead(p, bars), dict(bar_count=bars, source="rag_fallback",
                                                          gen_time_ms=0, songform_state=plan.state.value,
                                                          songform_role=plan.role.value, timbres=timbres,
                                                          style_blueprint=bp.style)

    return gen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5400)
    ap.add_argument("--no-audio", action="store_true")
    args = ap.parse_args()

    import web.app as webapp
    state = webapp.state

    params = params_from_state(state)
    bars = 4  # 4 小节/段：Transformer 约 6s/段，保证启动与响应速度
    print(f"[serve] 初始参数: {params.style} {params.bpm}BPM {bars}小节")

    # ---- 双层缓冲 ----
    fsm = SongformFSM(params=params, seed=None, improv_probability=0.35,
                      songform_override=get_blueprint(params.style).songform)
    orchestrator = TimbreOrchestrator(seed=None)
    history = HistoryWindow(4)
    borrower = StyleBorrower(seed=None)
    last_timbres = {"current": None}
    song_arc = SongArc(72)
    long_ctx = LongContext(72)
    hot = MidiHotQueue(build_generator(fsm, orchestrator, history, last_timbres, song_arc, long_ctx), target_size=2)
    hot.start(params)
    wav_buf = WavPreRenderBuffer(hot, target_size=2)
    wav_buf.start()

    print("[serve] 等待第一个片段（Transformer 真实推理，约 6s）...")
    first = wav_buf.get(timeout=600)
    if first is None:
        raise RuntimeError("初始片段渲染超时")
    print(f"[serve] 初始片段 A: {first.segment.source} "
          f"gen={first.segment.gen_time_ms}ms render={first.render_time_ms}ms "
          f"nominal={first.nominal_sec:.2f}s total={first.total_sec:.2f}s")

    engine = DeckEngine(samplerate=44100, bpm=params.bpm, crossfade_sec=0.005,
                        release_played_deck=True)  # 播完的旧 Deck 释放，让预取补新片段
    deck_meta = {"A": None, "B": None}   # 每片段生成参数（Deck UI 显示）

    def _seg_meta(seg):
        p = seg.params
        return dict(style=p.style, bpm=p.bpm, bars=seg.bar_count,
                    airiness=round(p.airiness, 2), warmth=round(p.warmth, 2),
                    tension=round(p.tension, 2), density=round(p.density, 2),
                    source=seg.source, gen_ms=seg.gen_time_ms)

    audio, sr = read_wav(first.wav_path)
    engine.load_deck("A", audio, bpm=first.segment.bpm, bars=first.segment.bar_count,
                     nominal_sec=first.nominal_sec)
    deck_meta["A"] = _seg_meta(first.segment)
    engine.start_playback("A")
    # Deck B 由 refill 线程从 WavPreRenderBuffer 补齐

    # ---- WebUI 注入 ----
    state.deck_bridge.engine = engine
    state.deck_bridge.mode = "real"
    state.running = True

    def real_deck_payload():
        st = engine.status()
        running = bool(state.running)

        def card(name):
            d = st[name]
            m = dict(deck_meta.get(name) or {})
            return dict(name=name, loaded=d["loaded"],
                        meta=dict(source=m.get("source", "transformer"),
                                  bpm=m.get("bpm", d["bpm"]), bars=m.get("bars", d["bars"]),
                                  style=m.get("style"), airiness=m.get("airiness"),
                                  warmth=m.get("warmth"), tension=m.get("tension"),
                                  density=m.get("density"), gen_ms=m.get("gen_ms")),
                        pos_sec=d["pos_sec"], duration=d["nominal_sec"],
                        gain=d["gain"])

        # 直接切换：Crossfader 只跟随 active（A→0 / B→1），不再有 fading 中间态
        xf = 0.0 if st["active"] == "A" else 1.0

        return dict(running=running, active=st["active"], fading=False,
                    crossfader=round(xf, 3),
                    rhythm_on=state.rhythm_on, lead_on=state.lead_on,
                    rhythm_gain=state.rhythm_gain, lead_gain=state.lead_gain,
                    A=card("A"), B=card("B"), next_switch=None,
                    engine=dict(mode="real", connected=True, import_ok=True, raw=st, error=None))

    state.deck_payload = real_deck_payload

    stop_flag = {"stop": False}

    # ---- 控制钩子 ----
    def _on_stop():
        try:
            engine.stop()
            print("[serve] 音频已停止")
        except Exception as e:
            print(f"[serve] stop 失败: {type(e).__name__}: {e}")

    def _on_start():
        try:
            engine.start(device=None)
            print("[serve] 音频已恢复")
        except Exception as e:
            print(f"[serve] start 失败: {type(e).__name__}: {e}")

    def _on_stems(**_kw):
        try:
            p = params_from_state(state)
            hot.push_priority(p)
            st = engine.status()
            inactive = "B" if st["active"] == "A" else "A"
            engine.unload_deck(inactive)
            print(f"[serve] stems 变化 -> 重建 Deck {inactive}（下一段生效）")
            state.clear_stems_pending()
        except Exception as e:
            print(f"[serve] stems 失败: {type(e).__name__}: {e}")

    def _on_next(**_kw):
        try:
            return engine.request_switch_next_bar()
        except Exception as e:
            print(f"[serve] next 失败: {type(e).__name__}: {e}")

    state.deck_control = dict(start=_on_start, stop=_on_stop,
                              stems=_on_stems, next=_on_next)

    # ---- 预取消费线程：参数变化 → push_priority；空闲 Deck ← WavBuffer ----
    last_sig = None
    last_change = {"t": 0.0}   # 最近一次参数变更时间（用于丢弃变更前的旧片段）

    def refill():
        nonlocal last_sig
        while not stop_flag["stop"]:
            try:
                p = params_from_state(state)
                sig = (p.style, p.bpm, round(p.airiness, 2), round(p.warmth, 2),
                       round(p.tension, 2), round(p.density, 2))
                if last_sig is None:
                    last_sig = sig
                elif sig != last_sig:
                    # 参数变更：清空 MIDI/WAV 两层旧片段，避免切回旧风格
                    hot.push_priority(p)
                    wav_buf.clear()
                    last_sig = sig
                    last_change["t"] = time.time()
                    st = engine.status()
                    inactive = "B" if st["active"] == "A" else "A"
                    engine.unload_deck(inactive)
                    print(f"[serve] 参数变化 -> 清空旧队列，重建 Deck {inactive}")

                st = engine.status()
                for name in ("A", "B"):
                    meta = deck_meta.get(name) or {}
                    is_placeholder = bool(meta.get("placeholder"))
                    # 已加载且不是占位 → 保留；占位片段允许被新片段替换
                    if st[name]["loaded"] and not is_placeholder:
                        continue

                    # 尝试取新片段（丢弃参数变更之前生成的旧片段）
                    buf = wav_buf.get(timeout=0.6)
                    while buf is not None and buf.segment.created_at < last_change["t"] - 0.1:
                        print(f"[serve] 丢弃变更前旧片段 seg{buf.segment.segment_id}")
                        buf = wav_buf.get(timeout=0.05)

                    if buf is not None:
                        audio, sr = read_wav(buf.wav_path)
                        engine.load_deck(name, audio, bpm=buf.segment.bpm,
                                         bars=buf.segment.bar_count,
                                         nominal_sec=buf.nominal_sec)
                        deck_meta[name] = _seg_meta(buf.segment)
                        print(f"[serve] refill {name}: {buf.segment.source} "
                              f"gen={buf.segment.gen_time_ms}ms nominal={buf.nominal_sec:.2f}s")
                    elif not st[name]["loaded"]:
                        # 新片段未就绪：用当前 active 片段循环填充（占位，等新片段替换）
                        active_name = st["active"]
                        ad = engine.decks[active_name]
                        if ad.loaded:
                            engine.load_deck(name, ad.audio.copy(), bpm=ad.bpm,
                                             bars=ad.bars, nominal_sec=ad.nominal_sec)
                            m2 = dict(deck_meta.get(active_name) or {})
                            m2["placeholder"] = True
                            deck_meta[name] = m2
                            print(f"[serve] 新片段未就绪 -> Deck {name} 用当前片段循环填充")
            except Exception as e:
                print(f"[serve] refill 失败: {type(e).__name__}: {e}")
                time.sleep(0.5)
            time.sleep(0.1)

    threading.Thread(target=refill, daemon=True).start()

    if not args.no_audio:
        engine.start(device=None)
        print("[serve] 音频已启动")

    print(f"[serve] WebUI -> http://127.0.0.1:{args.port}")
    try:
        webapp.app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
    finally:
        stop_flag["stop"] = True
        hot.stop()
        wav_buf.stop()
        engine.stop()


if __name__ == "__main__":
    main()
