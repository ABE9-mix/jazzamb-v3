# -*- coding: utf-8 -*-
"""JazzAmbient 播放器 GUI 验收脚本。

子命令
------
    python scripts/verify_player_gui.py gateway --port 5402
        启动播放器兼容网关（/player + /api 反代 5400），前台常驻，用于 check_design / 预览。

    python scripts/verify_player_gui.py api
        实测 POST /api/rack/start -> /api/status.running 翻转 -> POST /api/rack/stop。

    python scripts/verify_player_gui.py ws
        通过 5401 发 note_on/note_off，验证 data/motifs/current.json 的 melody.note_count 增加。

    python scripts/verify_player_gui.py window
        打印 JazzAmbient 窗口标题与尺寸（用于确认 1280×800 / 1024×700）。

    python scripts/verify_player_gui.py screenshot --out path.png
        系统级截图当前 JazzAmbient 窗口。

    python scripts/verify_player_gui.py memory --pid PID --seconds 300
        每 5 秒采样工作集内存，输出增长值（验收 < 50MB）。

说明：只读/只控制测试动作，不 kill 5400/5401 外部进程。
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import os
import sys
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WEB = "http://127.0.0.1:5400"
MOTIF = "http://127.0.0.1:5401"
TITLE = "JazzAmbient"
SHOT_DIR = ROOT / "web" / ".runtime" / "player-gui"


def get_json(url: str, timeout: float = 5.0):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def post_json(url: str, payload: dict, timeout: float = 15.0):
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def find_window(title: str = TITLE, pid: int = 0) -> int:
    if os.name != "nt":
        return 0
    user32 = ctypes.windll.user32
    if pid:
        result = []
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd, _):
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if int(owner.value) == int(pid) and user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length:
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buffer, length + 1)
                    result.append((int(hwnd), buffer.value))
            return True

        user32.EnumWindows(EnumWindowsProc(callback), 0)
        if result:
            return result[0][0]
        return 0
    user32.FindWindowW.restype = wintypes.HWND
    return int(user32.FindWindowW(None, title) or 0)


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """返回窗口可见边界（优先 DWM 扩展边框，排除不可见的阴影边距）。"""
    rect = wintypes.RECT()
    try:
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
        if dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)) == 0:
            return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        pass
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def cmd_gateway(args) -> int:
    from desktop_app import PlayerGateway

    gateway = PlayerGateway(start_port=args.port)
    url = gateway.start()
    print(f"[verify] gateway: {url}", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        gateway.stop()
    return 0


def cmd_api(args) -> int:
    before = get_json(WEB + "/api/status")
    print("before:", json.dumps({"running": before.get("running"), "deck_running": (before.get("deck") or {}).get("running")}, ensure_ascii=False))
    start = post_json(WEB + "/api/rack/start", {})
    print("POST /api/rack/start ->", json.dumps(start, ensure_ascii=False))
    time.sleep(1.2)
    during = get_json(WEB + "/api/status")
    during_running = bool((during.get("deck") or {}).get("running", during.get("running")))
    print("during:", json.dumps({"running": during.get("running"), "deck_running": (during.get("deck") or {}).get("running")}, ensure_ascii=False))
    stop = post_json(WEB + "/api/rack/stop", {})
    print("POST /api/rack/stop ->", json.dumps(stop, ensure_ascii=False))
    time.sleep(0.8)
    after = get_json(WEB + "/api/status")
    after_running = bool((after.get("deck") or {}).get("running", after.get("running")))
    print("after:", json.dumps({"running": after.get("running"), "deck_running": (after.get("deck") or {}).get("running")}, ensure_ascii=False))
    ok = during_running is True and after_running is False
    print("[verify] play/pause toggle:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def _motif_counts() -> tuple[int, int]:
    data = get_json(MOTIF + "/motifs")
    melody = data.get("melody") or {}
    rhythm = data.get("rhythm") or {}
    return int(melody.get("note_count") or 0), int(rhythm.get("note_count") or 0)


async def _ws_note_test() -> None:
    import websockets

    async with websockets.connect("ws://127.0.0.1:5401", open_timeout=5, close_timeout=2) as ws:
        await ws.send(json.dumps({"type": "mode", "mode": "melody"}))
        await asyncio.sleep(0.1)
        await ws.send(json.dumps({"type": "note_on", "note": 64, "velocity": 104, "channel": 1, "source": "verify"}))
        await asyncio.sleep(0.25)
        await ws.send(json.dumps({"type": "note_off", "note": 64, "velocity": 0, "channel": 1, "source": "verify"}))
        await asyncio.sleep(0.5)
        # 读一下服务端 state 广播
        try:
            message = await asyncio.wait_for(ws.recv(), timeout=1.0)
            print("ws message:", message[:300])
        except Exception:
            pass


def cmd_ws(args) -> int:
    before = _motif_counts()
    print("before melody/rhythm note_count:", before)
    asyncio.run(_ws_note_test())
    time.sleep(0.6)
    after = _motif_counts()
    print("after  melody/rhythm note_count:", after)
    ok = after[0] > before[0]
    print("[verify] piano note_count +1:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def capture_window(title: str, out: Path, pid: int = 0) -> tuple[int, int]:
    """用 PrintWindow 抓取指定窗口（即使被其它窗口遮住也能拿到自身画面）。"""
    hwnd = find_window(title, pid=pid)
    if not hwnd:
        raise RuntimeError(f"window not found: {title} pid={pid}")
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]

    window_dc = user32.GetWindowDC(hwnd)
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    gdi32.SelectObject(memory_dc, bitmap)
    try:
        user32.PrintWindow(hwnd, memory_dc, 2)  # PW_RENDERFULLCONTENT
        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0)
        from PIL import Image

        image = Image.frombuffer("RGB", (width, height), buffer, "raw", "BGRX", 0, 1)
        out.parent.mkdir(parents=True, exist_ok=True)
        image.save(str(out))
        return image.width, image.height
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)


def cmd_screenshots(args) -> int:
    """用与 desktop_app 相同的 pywebview 窗口，按真实点击流程截 6 张图。"""
    import webview
    from webview.platforms import winforms

    winforms.BrowserView.is_dark_theme = lambda self: True

    width, height = (int(v) for v in args.size.lower().split("x"))
    title = "JazzAmbient"
    url = args.url or "http://127.0.0.1:5402/player?screen=onboarding&step=1"
    window = webview.create_window(
        title, url, width=width, height=height, min_size=(1024, 700),
        resizable=True, frameless=True, easy_drag=False,
        background_color="#0B0E12", text_select=False, confirm_close=False,
    )
    out_dir = Path(args.outdir) if args.outdir else SHOT_DIR
    prefix = f"{width}x{height}"

    # 截图前确保测试引擎在演奏，频谱才有内容
    try:
        from urllib.parse import urlsplit

        parts = urlsplit(url)
        post_json(f"{parts.scheme}://{parts.netloc}/api/rack/start", {})
    except Exception as exc:
        print("start engine:", exc, flush=True)

    def wait_js(code: str):
        try:
            window.evaluate_js(code)
        except Exception as exc:
            print("evaluate error:", exc, flush=True)

    def shot(name: str):
        time.sleep(0.55)
        path = out_dir / f"{prefix}-{name}.png"
        w, h = capture_window(title, path, pid=os.getpid())
        print(f"screenshot: {path} ({w}x{h})", flush=True)

    def worker():
        window.events.loaded.wait(25)
        time.sleep(0.7)
        try:
            from desktop_app import apply_window_round, set_window_size

            hwnd = find_window(title, pid=os.getpid())
            set_window_size(hwnd, width, height)
            apply_window_round()
            time.sleep(0.4)
        except Exception as exc:
            print("window adjust:", exc, flush=True)
        time.sleep(0.6)
        shot("01-onboarding-1")
        wait_js("document.querySelector('#onboardNext').click()")
        shot("02-onboarding-2")
        wait_js("document.querySelector('#onboardNext').click()")
        shot("03-onboarding-3")
        wait_js("document.querySelector('#onboardNext').click()")
        time.sleep(1.0)
        shot("04-home")
        wait_js("document.querySelector('#btnPlayMine').click()")
        time.sleep(0.6)
        wait_js("document.querySelector('.mode-row[data-mode=\"melody\"]').click()")
        shot("05-play")
        wait_js("document.querySelector('#playBack').click()")
        wait_js("document.querySelector('#playBack').click()")
        time.sleep(0.4)
        wait_js("document.querySelector('#btnSettings').click()")
        shot("06-settings")
        time.sleep(0.3)
        wait_js("document.querySelector('#settingsBack').click()")
        time.sleep(0.5)
        wait_js("document.body.classList.add('maximized')")
        hwnd = find_window(title, pid=os.getpid())
        if hwnd:
            ctypes.windll.user32.ShowWindow(wintypes.HWND(hwnd), 3)  # SW_MAXIMIZE
        time.sleep(1.2)
        shot("07-maximized")
        if hwnd:
            ctypes.windll.user32.ShowWindow(wintypes.HWND(hwnd), 9)  # SW_RESTORE
        time.sleep(0.3)
        try:
            window.destroy()
        except Exception:
            pass

    webview.start(worker, gui="edgechromium")
    return 0


def cmd_flow(args) -> int:
    """在真实 pywebview 窗口里跑三条主链路：播放/暂停、气氛切换、弹奏提交。"""
    import webview
    from webview.platforms import winforms

    winforms.BrowserView.is_dark_theme = lambda self: True
    title = "JazzAmbientFlow"
    base = args.base.rstrip("/")
    url = base + "/player?screen=now"
    window = webview.create_window(
        title, url, width=1280, height=800, min_size=(1024, 700),
        resizable=True, frameless=True, easy_drag=False,
        background_color="#0B0E12", text_select=False, confirm_close=False,
    )
    result = {"ok": False, "steps": []}

    def js(code):
        return window.evaluate_js(code)

    def status():
        return get_json(base + "/api/status")

    def motif():
        return get_json(base + "/api/motif/status")

    def worker():
        try:
            window.events.loaded.wait(25)
            time.sleep(1.5)
            initial = status()
            initial_running = bool((initial.get("deck") or {}).get("running", initial.get("running")))
            result["steps"].append({"step": "initial_running", "value": initial_running})

            js("document.querySelector('#btnPlay').click()")
            time.sleep(1.6)
            after_first = status()
            first_running = bool((after_first.get("deck") or {}).get("running", after_first.get("running")))
            result["steps"].append({"step": "after_first_click_running", "value": first_running})

            js("document.querySelector('#btnPlay').click()")
            time.sleep(1.6)
            after_second = status()
            second_running = bool((after_second.get("deck") or {}).get("running", after_second.get("running")))
            result["steps"].append({"step": "after_second_click_running", "value": second_running})

            js("document.querySelector('.mood-pill[data-mood=\"morning\"]').click()")
            time.sleep(1.0)
            after_mood = status()
            mood_sensor = str((after_mood.get("sensors") or {}).get("time_of_day") or "")
            result["steps"].append({"step": "atmosphere_morning_time_of_day", "value": mood_sensor})

            js("document.querySelector('#btnPlayMine').click()")
            time.sleep(0.6)
            js("document.querySelector('.mode-row[data-mode=\"melody\"]').click()")
            time.sleep(0.8)
            js("document.body.dispatchEvent(new KeyboardEvent('keydown',{code:'KeyQ',key:'q',bubbles:true}))")
            time.sleep(0.25)
            keyboard_active = bool(js("document.querySelector('.key-white[data-note=\"60\"]').classList.contains('active')"))
            js("document.body.dispatchEvent(new KeyboardEvent('keyup',{code:'KeyQ',key:'q',bubbles:true}))")
            result["steps"].append({"step": "qwerty_key_active", "value": keyboard_active})
            time.sleep(0.4)
            js("""
              (() => {
                const key = document.querySelector('.key-white[data-note="60"]');
                const down = new PointerEvent('pointerdown', {bubbles:true, pointerId:1, buttons:1});
                const up = new PointerEvent('pointerup', {bubbles:true, pointerId:1});
                key.dispatchEvent(down); setTimeout(() => key.dispatchEvent(up), 220);
              })()
            """)
            time.sleep(1.2)
            motif_data = motif()
            melody_notes = int((motif_data.get("melody") or {}).get("notes") or 0)
            result["steps"].append({"step": "melody_notes_after_key", "value": melody_notes})

            js("document.querySelector('#btnSubmit').click()")
            time.sleep(0.8)
            preparing = bool(js("document.querySelector('#preparing').classList.contains('show')"))
            result["steps"].append({"step": "preparing_visible", "value": preparing})
            time.sleep(6.5)
            active = js("document.querySelector('.screen.active').dataset.screen")
            result["steps"].append({"step": "screen_after_commit", "value": active})

            checks = {
                "play_toggle": first_running != initial_running and second_running == initial_running,
                "atmosphere": mood_sensor == "morning",
                "melody": melody_notes > 0,
                "keyboard": keyboard_active,
                "commit_flow": preparing and active == "now",
            }
            result["checks"] = checks
            result["ok"] = all(checks.values())
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                window.destroy()
            except Exception:
                pass

    webview.start(worker, gui="edgechromium")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def cmd_window(args) -> int:
    hwnd = find_window()
    if not hwnd:
        print("JazzAmbient window not found")
        return 1
    left, top, right, bottom = window_rect(hwnd)
    print(json.dumps({"hwnd": hwnd, "title": TITLE, "left": left, "top": top,
                      "right": right, "bottom": bottom,
                      "width": right - left, "height": bottom - top}, ensure_ascii=False))
    return 0


def cmd_screenshot(args) -> int:
    hwnd = find_window()
    if not hwnd:
        print("JazzAmbient window not found")
        return 1
    user32 = ctypes.windll.user32
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.8)
    left, top, right, bottom = window_rect(hwnd)
    try:
        from PIL import ImageGrab
    except Exception as exc:
        print("Pillow 不可用:", exc)
        return 2
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    out = Path(args.out) if args.out else SHOT_DIR / f"jazzambient-{right - left}x{bottom - top}.png"
    image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    image.save(str(out))
    print(f"screenshot: {out} ({image.width}x{image.height})")
    return 0


def _working_set(pid: int) -> int | None:
    if os.name != "nt":
        return None

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    PROCESS_QUERY_INFORMATION = 0x0400
    PROCESS_VM_READ = 0x0010
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
    if not handle:
        return None
    try:
        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return None
        return int(counters.WorkingSetSize)
    finally:
        kernel32.CloseHandle(handle)


def cmd_memory(args) -> int:
    pid = args.pid
    samples = []
    deadline = time.time() + args.seconds
    print(f"[verify] sampling pid={pid} every 5s for {args.seconds}s", flush=True)
    while time.time() <= deadline:
        value = _working_set(pid)
        if value is None:
            print("[verify] process gone")
            return 1
        samples.append((time.time(), value))
        print(f"  t={len(samples) * 5:>3}s  working_set={value / 1024 / 1024:.1f} MB", flush=True)
        time.sleep(5)
    baseline = samples[2][1] if len(samples) > 2 else samples[0][1]
    peak = max(value for _, value in samples)
    growth = (peak - baseline) / 1024 / 1024
    print(f"[verify] baseline={baseline / 1024 / 1024:.1f} MB peak={peak / 1024 / 1024:.1f} MB growth={growth:.1f} MB")
    ok = growth <= 50
    print("[verify] memory growth <= 50MB:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="JazzAmbient player GUI verifier")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("gateway")
    p.add_argument("--port", type=int, default=5402)
    p.set_defaults(func=cmd_gateway)

    p = sub.add_parser("api")
    p.set_defaults(func=cmd_api)

    p = sub.add_parser("ws")
    p.set_defaults(func=cmd_ws)

    p = sub.add_parser("window")
    p.set_defaults(func=cmd_window)

    p = sub.add_parser("screenshots")
    p.add_argument("--url", default=None)
    p.add_argument("--outdir", default=None)
    p.add_argument("--size", default="1280x800")
    p.set_defaults(func=cmd_screenshots)

    p = sub.add_parser("flow")
    p.add_argument("--base", default="http://127.0.0.1:5411")
    p.set_defaults(func=cmd_flow)

    p = sub.add_parser("screenshot")
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_screenshot)

    p = sub.add_parser("memory")
    p.add_argument("--pid", type=int, required=True)
    p.add_argument("--seconds", type=int, default=300)
    p.set_defaults(func=cmd_memory)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
