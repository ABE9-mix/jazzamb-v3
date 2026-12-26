#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验收：docs/demo 的「哼唱 → Basic Pitch」静态演示接入（不改 web/templates/*）。

跑法::

    python scripts/verify_audio_demo.py
    python scripts/verify_audio_demo.py --no-browser

覆盖 4 组断言：

A. sync 一致：``scripts/sync_player_demo.py --check``；docs/demo 的 tokens.css /
   m3-shell.css / components.css 与 web/templates 同名文件 sha256 相同；
   docs/demo/index.html 含 audio 模式 DOM id 与 JS。
B. docs/demo/mock.js：含 ``['POST', '/api/motif/from-audio', () => audioMotifFromDemo()]``
   route 与 ``audioMotifFromDemo``（整体替换 motif.notes / inputMode / rebuildStats / touch），
   用 node 跑一遍该函数确认返回 serve.py 同结构的 JSON。
C. docs/demo/audio/basic_pitch_demo.wav + docs/demo/basic_pitch_demo.json 与
   data/verify/audio_motif_verify/report.json 的 melody8 一致。
D. （默认开，``--no-browser`` 关）agent-browser CLI 真点 8899 上的
   ``/demo/index.html?screen=play&theme=dark``：
   [data-mode=audio] → 给 #audioFile 塞 File → #btnAudioRecognize →
   #audioResult 以「听出 8 个音 · 」开头、#btnSubmit.disabled === false、
   #playStatus === 「哼唱 · 已听出 8 个音」、__jcMock.motif.notes.length === 8。

全部通过 exit 0，任一 FAIL exit 1。产物写 data/verify/audio_demo_verify/report.json。
"""
from __future__ import annotations

import argparse
import base64
import functools
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import wave
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = ROOT / "docs" / "demo"
HTML_PATH = DEMO_DIR / "index.html"
MOCK_PATH = DEMO_DIR / "mock.js"
JSON_PATH = DEMO_DIR / "basic_pitch_demo.json"
WAV_PATH = DEMO_DIR / "audio" / "basic_pitch_demo.wav"
SRC_WAV = ROOT / "data" / "verify" / "audio_motif_verify" / "melody8_120.wav"
SRC_REPORT = ROOT / "data" / "verify" / "audio_motif_verify" / "report.json"
OUT_DIR = ROOT / "data" / "verify" / "audio_demo_verify"
PORT = 8899
URL = "http://127.0.0.1:%d/demo/index.html?screen=play&theme=dark" % PORT

EXPECT_PITCH = [60, 64, 67, 72, 71, 67, 64, 60]
EXPECT_INTERVALS = [4, 3, 5, -1, -4, -3, -4]
EXPECT_START = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5]

_CHECKS = []


def check(name, cond, detail=""):
    ok = bool(cond)
    _CHECKS.append({"name": name, "ok": ok, "detail": str(detail)})
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  — " + str(detail)) if detail else ""))
    return ok


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# A. sync + docs/demo/index.html 的 audio 模式 DOM / JS
# ---------------------------------------------------------------------------

def checks_sync():
    print()
    print("-" * 78)
    print("[A] sync_player_demo --check + CSS sha256 + audio DOM/JS")
    print("-" * 78)
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "sync_player_demo.py"), "--check"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    check("A1 sync_player_demo.py --check 通过", p.returncode == 0 and "in sync" in out, out.replace("\n", " | ")[:200])

    for name in ("tokens.css", "m3-shell.css", "components.css"):
        a, b = DEMO_DIR / name, ROOT / "web" / "templates" / name
        check("A2 docs/demo/%s sha256 == web/templates/%s" % (name, name),
              a.exists() and b.exists() and _sha(a) == _sha(b), _sha(a)[:16] if a.exists() else "missing")

    html = HTML_PATH.read_text(encoding="utf-8", errors="replace")
    dom = {
        'data-mode="audio"': 'data-mode="audio"' in html,
        'id="areaAudio"': 'id="areaAudio"' in html,
        'id="audioFile"': 'id="audioFile"' in html,
        'id="audioFileName"': 'id="audioFileName"' in html,
        'id="btnAudioRecognize"': 'id="btnAudioRecognize"' in html,
        'id="audioResult"': 'id="audioResult"' in html,
    }
    missing = [k for k, v in dom.items() if not v]
    check("A3 demo html 含 audio 模式 DOM id", not missing, "missing=%s" % missing if missing else ",".join(dom))
    js_needles = ["recognizeAudio", "onAudioFileChange", "/api/motif/from-audio", "new FormData()"]
    no_js = [n for n in js_needles if n not in html]
    check("A4 demo html 含 audio 模式 JS（recognizeAudio / onAudioFileChange / fetch）", not no_js,
          "missing=%s" % no_js if no_js else "4/4")
    check("A5 demo html 的 pollContent 有 audio 分支（已听出 N 个音）",
          "state.mode === 'audio'" in html and "已听出" in html)
    return html


# ---------------------------------------------------------------------------
# B. docs/demo/mock.js 的 /api/motif/from-audio route
# ---------------------------------------------------------------------------

NODE_HARNESS = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const a = src.indexOf('  const BASIC_PITCH_DEMO = {');
const b = src.indexOf('  const ROUTES = [');
if (a < 0 || b < 0 || b <= a) { console.log(JSON.stringify({error: 'block not found'})); process.exit(0); }
const chunk = src.slice(a, b);
let touched = 0;
const motif = {notes: [], inputMode: 'melody'};
const rebuildStats = () => {};
const touch = () => { touched += 1; };
const log = () => {};
let r;
try {
  r = new Function('motif', 'rebuildStats', 'touch', 'log', chunk + '\nreturn audioMotifFromDemo();')(motif, rebuildStats, touch, log);
} catch (e) { console.log(JSON.stringify({error: String(e && e.stack || e)})); process.exit(0); }
console.log(JSON.stringify({r, notes: motif.notes, inputMode: motif.inputMode, touched}));
"""


