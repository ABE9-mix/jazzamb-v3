# -*- coding: utf-8 -*-
"""Gate 3 客观验收：JazzAmbient v3 · 全链路自动化与 Material WebUI 闭环。

本脚本会：
1. 用真实 HTTP 请求启动并探测 Flask 调试台（默认 http://127.0.0.1:5400）；
2. 逐个调用所有 UI 控件对应的后端 API，断言 200 + 状态变化；
3. 连续推送两次昼夜 HA Webhook，断言平滑参数在 2 次内变化，并等待下一小节边界生效；
4. 重启服务，验证情绪与 Deck 状态持久化；
5. 检查页面关键控件与 fetch 绑定是否齐全；
6. 输出逐项指标，全部通过打印 PASS（退出码 0）。

用法：
    C:\\Users\\ABE9\\AppData\\Local\\Programs\\Python\\Python310\\python.exe scripts\\verify_gate3.py
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "web" / "app.py"
DEFAULT_PORT = int(os.environ.get("JAZZAMB_WEB_PORT", "5400"))
BASE = ""
SERVER_LOG = None
PROCESS: Optional[subprocess.Popen] = None
STATE_FILE: Optional[Path] = None

RESULTS: List[Dict[str, Any]] = []


# ---------------------------------------------------------------------------
# 基础设施
# ---------------------------------------------------------------------------
def say(text: str = "") -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("utf-8", "replace").decode("utf-8", "replace"), flush=True)


def record(area: str, name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append({"area": area, "name": name, "ok": bool(ok), "detail": detail})
    mark = "PASS" if ok else "FAIL"
    say(f"  [{mark}] {name}" + (f"  ·  {detail}" if detail else ""))
    return ok


def section(title: str) -> None:
    say("")
    say(f"[{title}]")


def find_free_port(preferred: int) -> int:
    for port in [preferred, preferred + 1, preferred + 2, 5401, 5402, 5410]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http(method: str, path: str, payload: Any = None, timeout: float = 8.0) -> Tuple[int, Any, str]:
    """返回 (status, parsed_json_or_text, raw_text)。"""
    url = BASE + path
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        status = exc.code
    except Exception as exc:
        return 0, None, f"{type(exc).__name__}: {exc}"
    try:
        return status, json.loads(raw), raw
    except json.JSONDecodeError:
        return status, None, raw


def get_json(path: str, timeout: float = 8.0) -> Tuple[int, Any]:
    status, body, _ = http("GET", path, timeout=timeout)
    return status, body


def post(path: str, payload: Dict[str, Any], timeout: float = 8.0) -> Tuple[int, Any]:
    status, body, _ = http("POST", path, payload, timeout=timeout)
    return status, body


def wait_server(timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if PROCESS is not None and PROCESS.poll() is not None:
            return False
        status, body = get_json("/api/health", timeout=1.0)
        if status == 200 and isinstance(body, dict) and body.get("app") == "jazzamb-webui":
            return True
        time.sleep(0.25)
    return False


def start_server(port: int, state_file: Path) -> bool:
    global PROCESS, SERVER_LOG, BASE
    BASE = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["JAZZAMB_WEB_PORT"] = str(port)
    env["JAZZAMB_STATE_FILE"] = str(state_file)
    env["PYTHONIOENCODING"] = "utf-8"
    (ROOT / "web" / ".runtime").mkdir(parents=True, exist_ok=True)
    SERVER_LOG = open(ROOT / "web" / ".runtime" / "gate3_server.log", "a", encoding="utf-8")
    SERVER_LOG.write(f"\n===== launch {time.strftime('%Y-%m-%d %H:%M:%S')} port={port} =====\n")
    SERVER_LOG.flush()
    creation = 0
    if os.name == "nt":
        creation = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    PROCESS = subprocess.Popen(
        [sys.executable, str(APP)],
        cwd=str(ROOT),
        env=env,
        stdout=SERVER_LOG,
        stderr=subprocess.STDOUT,
        creationflags=creation,
    )
    return wait_server()


def stop_server() -> None:
    global PROCESS, SERVER_LOG
    if PROCESS is not None and PROCESS.poll() is None:
        PROCESS.terminate()
        try:
            PROCESS.wait(timeout=6)
        except subprocess.TimeoutExpired:
            PROCESS.kill()
            try:
                PROCESS.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
    PROCESS = None
    if SERVER_LOG:
        try:
            SERVER_LOG.close()
        except Exception:
            pass
        SERVER_LOG = None


def tail_server_log(lines: int = 40) -> str:
    path = ROOT / "web" / ".runtime" / "gate3_server.log"
    if not path.exists():
        return "(无日志)"
    text = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(text[-lines:])


def approx(a: Any, b: Any, tol: float = 1e-6) -> bool:
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return a == b


def delta_table(before: Dict[str, Any], after: Dict[str, Any]) -> Tuple[Dict[str, float], float]:
    deltas: Dict[str, float] = {}
    for key in ("bpm", "swing", "density", "airiness", "warmth", "tension"):
        if key in before and key in after:
            deltas[key] = round(float(after[key]) - float(before[key]), 4)
    score = max([abs(v) for v in deltas.values()] or [0.0])
    return deltas, score


def fmt_deltas(deltas: Dict[str, float]) -> str:
    return " ".join(f"Δ{k}={v:+.3f}" if k != "bpm" else f"Δbpm={v:+.0f}" for k, v in deltas.items())


# ---------------------------------------------------------------------------
# 验证项
# ---------------------------------------------------------------------------
HTML_REQUIRED_IDS = [
    "style-chips", "mood-chips", "slider-energy", "slider-airiness", "slider-warmth",
    "map-bpm", "map-swing", "map-density", "map-tension",
    "deck-a", "deck-b", "a-state", "b-state", "a-meta", "b-meta", "a-meter", "b-meter",
    "a-pos", "b-pos", "a-gain", "b-gain",
    "crossfader", "crossfader-value", "xf-mode", "stem-rhythm-toggle", "stem-lead-toggle",
    "stem-rhythm-gain", "stem-lead-gain", "btn-deck-toggle", "btn-next-bar",
    "rhythm-pending", "lead-pending", "stems-note",
    "sensor-presets", "sensor-lux", "sensor-kelvin", "sensor-temp", "sensor-occupancy",
    "btn-webhook", "log-json", "log-count", "btn-log-refresh",
]

API_ENDPOINTS = [
    "/api/status", "/api/mood", "/api/ha/webhook", "/api/simulator",
    "/api/deck/start", "/api/deck/stop", "/api/deck/crossfader",
    "/api/deck/stems", "/api/deck/next", "/api/log",
]


def test_page_and_basics() -> None:
    section("1. 页面与基础路由")
    status, body, raw = http("GET", "/")
    missing = [item for item in HTML_REQUIRED_IDS if f'id="{item}"' not in raw]
    record("page", "GET / 返回 200 且页面可渲染", status == 200 and "<title>" in raw.lower(),
           f"HTTP {status}, {len(raw)} bytes")
    record("page", "关键控件 id 齐全", not missing, f"{len(HTML_REQUIRED_IDS) - len(missing)}/{len(HTML_REQUIRED_IDS)}"
           + (f", 缺失: {missing}" if missing else ""))
    missing_api = [ep for ep in API_ENDPOINTS if ep not in raw]
    record("page", "前端 fetch 绑定覆盖全部 API", not missing_api, f"{len(API_ENDPOINTS) - len(missing_api)}/{len(API_ENDPOINTS)}"
           + (f", 缺失: {missing_api}" if missing_api else ""))

    status, body = get_json("/api/status")
    ok = (status == 200 and isinstance(body, dict) and body.get("ok") is True
          and isinstance(body.get("params"), dict) and isinstance(body.get("deck"), dict)
          and isinstance(body.get("sensors"), dict) and isinstance(body.get("engine"), dict))
    record("api", "GET /api/status 返回完整状态", ok,
           f"HTTP {status}, running={body.get('running') if isinstance(body, dict) else None}, "
           f"mapper={body.get('engine', {}).get('mapper') if isinstance(body, dict) else None}")


def test_panel1_mood() -> None:
    section("2. 面板 1 · 情绪与风格控制（无空壳控件）")
    # 2.1 风格切换 jp -> us
    status, body = post("/api/mood", {"style": "us_swing"})
    pending_style = (body.get("pending_params") or {}).get("style") if isinstance(body, dict) else None
    ok = (status == 200 and body and body.get("style") == "us_swing"
          and body.get("target_params", {}).get("style") == "us_swing"
          and pending_style == "us_swing")
    record("panel1", "风格切换 jp_club_jazz → us_swing", ok,
           f"HTTP {status}, style={body.get('style') if body else None}, pending.style={pending_style}, target.swing={body.get('target_params', {}).get('swing') if body else None}")
    status, status_body = get_json("/api/status")
    record("panel1", "风格切换状态回显（GET /api/status）",
           status == 200 and status_body.get("style") == "us_swing",
           f"HTTP {status}, style={status_body.get('style') if status_body else None}")

    # 2.2 风格切回
    status, body = post("/api/mood", {"style": "jp_club_jazz"})
    record("panel1", "风格切换 us_swing → jp_club_jazz",
           status == 200 and body.get("style") == "jp_club_jazz",
           f"HTTP {status}, style={body.get('style') if body else None}")

    # 2.3 情绪预设
    status, body = post("/api/mood", {"mood": "warm"})
    ok = (status == 200 and body.get("mood") == "warm"
          and approx(body.get("energy"), 0.42) and approx(body.get("warmth"), 0.78))
    record("panel1", "情绪预设 chill → warm", ok,
           f"HTTP {status}, mood={body.get('mood') if body else None}, energy={body.get('energy') if body else None}, warmth={body.get('warmth') if body else None}")
    status, status_body = get_json("/api/status")
    record("panel1", "情绪预设状态回显", status == 200 and status_body.get("mood") == "warm",
           f"HTTP {status}, mood={status_body.get('mood') if status_body else None}")

    # 2.4 三个滑块
    before_status, before = get_json("/api/status")
    before_pending = (before.get("pending_params") or before.get("params") or {}) if before else {}
    for key, value in [("energy", 0.82), ("airiness", 0.20), ("warmth", 0.90)]:
        status, body = post("/api/mood", {key: value})
        echo = body.get(key) if isinstance(body, dict) else None
        status2, check = get_json("/api/status")
        echoed = check.get(key) if isinstance(check, dict) else None
        record("panel1", f"滑块 {key} → {value:.2f}", status == 200 and approx(echo, value) and approx(echoed, value),
               f"HTTP {status}, POST={echo}, status={echoed}")
    # 滑块改动确实进入映射参数（pending 数值变化）
    status, after = get_json("/api/status")
    after_pending = (after.get("pending_params") or after.get("params") or {}) if after else {}
    deltas, score = delta_table(before_pending, after_pending)
    record("panel1", "滑块变化驱动 MusicalParams 变化", status == 200 and score >= 0.01,
           fmt_deltas(deltas))


def test_panel2_deck() -> None:
    section("3. 面板 2 · DJ 双 Deck 与通道（无空壳控件）")
    # 先做两轮 stop -> start，验证状态机可重复恢复、停止时位置冻结。
    cycle_ok = True
    cycle_frozen = []
    cycle_stops = []
    for _ in range(2):
        status, body = post("/api/deck/start", {})
        deck = body.get("deck", {}) if isinstance(body, dict) else {}
        cycle_ok = cycle_ok and status == 200 and body.get("running") is True and deck.get("running") is True
        time.sleep(0.22)
        status, running_status = get_json("/api/status")
        pos_before = float((running_status.get("deck", {}).get("A", {}) or {}).get("pos_sec", 0.0))
        status, body = post("/api/deck/stop", {})
        cycle_stops.append(body.get("running") if isinstance(body, dict) else None)
        time.sleep(0.28)
        _, stopped_1 = get_json("/api/status")
        time.sleep(0.28)
        _, stopped_2 = get_json("/api/status")
        p1 = float((stopped_1.get("deck", {}).get("A", {}) or {}).get("pos_sec", -1))
        p2 = float((stopped_2.get("deck", {}).get("A", {}) or {}).get("pos_sec", -2))
        cycle_ok = cycle_ok and status == 200 and body.get("running") is False and abs(p1 - p2) < 0.001
        cycle_frozen.append({"before": round(pos_before, 2), "after": round(p1, 2), "frozen": abs(p1 - p2) < 0.001})
    # 恢复运行，供后续 Crossfader / Stems / 下一小节测试
    status, body = post("/api/deck/start", {})
    deck = body.get("deck", {}) if isinstance(body, dict) else {}
    ok = (status == 200 and body.get("running") is True and deck.get("running") is True
          and deck.get("A", {}).get("loaded") is True and deck.get("B", {}).get("loaded") is True
          and cycle_ok)
    record("panel2", "Deck 启动 / 停止 / 再启动（2 轮）", ok,
           f"HTTP {status}, cycles=2, stop_runs={cycle_stops}, running={body.get('running') if body else None}, "
           f"frozen={cycle_frozen}")

    # Crossfader（手动模式）
    status, body = post("/api/deck/crossfader", {"value": 0.75})
    deck = body.get("deck", {}) if isinstance(body, dict) else {}
    record("panel2", "Crossfader → 0.75（手动）", status == 200 and approx(deck.get("crossfader"), 0.75)
           and deck.get("crossfader_mode") == "manual",
           f"HTTP {status}, crossfader={deck.get('crossfader')}, active={deck.get('active')}, mode={deck.get('crossfader_mode')}")
    status, status_body = get_json("/api/status")
    record("panel2", "Crossfader 状态回显", status == 200 and approx(status_body.get("crossfader"), 0.75),
           f"HTTP {status}, crossfader={status_body.get('crossfader') if status_body else None}")

    # Stems 独立开关：Rhythm OFF / Lead ON
    status, body = post("/api/deck/stems", {
        "rhythm_on": False, "lead_on": True, "rhythm_gain": 0.30, "lead_gain": 0.66,
    })
    deck = body.get("deck", {}) if isinstance(body, dict) else {}
    pending_fields = deck.get("stems_pending_fields") or []
    ok = (status == 200 and deck.get("rhythm_on") is False and deck.get("lead_on") is True
          and approx(deck.get("rhythm_gain"), 0.30) and approx(deck.get("lead_gain"), 0.66)
          and deck.get("stems_pending") is True and "rhythm_on" in pending_fields)
    record("panel2", "Rhythm 独立关闭（Lead 保持开启，下一段生效）", ok,
           f"HTTP {status}, rhythm_on={deck.get('rhythm_on')}, lead_on={deck.get('lead_on')}, "
           f"stems_pending={deck.get('stems_pending')}, fields={pending_fields}")

    # 反向：Rhythm ON / Lead OFF，验证互不影响
    status, body = post("/api/deck/stems", {
        "rhythm_on": True, "lead_on": False, "rhythm_gain": 0.88, "lead_gain": 0.40,
    })
    deck = body.get("deck", {}) if isinstance(body, dict) else {}
    pending_fields = deck.get("stems_pending_fields") or []
    ok = (status == 200 and deck.get("rhythm_on") is True and deck.get("lead_on") is False
          and approx(deck.get("rhythm_gain"), 0.88) and approx(deck.get("lead_gain"), 0.40)
          and deck.get("stems_pending") is True and "lead_on" in pending_fields)
    record("panel2", "Lead 独立关闭（Rhythm 保持开启，下一段生效）", ok,
           f"HTTP {status}, rhythm_on={deck.get('rhythm_on')}, lead_on={deck.get('lead_on')}, "
           f"stems_pending={deck.get('stems_pending')}, fields={pending_fields}")
    status, status_body = get_json("/api/status")
    record("panel2", "通道开关状态回显", status == 200
           and status_body.get("rhythm_on") is True and status_body.get("lead_on") is False
           and status_body.get("deck", {}).get("stems_pending") is True,
           f"HTTP {status}, rhythm_on={status_body.get('rhythm_on') if status_body else None}, "
           f"lead_on={status_body.get('lead_on') if status_body else None}, "
           f"stems_pending={status_body.get('deck', {}).get('stems_pending') if status_body else None}")

    # 下一小节切入
    before_status, before = get_json("/api/status")
    current_active = before.get("deck", {}).get("active") if before else "B"
    expected_target = "B" if current_active == "A" else "A"
    status, body = post("/api/deck/next", {})
    switch = body.get("switch", {}) if isinstance(body, dict) else {}
    ok = (status == 200 and switch.get("target") == expected_target and float(switch.get("in_sec", -1)) >= 0
          and body.get("deck", {}).get("crossfader_mode") == "auto")
    record("panel2", "下一小节切入排队（自动 Crossfader）", ok,
           f"HTTP {status}, target={switch.get('target')}, in_sec={switch.get('in_sec')}, "
           f"mode={body.get('deck', {}).get('crossfader_mode')}")

    # 等待小节边界，确认 active Deck 实际切换且 Crossfader 跟随 active
    deadline = time.time() + float(switch.get("in_sec", 2.0)) + 3.0
    switched = False
    crossfader_followed = False
    waited = 0.0
    start_wait = time.time()
    now = None
    while time.time() < deadline:
        status, now = get_json("/api/status")
        if now and now.get("deck", {}).get("active") == expected_target:
            switched = True
            waited = round(time.time() - start_wait, 2)
            expected_xf = 0.0 if expected_target == "A" else 1.0
            crossfader_followed = approx(now.get("deck", {}).get("crossfader"), expected_xf)
            break
        time.sleep(0.2)
    # 再切回另一个方向，验证 A→0 / B→1 两个方向都跟随
    status2, next_body = post("/api/deck/next", {})
    second_target = "B" if (now or {}).get("deck", {}).get("active") == "A" else "A"
    second_in = float((next_body.get("switch") or {}).get("in_sec", 2.0))
    deadline2 = time.time() + second_in + 3.0
    second_ok = False
    second_xf = None
    while time.time() < deadline2:
        _, second_now = get_json("/api/status")
        if second_now and second_now.get("deck", {}).get("active") == second_target:
            second_xf = second_now.get("deck", {}).get("crossfader")
            second_ok = approx(second_xf, 0.0 if second_target == "A" else 1.0)
            break
        time.sleep(0.2)
    record("panel2", "小节边界实际切换 Deck（Crossfader 双向跟随）",
           status == 200 and switched and crossfader_followed and second_ok,
           f"第一次 active={expected_target if switched else '未变化'}, crossfader={now.get('deck', {}).get('crossfader') if now else None}; "
           f"第二次 active={second_target if second_ok else '未变化'}, crossfader={second_xf}")

    # 停止，并再次确认停止后位置不推进
    status, before_stop = get_json("/api/status")
    pos_before_stop = float((before_stop.get("deck", {}).get("A", {}) or {}).get("pos_sec", 0.0))
    status, body = post("/api/deck/stop", {})
    time.sleep(0.3)
    _, stopped_a = get_json("/api/status")
    time.sleep(0.3)
    _, stopped_b = get_json("/api/status")
    pos_a = float((stopped_a.get("deck", {}).get("A", {}) or {}).get("pos_sec", -1))
    pos_b = float((stopped_b.get("deck", {}).get("A", {}) or {}).get("pos_sec", -2))
    record("panel2", "Deck 停止 /api/deck/stop（位置冻结）",
           status == 200 and body.get("running") is False and abs(pos_a - pos_b) < 0.001,
           f"HTTP {status}, running={body.get('running') if body else None}, "
           f"pos_before={round(pos_before_stop, 2)}, frozen={round(pos_a, 2)}/{round(pos_b, 2)}")


def test_panel3_sensors() -> None:
    section("4. 面板 3 · 传感器模拟器（无空壳控件）")
    # 场景预设
    for preset, expected in [
        ("morning", {"lux": 120.0, "color_temp_kelvin": 3800.0, "temperature": 20.5, "time_of_day": "morning"}),
        ("night", {"lux": 4.0, "color_temp_kelvin": 2600.0, "temperature": 21.0, "time_of_day": "night"}),
        ("empty", {"lux": 12.0, "color_temp_kelvin": 4000.0, "temperature": 21.5, "time_of_day": "night"}),
    ]:
        status, body = post("/api/simulator", {"preset": preset})
        sensors = body.get("sensors", {}) if isinstance(body, dict) else {}
        ok = status == 200 and all(approx(sensors.get(k), v) for k, v in expected.items())
        if preset == "empty":
            ok = ok and sensors.get("occupancy") is False
        record("panel3", f"场景预设 {preset}", ok,
               f"HTTP {status}, lux={sensors.get('lux')}, kelvin={sensors.get('color_temp_kelvin')}, "
               f"temp={sensors.get('temperature')}, occupancy={sensors.get('occupancy')}, period={sensors.get('time_of_day')}")

    # 自定义传感器滑块
    payload = {"lux": 500, "color_temp_kelvin": 5000, "temperature": 24.5,
               "occupancy": True, "time_of_day": "day"}
    status, body = post("/api/simulator", payload)
    sensors = body.get("sensors", {}) if isinstance(body, dict) else {}
    ok = (status == 200 and approx(sensors.get("lux"), 500)
          and approx(sensors.get("color_temp_kelvin"), 5000)
          and approx(sensors.get("temperature"), 24.5)
          and sensors.get("occupancy") is True)
    record("panel3", "自定义 lux / 色温 / 温度 / occupancy", ok,
           f"HTTP {status}, {sensors}")

    # HA Webhook 直传
    hook = {"lux": 42, "color_temp_kelvin": 3100, "temperature": 21.7,
            "occupancy": True, "time_of_day": "evening"}
    status, body = post("/api/ha/webhook", hook)
    sensors = body.get("sensors", {}) if isinstance(body, dict) else {}
    ok = (status == 200 and approx(sensors.get("lux"), 42)
          and approx(sensors.get("color_temp_kelvin"), 3100)
          and approx(sensors.get("temperature"), 21.7)
          and sensors.get("time_of_day") == "evening")
    record("panel3", "HA Webhook 直传字段", ok, f"HTTP {status}, {sensors}")

    # HA Webhook 兼容 state_changed 包装
    wrapped = {"event_type": "state_changed",
               "new_state": {"lux": 18, "color_temp_kelvin": 2700, "temperature": 20.8,
                             "occupancy": True, "time_of_day": "night"}}
    status, body = post("/api/ha/webhook", wrapped)
    sensors = body.get("sensors", {}) if isinstance(body, dict) else {}
    record("panel3", "HA Webhook state_changed 包装兼容",
           status == 200 and approx(sensors.get("lux"), 18),
           f"HTTP {status}, lux={sensors.get('lux')}, period={sensors.get('time_of_day')}")

    # HA 真实事件嵌套：event.data.entity_id / new_state.state
    nested = {"event": {"data": {"entity_id": "sensor.illuminance",
                                 "new_state": {"state": "77"}}}}
    status, body = post("/api/ha/webhook", nested)
    sensors = body.get("sensors", {}) if isinstance(body, dict) else {}
    record("panel3", "HA Webhook entity 嵌套事件解析",
           status == 200 and approx(sensors.get("lux"), 77),
           f"HTTP {status}, lux={sensors.get('lux')}")


def test_environment_smoothing() -> None:
    section("5. 环境联动与平滑滤波（连续两次昼夜变化）")
    # 基线：白天 + 明确主观情绪
    post("/api/simulator", {"preset": "day"})
    post("/api/mood", {"style": "jp_club_jazz", "mood": "chill",
                       "energy": 0.40, "airiness": 0.55, "warmth": 0.60})
    time.sleep(0.15)
    status, before = get_json("/api/status")
    base_pending = dict(before.get("pending_params") or before.get("params") or {})
    base_effective = dict(before.get("params") or {})
    say(f"  基线 params: bpm={base_pending.get('bpm')} density={base_pending.get('density')} "
        f"airiness={base_pending.get('airiness')} warmth={base_pending.get('warmth')}")

    # 第 1 次推送：夜
    night = {"lux": 2, "color_temp_kelvin": 2500, "temperature": 20.0,
             "occupancy": True, "time_of_day": "night"}
    status, body = post("/api/ha/webhook", night)
    after1 = dict(body.get("pending_params") or {})
    d1, score1 = delta_table(base_pending, after1)
    record("env", "昼夜推送 #1（夜）后参数变化", status == 200 and score1 >= 0.01,
           f"HTTP {status}, {fmt_deltas(d1)}")

    # 第 2 次推送：昼
    day = {"lux": 900, "color_temp_kelvin": 5800, "temperature": 23.0,
           "occupancy": True, "time_of_day": "day"}
    status, body = post("/api/ha/webhook", day)
    after2 = dict(body.get("pending_params") or {})
    d2, score2 = delta_table(after1, after2)
    record("env", "昼夜推送 #2（昼）后参数变化", status == 200 and score2 >= 0.01,
           f"HTTP {status}, {fmt_deltas(d2)}")
    record("env", "参数在 2 次推送内变化（客观指标）", max(score1, score2) >= 0.01,
           f"最大参数变化幅度={max(score1, score2):.4f}（阈值 0.01）")

    # 平滑后在下一小节边界生效
    bar_seconds = float(before.get("bar", {}).get("bar_seconds") or 2.2)
    deadline = time.time() + min(12.0, bar_seconds * 3 + 2)
    applied = False
    wait_used = 0.0
    t0 = time.time()
    while time.time() < deadline:
        status, now = get_json("/api/status")
        current = now.get("params", {}) if now else {}
        _, score_apply = delta_table(base_effective, current)
        if score_apply >= 0.005 and not now.get("pending_params"):
            applied = True
            wait_used = round(time.time() - t0, 2)
            break
        time.sleep(0.2)
    record("env", "平滑参数在下一小节边界生效", applied,
           f"小节长度 {bar_seconds:.2f}s, 生效等待 {wait_used}s, now.bpm={now.get('params', {}).get('bpm') if now else None}")


def test_log() -> None:
    section("6. 日志检查器")
    status, body = get_json("/api/log?limit=10")
    logs = body.get("log") if isinstance(body, dict) else None
    ok = (status == 200 and isinstance(logs, list) and 0 < len(logs) <= 10
          and all(isinstance(item, dict) and "event" in item and "ts" in item for item in logs))
    record("log", "GET /api/log 返回最近 10 条 JSON", ok,
           f"HTTP {status}, count={len(logs) if isinstance(logs, list) else 'n/a'}")
    if isinstance(logs, list) and logs:
        events = [item.get("event") for item in logs[:5]]
        record("log", "日志包含真实事件类型", any(e in events for e in ("ha_webhook", "simulator", "bar_apply", "mood_update", "deck_start")),
               f"最近事件={events}")


def test_persistence(port: int) -> None:
    section("7. 环境联动与持久化（重启回显）")
    post("/api/mood", {"style": "us_swing", "mood": "focused", "energy": 0.66,
                       "airiness": 0.33, "warmth": 0.71})
    post("/api/deck/crossfader", {"value": 0.25})
    post("/api/deck/stems", {"rhythm_on": False, "lead_on": True,
                             "rhythm_gain": 0.41, "lead_gain": 0.77})
    time.sleep(0.2)
    status, snapshot = get_json("/api/status")
    saved = {
        "style": snapshot.get("style"),
        "mood": snapshot.get("mood"),
        "energy": snapshot.get("energy"),
        "airiness": snapshot.get("airiness"),
        "warmth": snapshot.get("warmth"),
        "crossfader": snapshot.get("crossfader"),
        "rhythm_on": snapshot.get("rhythm_on"),
        "rhythm_gain": snapshot.get("rhythm_gain"),
        "lead_gain": snapshot.get("lead_gain"),
    }
    say(f"  保存前: {json.dumps(saved, ensure_ascii=False)}")

    stop_server()
    time.sleep(0.4)
    assert STATE_FILE is not None
    if not start_server(port, STATE_FILE):
        record("persistence", "服务重启（持久化验证）", False, "重启失败")
        return
    status, restored = get_json("/api/status")
    checks = [
        ("style", "us_swing"), ("mood", "focused"), ("energy", 0.66),
        ("airiness", 0.33), ("warmth", 0.71), ("crossfader", 0.25),
        ("rhythm_gain", 0.41), ("lead_gain", 0.77),
    ]
    mismatches = []
    for key, expected in checks:
        actual = restored.get(key)
        if isinstance(expected, str):
            ok = actual == expected
        else:
            ok = approx(actual, expected, 1e-3)
        if not ok:
            mismatches.append(f"{key}:{actual}!={expected}")
    ok = status == 200 and restored.get("rhythm_on") is False and not mismatches
    record("persistence", "重启后情绪 / Crossfader / 通道状态回显", ok,
           f"HTTP {status}, mismatches={mismatches or 'none'}, rhythm_on={restored.get('rhythm_on')}")
    say(f"  重启后: style={restored.get('style')} mood={restored.get('mood')} "
        f"crossfader={restored.get('crossfader')} rhythm_on={restored.get('rhythm_on')}")


def summarize() -> bool:
    section("汇总")
    total = len(RESULTS)
    passed = sum(1 for item in RESULTS if item["ok"])
    failed = total - passed
    areas: Dict[str, List[Dict[str, Any]]] = {}
    for item in RESULTS:
        areas.setdefault(item["area"], []).append(item)
    area_text = " · ".join(f"{name} {sum(1 for x in items if x['ok'])}/{len(items)}" for name, items in areas.items())
    say(f"  {area_text}")
    say(f"  总计 {passed}/{total} 项通过，失败 {failed} 项")
    metrics = {
        "gate": 3,
        "total": total,
        "passed": passed,
        "failed": failed,
        "areas": {name: {"passed": sum(1 for x in items if x['ok']), "total": len(items)} for name, items in areas.items()},
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    say("GATE3_METRICS " + json.dumps(metrics, ensure_ascii=False))
    if failed:
        say("")
        say("失败明细:")
        for item in RESULTS:
            if not item["ok"]:
                say(f"  - {item['area']} / {item['name']}: {item['detail']}")
        say("GATE3_RESULT: FAIL")
    else:
        say("GATE3_RESULT: PASS")
    return failed == 0


def main() -> int:
    global STATE_FILE
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    say("=" * 64)
    say("JazzAmbient v3 · Gate 3 验证（Material WebUI 全链路闭环）")
    say(f"项目根: {ROOT}")
    say(f"Python: {sys.version.split()[0]}")
    say("=" * 64)

    if not APP.exists():
        say(f"找不到 {APP}")
        return 1

    temp_dir = Path(tempfile.mkdtemp(prefix="jazzamb_gate3_"))
    STATE_FILE = temp_dir / "state.json"
    port = find_free_port(DEFAULT_PORT)
    say(f"启动调试台: http://127.0.0.1:{port}  (state={STATE_FILE})")
    if not start_server(port, STATE_FILE):
        say("服务启动失败，最近日志：")
        say(tail_server_log(60))
        stop_server()
        return 1

    try:
        test_page_and_basics()
        test_panel1_mood()
        test_panel2_deck()
        test_panel3_sensors()
        test_environment_smoothing()
        test_log()
        test_persistence(port)
    finally:
        stop_server()

    ok = summarize()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
