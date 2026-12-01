# -*- coding: utf-8 -*-
"""端到端验收：serve.py 接入 ContinuousPlayback 之后「重建期间永不中断」。

做的事：
  1. 用 ``--no-audio``（等速空泵）在**临时端口**起一个 serve 实例，
     state 文件与 stem 目录都指向临时目录 —— 不碰正在跑的 5400 实例和它的 WAV；
  2. 采基线：/api/status 的 pos_sec / wall_clock_sec / bar / version_id 都在动；
  3. ``POST /api/mood`` 触发一次结构重建（换 style → 闸门放行）；
  4. 全程 0.2s 采样，断言：
       [1] 重建期间 pos_sec 持续增长、从未归零（旧实现的「跳回某小节偏移」已消失）
       [2] wall_clock_sec 全程严格单调（换版也不回退）
       [3] playing_version 在重建期间保持旧值，换版那一刻才递增
       [4] 换版点落在小节线（[continuous] 日志 + old_pos == (old_bar-1)×小节长度）
       [5] 换版后 bar 从 1 重新计，且 plan 同步换成新的一版
       [6] 无拒收 / 无 mix 错误 / 无静音兜底块
  5. 打印每项 PASS/FAIL，退出码 0/1。

用法：python scripts\\verify_serve_seamless.py
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "serve.py"
BASE = ""
PROC: Optional[subprocess.Popen] = None
LOG = None
FAILS: List[str] = []


# --------------------------------------------------------------------------- #
def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"   {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)
    return ok


def free_port(preferred: int = 5477) -> int:
    for port in (preferred, 0):
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1] if port == 0 else port
        except OSError:
            continue
    raise RuntimeError("没有空闲端口")


def http(method: str, path: str, payload: Any = None,
         timeout: float = 10.0) -> Tuple[int, Any]:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")
        except Exception:
            return exc.code, {}


def get_json(path: str, timeout: float = 10.0) -> Tuple[int, Any]:
    return http("GET", path, None, timeout)


def start_server(port: int, workdir: Path) -> bool:
    global PROC, LOG, BASE
    BASE = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["JAZZAMB_STATE_FILE"] = str(workdir / "state.json")
    env["JAZZAMB_STEM_DIR"] = str(workdir / "stems")
    env["PYTHONIOENCODING"] = "utf-8"
    (workdir / "stems").mkdir(parents=True, exist_ok=True)
    log_path = workdir / "serve.log"
    LOG = open(log_path, "a", encoding="utf-8")
    LOG.write(f"\n===== launch {time.strftime('%Y-%m-%d %H:%M:%S')} port={port} =====\n")
    LOG.flush()
    creation = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    PROC = subprocess.Popen([sys.executable, str(APP), "--port", str(port), "--no-audio"],
                            cwd=str(ROOT), env=env, stdout=LOG, stderr=subprocess.STDOUT,
                            creationflags=creation)
    # 首建 23 个 stem 在本机要 ~90s（transformer 事件生成 + fluidsynth 渲染），给足 5 分钟
    return wait_health(300.0)


def wait_health(timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if PROC is not None and PROC.poll() is not None:
            return False
        try:
            status, body = get_json("/api/health", timeout=2.0)
            if status == 200 and isinstance(body, dict) and body.get("app") == "jazzamb-webui":
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def stop_server() -> None:
    global PROC, LOG
    if PROC is not None and PROC.poll() is None:
        PROC.terminate()
        try:
            PROC.wait(timeout=8)
        except subprocess.TimeoutExpired:
            PROC.kill()
    PROC = None
    if LOG:
        try:
            LOG.flush()
            LOG.close()
        except Exception:
            pass
        LOG = None


def log_text(workdir: Path) -> str:
    try:
        return (workdir / "serve.log").read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def snap() -> Dict[str, Any]:
    """采一帧：/api/status 的播放位置 + /api/synthesis/status 的合成状态。"""
    _, st = get_json("/api/status")
    _, sy = get_json("/api/synthesis/status")
    deck = (st or {}).get("deck") or {}
    pb = deck.get("playback") or {}
    return dict(
        t=time.time(),
        pos_sec=float(pb.get("pos_sec") or 0.0),
        wall=float(pb.get("wall_clock_sec") or 0.0),
        bar=int(pb.get("bar") or 0),
        beat=float(pb.get("beat") or 0.0),
        version=int(pb.get("version_id") or 0),
        pending=int(pb.get("pending_version") or 0),
        loop=int(pb.get("loop") or 0),
        switches=int(pb.get("switch_count") or 0),
        errors=int(pb.get("errors") or 0),
        last_switch=pb.get("last_switch") or {},
        current_bar=int(deck.get("current_bar") or 0),
        running=bool(deck.get("running")),
        state=str((sy or {}).get("state") or ""),
        playing_version=int((sy or {}).get("playing_version") or 0),
        target_version=int((sy or {}).get("version") or 0),
        synth_bar=int((sy or {}).get("current_bar") or 0),
        reason=str((sy or {}).get("reason") or ""),
        bpm=int((deck.get("arrangement") or {}).get("bpm") or 0),
        style=str((deck.get("active_params") or {}).get("style") or ""),
    )


# --------------------------------------------------------------------------- #
def main() -> int:
    global BASE
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    print("=" * 92)
    print("serve.py × ContinuousPlayback 端到端验收：重建期间不中断 / 小节线换版")
    print("=" * 92)

    workdir = Path(tempfile.mkdtemp(prefix="jazzamb-e2e-"))
    port = free_port(5477)
    print(f"  实例：--no-audio（等速空泵） port={port}")
    print(f"  隔离：state={workdir / 'state.json'}  stems={workdir / 'stems'}")
    print(f"  日志：{workdir / 'serve.log'}")

    t0 = time.time()
    if not start_server(port, workdir):
        died = PROC is not None and PROC.poll() is not None
        print(f"  [FAIL] serve 启动失败（{'进程已退出' if died else '5 分钟内未就绪'}，"
              f"{time.time() - t0:.0f}s），日志尾部：")
        print(log_text(workdir)[-3000:])
        stop_server()
        return 1
    print(f"  /api/health OK（{time.time() - t0:.1f}s），首次构建 23 个 stem 已完成")

    try:
        # ---------- 阶段 1：基线 ----------
        print("\n[1] 基线：确认播放位置在动（空泵按实时速率推进 mix）")
        base: List[dict] = []
        deadline = time.time() + 6.0
        while time.time() < deadline:
            base.append(snap())
            time.sleep(0.2)
        pos0, pos1 = base[0]["pos_sec"], base[-1]["pos_sec"]
        wall0, wall1 = base[0]["wall"], base[-1]["wall"]
        print(f"  pos_sec {pos0:.2f} → {pos1:.2f}s（+{pos1 - pos0:.2f}s / 实测 {base[-1]['t'] - base[0]['t']:.2f}s），"
              f"wall_clock {wall0:.2f} → {wall1:.2f}s")
        print(f"  bar {base[0]['bar']} → {base[-1]['bar']}  version=v{base[-1]['version']}  "
              f"style={base[-1]['style']} bpm={base[-1]['bpm']} running={base[-1]['running']}")
        check("空泵在推进播放位置", pos1 > pos0 + 1.0, f"+{pos1 - pos0:.2f}s")
        check("wall_clock 在推进", wall1 > wall0 + 1.0, f"+{wall1 - wall0:.2f}s")
        check("播放器已起播且版本 = v1", base[-1]["running"] and base[-1]["version"] == 1,
              f"running={base[-1]['running']} v{base[-1]['version']}")
        pre_version = base[-1]["version"]
        _st0 = get_json("/api/status")[1] or {}
        _pb0 = ((_st0.get("deck") or {}).get("playback") or {})
        pre_nominal = float(_pb0.get("nominal_sec") or 0.0)
        pre_bars = int(_pb0.get("total_bars") or 0)
        bar_len_samples = (pre_nominal / pre_bars * 44100) if pre_bars else 0.0
        print(f"  v{pre_version} 小节长度 = {pre_nominal / pre_bars:.4f}s "
              f"= {bar_len_samples:.0f} 采样（{pre_bars} 小节 / {pre_nominal:.2f}s）")

        # ---------- 阶段 2：触发一次结构重建 ----------
        print("\n[2] 触发重建：POST /api/mood 切换 style（结构签名变化 → 闸门放行）")
        other_style = "us_swing" if base[-1]["style"] != "us_swing" else "jp_club_jazz"
        status, body = http("POST", "/api/mood", {"style": other_style})
        print(f"  POST /api/mood {{'style': '{other_style}'}} → HTTP {status}, "
              f"changed={ (body or {}).get('changed') }")
        check("mood 请求被接受", status == 200, f"HTTP {status}")

        # ---------- 阶段 3：全程采样直到换版完成 ----------
        print("\n[3] 采样（0.2s/次）直到换版 + 换版后再观察 6s")
        samples: List[dict] = []
        switched = False
        switch_at = 0.0
        deadline = time.time() + 240.0
        while time.time() < deadline:
            s = snap()
            samples.append(s)
            if not switched and s["version"] != pre_version:
                switched = True
                switch_at = s["t"]
            if switched and time.time() - switch_at > 6.0:
                break
            time.sleep(0.2)
        rebuild_samples = [s for s in samples if s["state"] == "rebuilding"]
        print(f"  采样 {len(samples)} 帧 / {samples[-1]['t'] - samples[0]['t']:.1f}s；"
              f"其中 rebuilding 状态 {len(rebuild_samples)} 帧")
        print(f"  state 序列：{sorted({s['state'] for s in samples})}")
        print(f"  playing_version 序列：{[s['playing_version'] for s in samples][::max(1, len(samples)//12)]}")
        if rebuild_samples:
            print(f"  重建期间：pos_sec {rebuild_samples[0]['pos_sec']:.2f} → "
                  f"{rebuild_samples[-1]['pos_sec']:.2f}s，"
                  f"wall {rebuild_samples[0]['wall']:.2f} → {rebuild_samples[-1]['wall']:.2f}s")

        # [1] 重建期间 pos_sec 持续增长、不归零
        in_rebuild = rebuild_samples
        pos_series = [s["pos_sec"] for s in in_rebuild]
        drops = [(a, b) for a, b in zip(pos_series, pos_series[1:]) if b < a - 1e-6]
        zeros = [p for p in pos_series if p <= 1e-9]
        grew = (pos_series[-1] - pos_series[0]) if len(pos_series) >= 2 else 0.0
        rebuild_secs = (in_rebuild[-1]["t"] - in_rebuild[0]["t"]) if len(in_rebuild) >= 2 else 0.0
        print(f"\n[1'] 重建期间位置连续性：{len(pos_series)} 帧 / 重建耗时 {rebuild_secs:.1f}s，"
              f"旧版这 {rebuild_secs:.1f}s 一直在演，pos 增长 {grew:.2f}s，"
              f"回退次数 {len(drops)}，归零帧 {len(zeros)}")
        check("重建期间 pos_sec 从未回退", len(drops) == 0,
              f"{drops[:3]}" if drops else "0 次")
        check("重建期间 pos_sec 从未归零（旧实现的跳回偏移已消失）", len(zeros) == 0,
              f"{len(zeros)} 帧")
        check("重建期间 pos_sec 持续增长", grew > 1.0, f"+{grew:.2f}s")

        # [2] wall_clock 严格单调
        walls = [s["wall"] for s in samples]
        back = [(a, b) for a, b in zip(walls, walls[1:]) if b < a - 1e-6]
        check("[2] wall_clock_sec 全程单调不减（含换版瞬间）", len(back) == 0,
              f"{len(back)} 次回退" if back else f"{walls[0]:.2f} → {walls[-1]:.2f}s")

        # [3] playing_version 换版前保持旧值
        pre_vals = {s["playing_version"] for s in samples
                    if s["state"] == "rebuilding" and s["version"] == pre_version}
        post_vals = {s["version"] for s in samples if s["version"] != pre_version}
        print(f"\n[3] playing_version：重建期间取值集合 {sorted(pre_vals)}；"
              f"换版后 version 集合 {sorted(post_vals)}")
        check("[3] 重建期间 playing_version 保持旧版", pre_vals == {pre_version},
              f"{sorted(pre_vals)} vs v{pre_version}")
        check("[3] 换版后 playing_version 递增到 v2",
              post_vals == {pre_version + 1}, f"{sorted(post_vals)}")
        if switched:
            before = [s for s in samples if s["t"] <= switch_at][-1:]
            after = [s for s in samples if s["t"] > switch_at][:1]
            if before and after:
                print(f"    换版前后各一帧：version v{before[0]['version']} → "
                      f"v{after[0]['version']}，playing_version "
                      f"{before[0]['playing_version']} → {after[0]['playing_version']}，"
                      f"bar {before[0]['bar']} → {after[0]['bar']}，"
                      f"pos_sec {before[0]['pos_sec']:.2f} → {after[0]['pos_sec']:.2f}")
                check("换版后 bar 从 1 重新计", after[0]["bar"] == 1, f"bar={after[0]['bar']}")

        # [4] 换版点落在小节线
        ls = next((s["last_switch"] for s in reversed(samples) if s["last_switch"]), {}) or {}
        old_pos = int(ls.get("old_pos") or 0)
        old_bar = int(ls.get("old_bar") or 0)
        gsample = int(ls.get("global_sample") or 0)
        # 独立算式：v1 从采样 0 起播，第 N 条小节线 = round((N-1) × 4×60/bpm × sr)
        bpm_old = float(base[-1]["bpm"] or 0)
        bar_len_exact = (4.0 * 60.0 / bpm_old * 44100) if bpm_old else 0.0
        expected = int(round((old_bar - 1) * bar_len_exact))
        err = abs(gsample - expected)
        on_grid = (bar_len_exact > 0 and old_bar > 0 and err <= 2
                   and abs(old_pos - expected) <= 2)
        print(f"\n[4] last_switch = {ls}")
        print(f"    old_bar={old_bar} old_pos={old_pos} global_sample={gsample}")
        print(f"    独立算式：(bar-1)×{bar_len_exact:.2f} 采样/小节 = {expected}"
              f"（bpm={bpm_old:.1f}，误差 {err} 采样）")
        check("[4] 换版采样点正好落在小节线", on_grid,
              f"{gsample} vs {expected}（误差 {err} 采样 ≤2）")
        txt = log_text(workdir)
        line = next((ln for ln in txt.splitlines() if "[continuous] 小节线换版" in ln), "")
        adopt = next((ln for ln in txt.splitlines() if "播放已切到" in ln), "")
        print(f"    日志：{line.strip() or '(缺失)'}")
        print(f"    日志：{adopt.strip() or '(缺失)'}")
        check("[4] 日志确认在小节线换版", bool(line) and f"v{pre_version} -> v{pre_version + 1}" in line)
        check("[4] 换版后 plan/cond/timbre 同步挂载", bool(adopt) and f"v{pre_version + 1}" in adopt)

        # [5] 换版后参数跟着换
        last = samples[-1]
        print(f"\n[5] 换版后：style={last['style']} bpm={last['bpm']} bar={last['bar']} "
              f"version=v{last['version']} synth.playing_version=v{last['playing_version']} "
              f"synth.current_bar={last['synth_bar']}")
        check("[5] 换版后 plan 已切到新风格", last["style"] == other_style,
              f"{last['style']} vs {other_style}")
        check("[5] /api/synthesis/status 的 current_bar 与播放位置一致",
              last["synth_bar"] == last["bar"], f"{last['synth_bar']} vs {last['bar']}")
        check("[5] /api/status 的 current_bar 与 playback.bar 一致",
              last["current_bar"] == last["bar"], f"{last['current_bar']} vs {last['bar']}")

        # [6] 干净
        errs = int(last["errors"] or 0)
        refused = txt.count("拒收 commit")
        bad = [ln for ln in txt.splitlines()
               if "Traceback" in ln or "[serve] 小节调度错误" in ln or "on_bar(" in ln and "失败" in ln]
        print(f"\n[6] playback.errors={errs}  日志拒收={refused}  异常行={len(bad)}")
        check("[6] mix 无错误 / 无拒收", errs == 0 and refused == 0 and not bad,
              f"errors={errs} refused={refused} bad={len(bad)}")
        check("[6] 换版计数 = 1", last["switches"] == 1, f"switches={last['switches']}")

    finally:
        stop_server()

    print()
    print("=" * 92)
    if FAILS:
        print(f"结果：{len(FAILS)} 项 FAIL")
        for f in FAILS:
            print(f"  - {f}")
        print(f"完整日志：{workdir / 'serve.log'}")
    else:
        print("结果：全部 PASS —— 重建期间 pos_sec 持续增长，换版在小节线，playing_version 换版才递增")
    print("=" * 92)
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()
        stop_server()
        sys.exit(2)