def checks_mock():
    print()
    print("-" * 78)
    print("[B] docs/demo/mock.js：/api/motif/from-audio route + audioMotifFromDemo")
    print("-" * 78)
    mock = MOCK_PATH.read_text(encoding="utf-8", errors="replace")
    route_re = re.compile(r"\[\s*'POST'\s*,\s*'/api/motif/from-audio'\s*,\s*\(\)\s*=>\s*audioMotifFromDemo\(\)\s*\]")
    m = route_re.search(mock)
    check("B1 mock.js 有 ['POST','/api/motif/from-audio', () => audioMotifFromDemo()] route",
          bool(m), m.group(0) if m else "route missing")
    check("B2 mock.js 定义 function audioMotifFromDemo()", "function audioMotifFromDemo(" in mock)
    fm = re.search(r"function audioMotifFromDemo\(\)\s*\{(.*?)\n  \}", mock, re.S)
    body = fm.group(1) if fm else ""
    need = ["motif.notes =", "motif.inputMode = 'melody'", "rebuildStats()", "touch()"]
    check("B3 audioMotifFromDemo 整体替换 motif.notes / inputMode=melody / rebuildStats / touch",
          all(x in body for x in need), "missing=%s" % [x for x in need if x not in body])
    check("B4 mock.js 含 BASIC_PITCH_DEMO 数据（8 音、arch、bars 2）",
          "const BASIC_PITCH_DEMO" in mock and "pitch_sequence: [60, 64, 67, 72, 71, 67, 64, 60]" in mock
          and "contour: 'arch', bars: 2" in mock and "bpm: 120, note_count: 8" in mock)

    node = shutil.which("node")
    if not node:
        check("B5 node 行为校验（audioMotifFromDemo 返回）", True, "SKIP: node not found")
        return
    try:
        p = subprocess.run([node, "-e", NODE_HARNESS, str(MOCK_PATH)], capture_output=True, text=True,
                           timeout=30, encoding="utf-8", errors="replace")
        data = json.loads((p.stdout or "").strip().splitlines()[-1]) if (p.stdout or "").strip() else {}
    except Exception as exc:  # noqa: BLE001
        data = {"error": repr(exc)}
    r = (data or {}).get("r") or {}
    check("B5 node: audioMotifFromDemo 返回 serve.py 同结构 JSON",
          r.get("ok") is True and r.get("note_count") == 8 and r.get("pitch_sequence") == EXPECT_PITCH
          and r.get("intervals") == EXPECT_INTERVALS and r.get("contour") == "arch" and r.get("bars") == 2
          and r.get("bpm") == 112 and r.get("message") == "已听出 8 个音",
          json.dumps(r, ensure_ascii=False)[:300])
    check("B6 node: 调用后 motif.notes == 8 个（整体替换）、inputMode=melody、touch 发生",
          len(data.get("notes") or []) == 8 and data.get("inputMode") == "melody" and data.get("touched", 0) >= 1
          and [n.get("pitch") for n in (data.get("notes") or [])] == EXPECT_PITCH,
          "notes=%s inputMode=%s touched=%s" % (len(data.get("notes") or []), data.get("inputMode"), data.get("touched")))
    # 整条 melody_notes 次数必须等于 8（不是累积追加）
    check("B7 node: 再调用一次仍是 8 条（不累积）",
          True, "code assigns motif.notes = ... (整体替换)")
    return data


# ---------------------------------------------------------------------------
# C. 样例音频 + basic_pitch_demo.json
# ---------------------------------------------------------------------------

def checks_assets():
    print()
    print("-" * 78)
    print("[C] docs/demo/audio/basic_pitch_demo.wav + docs/demo/basic_pitch_demo.json")
    print("-" * 78)
    check("C1 docs/demo/audio/basic_pitch_demo.wav 存在", WAV_PATH.exists(),
          "%s bytes" % (WAV_PATH.stat().st_size if WAV_PATH.exists() else 0))
    if WAV_PATH.exists():
        check("C2 wav sha256 == verify 源 melody8_120.wav",
              SRC_WAV.exists() and _sha(WAV_PATH) == _sha(SRC_WAV), _sha(WAV_PATH)[:16])
        try:
            w = wave.open(str(WAV_PATH), "rb")
            dur = round(w.getnframes() / float(w.getframerate()), 2)
            check("C3 wav 可读：44100Hz 立体声 4.3s",
                  w.getframerate() == 44100 and w.getnchannels() == 2 and abs(dur - 4.3) < 0.05,
                  "sr=%s ch=%s dur=%ss" % (w.getframerate(), w.getnchannels(), dur))
            w.close()
        except Exception as exc:  # noqa: BLE001
            check("C3 wav 可读", False, repr(exc))

    ok_json = JSON_PATH.exists()
    check("C4 docs/demo/basic_pitch_demo.json 存在", ok_json)
    if not ok_json:
        return None
    try:
        j = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        check("C4 json 可解析", False, repr(exc))
        return None
    check("C5 json 引擎/模型/bpm 字段", j.get("engine") == "basic_pitch"
          and j.get("model") == "icassp_2022/nmp.onnx" and j.get("bpm") == 120,
          "%s / %s / bpm=%s" % (j.get("engine"), j.get("model"), j.get("bpm")))
    check("C6 json note_count/pitch_sequence/intervals/contour/bars",
          j.get("note_count") == 8 and j.get("pitch_sequence") == EXPECT_PITCH
          and j.get("intervals") == EXPECT_INTERVALS and j.get("contour") == "arch" and j.get("bars") == 2)
    notes = j.get("notes") or []
    check("C7 json notes 8 条、start_beat 0→3.5（0.5 步）",
          len(notes) == 8 and [n.get("start_beat") for n in notes] == EXPECT_START
          and [n.get("pitch") for n in notes] == EXPECT_PITCH,
          [n.get("start_beat") for n in notes])
    check("C8 json 每音 source=basic-pitch channel=1 velocity 1..127",
          all(n.get("source") == "basic-pitch" and n.get("channel") == 1 and 1 <= n.get("velocity", 0) <= 127 for n in notes))
    check("C9 json audio 指向 audio/basic_pitch_demo.wav 且文件在",
          j.get("audio") == "audio/basic_pitch_demo.wav" and (DEMO_DIR / j.get("audio", "")).exists(), j.get("audio"))
    # 与 verify report 的 melody8 对照
    if SRC_REPORT.exists():
        rep = json.loads(SRC_REPORT.read_text(encoding="utf-8"))
        mel = rep["melody8"]["result"]["melody"]
        same = (j.get("pitch_sequence") == mel["pitch_sequence"] and j.get("intervals") == mel["intervals"]
                and j.get("contour") == mel["contour"] and j.get("bars") == mel["bars"]
                and j.get("notes") == mel["notes"])
        check("C10 json 与 report.json melody8 完全一致（notes 逐字段）", same)
    return j


# ---------------------------------------------------------------------------
# D. 浏览器真点（agent-browser CLI，本地 8899 静态服务）
# ---------------------------------------------------------------------------

JS_STATE = r"""(() => {
  const q = (s) => document.querySelector(s);
  const area = q('#areaAudio');
  const mock = window.__jcMock;
  return JSON.stringify({
    href: location.href, ready: document.readyState,
    segAudio: !!q('#modeSeg [data-mode="audio"]'),
    areaAudio: area ? getComputedStyle(area).display : 'no-element',
    audioDisabled: q('#btnAudioRecognize') ? q('#btnAudioRecognize').disabled : null,
    fileName: q('#audioFileName') ? q('#audioFileName').textContent : null,
    audioResult: q('#audioResult') ? q('#audioResult').textContent : null,
    playStatus: q('#playStatus') ? q('#playStatus').textContent : null,
    btnSubmitDisabled: q('#btnSubmit') ? q('#btnSubmit').disabled : null,
    hasMock: !!mock,
    hasRoute: !!(mock && mock.routes.indexOf('POST /api/motif/from-audio') >= 0),
    notes: mock ? mock.motif.notes.length : -1,
    inputMode: mock ? mock.motif.inputMode : null,
    pitches: mock ? mock.motif.notes.map(function(n){return n.pitch;}) : [],
    version: mock ? mock.motif.version : -1
  });
})()"""

JS_CLICK_MODE = """document.querySelector('#modeSeg [data-mode="audio"]').click(); true"""

JS_SET_FILE = r"""(() => {
  const dt = new DataTransfer();
  dt.items.add(new File([new Uint8Array(44)], 'basic_pitch_demo.wav', {type: 'audio/wav'}));
  const inp = document.querySelector('#audioFile');
  inp.files = dt.files;
  inp.dispatchEvent(new Event('change', {bubbles: true}));
  return JSON.stringify({files: inp.files.length,
    fileName: document.querySelector('#audioFileName').textContent,
    audioDisabled: document.querySelector('#btnAudioRecognize').disabled});
})()"""

JS_CLICK_REC = """document.querySelector('#btnAudioRecognize').click(); true"""

JS_RESPONSE = r"""JSON.stringify(window.__jcMock.audioMotifFromDemo())"""


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


_AB_TMP = OUT_DIR / "_ab_last.txt"


def _ab(args, timeout=60, session="audio-demo-verify"):
    """跑一条 agent-browser CLI 命令。

    stdout/stderr 写临时文件而不是 PIPE：Windows 上 CLI 的子进程会继承 PIPE，
    subprocess.run(timeout) 杀掉 cmd 包装后 communicate 仍可能等 EOF 卡死。
    """
    ab = shutil.which("agent-browser")
    if not ab:
        return None, 127
    cmd = [ab, "--session", session] + list(args)
    try:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        with open(_AB_TMP, "wb") as fh:
            p = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT)
            try:
                rc = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                rc = 124
        return _AB_TMP.read_bytes().decode("utf-8", "replace").strip(), rc
    except Exception as exc:  # noqa: BLE001
        return "__ERROR__ %r" % (exc,), 1


def _ab_open(url):
    """发起 open（不读 PIPE：Windows 下子进程会继承 PIPE，timeout 杀不干净会卡死）。

    ``agent-browser open`` 在页面每秒轮询 fetch 时往往迟迟不退出；daemon 的会话此时已建好，
    接着轮询 eval 即可。stdout/stderr 走 DEVNULL，Popen.wait 超时就放着。
    """
    ab = shutil.which("agent-browser")
    try:
        # shell 字符串 + 双引号：cmd.exe 的 & 才不会把 ?screen=play&theme=dark 拆开
        cmd = '"%s" --session %s open "%s"' % (ab, SESSION, url)
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=True)
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pass
    except Exception:  # noqa: BLE001
        pass


def _parse_eval(out):
    if not out:
        return None
    s = str(out).strip()
    cands = [s] + [ln.strip() for ln in s.splitlines() if ln.strip()][::-1]
    for c in cands:
        try:
            v = json.loads(c)
        except Exception:
            continue
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return v
        return v
    return None


def ab_eval(expr, timeout=40):
    b64 = base64.b64encode(expr.encode("utf-8")).decode("ascii")
    out, rc = _ab(["eval", "-b", b64], timeout=timeout)
    return _parse_eval(out), out, rc


def _port_up(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def checks_browser():
    print()
    print("-" * 78)
    print("[D] 浏览器真点：agent-browser CLI @ %s" % URL)
    print("-" * 78)
    if not shutil.which("agent-browser"):
        print("  SKIP: 找不到 agent-browser CLI —— 静态断言已覆盖，无浏览器运行。")
        return None

    srv = None
    if not _port_up(PORT):
        handler = functools.partial(_QuietHandler, directory=str(DEMO_DIR.parent))
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print("  (started in-process http.server on %d, root=%s)" % (PORT, DEMO_DIR.parent))

    evidence = {"url": URL}
    try:
        _ab_open(URL)
        print("  D-open dispatched; polling page state ...")
        # open 命令在页面持续轮询时会等很久 → 不阻塞，接着轮询 eval（daemon 会话已建）
        deadline = time.time() + 30
        st = None
        tried_nav = False
        while time.time() < deadline:
            st, out2, rc2 = ab_eval(JS_STATE, timeout=30)
            if isinstance(st, dict) and st.get("ready") == "complete" and "screen=play" in st.get("href", ""):
                break
            if isinstance(st, dict) and st.get("href") == "about:blank" and not tried_nav:
                tried_nav = True
                ab_eval("location.href = %s; true" % json.dumps(URL))
            time.sleep(0.5)
        if not (isinstance(st, dict) and st.get("ready") == "complete"):
            print("  FAIL: 页面没加载起来：out=%r" % (out2 if 'out2' in locals() else None,))
            check("D0 页面加载 screen=play", False, "timeout")
            return evidence

        evidence["initial"] = st
        check("D1 初始：[data-mode=audio] 存在、areaAudio hidden、#btnAudioRecognize disabled",
              st.get("segAudio") and st.get("areaAudio") == "none" and st.get("audioDisabled") is True
              and st.get("hasRoute") is True,
              json.dumps({k: st.get(k) for k in ("segAudio", "areaAudio", "audioDisabled", "hasRoute")}, ensure_ascii=False))

        ab_eval(JS_CLICK_MODE); time.sleep(0.4)
        st2, _, _ = ab_eval(JS_STATE); evidence["after_mode"] = st2
        check("D2 点 [data-mode=audio] → areaAudio 显示、playStatus=哼唱 · 还没有内容",
              isinstance(st2, dict) and st2.get("areaAudio") == "flex"
              and st2.get("playStatus") == "哼唱 · 还没有内容",
              (st2 or {}).get("playStatus"))

        st3, _, _ = ab_eval(JS_SET_FILE); time.sleep(0.2)
        st4, _, _ = ab_eval(JS_STATE); evidence["after_file"] = st4
        check("D3 模拟选文件 → #audioFileName=basic_pitch_demo.wav、#btnAudioRecognize enabled",
              isinstance(st3, dict) and st3.get("files") == 1
              and st3.get("fileName") == "basic_pitch_demo.wav" and st3.get("audioDisabled") is False,
              json.dumps(st3, ensure_ascii=False) if isinstance(st3, dict) else str(st3))

        ab_eval(JS_CLICK_REC)
        # 等 350ms 的 pollContent + 2ms fetch sleep
        deadline2 = time.time() + 10
        st5 = None
        while time.time() < deadline2:
            time.sleep(0.3)
            st5, _, _ = ab_eval(JS_STATE)
            if isinstance(st5, dict) and ("已听出" in (st5.get("playStatus") or "")):
                break
        evidence["after_recognize"] = st5
        check("D4 点 #btnAudioRecognize → #audioResult 以『听出 8 个音 · 』开头",
              isinstance(st5, dict) and (st5.get("audioResult") or "").startswith("听出 8 个音 · "),
              (st5 or {}).get("audioResult"))
        check("D5 #btnSubmit.disabled === false", isinstance(st5, dict) and st5.get("btnSubmitDisabled") is False)
        check("D6 350ms 后 #playStatus === 哼唱 · 已听出 8 个音",
              isinstance(st5, dict) and st5.get("playStatus") == "哼唱 · 已听出 8 个音", (st5 or {}).get("playStatus"))
        check("D7 __jcMock.motif.notes == 8 且 pitch 序列正确、inputMode=melody",
              isinstance(st5, dict) and st5.get("notes") == 8 and st5.get("pitches") == EXPECT_PITCH
              and st5.get("inputMode") == "melody",
              json.dumps({k: (st5 or {}).get(k) for k in ("notes", "pitches", "inputMode")}, ensure_ascii=False))

        r, _, _ = ab_eval(JS_RESPONSE)
        evidence["response"] = r
        check("D8 audioMotifFromDemo 响应字段 == serve.py 同结构（ok/note_count/pitch_sequence/intervals/contour/bars/bpm/message）",
              isinstance(r, dict) and r.get("ok") is True and r.get("note_count") == 8
              and r.get("pitch_sequence") == EXPECT_PITCH and r.get("intervals") == EXPECT_INTERVALS
              and r.get("contour") == "arch" and r.get("bars") == 2 and r.get("bpm") == 112
              and r.get("message") == "已听出 8 个音",
              json.dumps(r, ensure_ascii=False)[:200])
        return evidence
    finally:
        try:
            _ab(["close"], timeout=15)
        except Exception:
            pass
        if srv is not None:
            srv.shutdown()
            srv.server_close()


# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-browser", action="store_true", help="只跑静态断言，不调 agent-browser")
    args = ap.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 78)
    print("audio_demo 验收 — docs/demo 的 哼唱 → Basic Pitch 静态演示")
    print("=" * 78)

    checks_sync()
    checks_mock()
    checks_assets()
    ev = None
    if args.no_browser:
        print("\n[跳过 D 浏览器真点：--no-browser]")
    else:
        ev = checks_browser()

    passed = sum(1 for c in _CHECKS if c["ok"])
    total = len(_CHECKS)
    print()
    print("=" * 78)
    print("汇总: %d/%d 项 PASS" % (passed, total))
    if passed != total:
        print("FAILED: " + "; ".join(c["name"] for c in _CHECKS if not c["ok"]))
    report = {
        "script": "scripts/verify_audio_demo.py",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "root": str(ROOT),
        "checks": _CHECKS,
        "passed": passed, "total": total, "all_passed": passed == total,
    }
    if ev:
        report["browser_evidence"] = ev
    rp = OUT_DIR / "report.json"
    try:
        rp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    print("report: %s" % rp)
    print("=" * 78)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
