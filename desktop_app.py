# -*- coding: utf-8 -*-
"""JazzAmbient 桌面应用启动器（pywebview）。

职责
----
1. 启动前探测 5400（serve.py / Flask + 引擎）与 5401（motif_server.py / 手机 MIDI）。
   缺哪个就由本进程拉起哪个，并等待健康检查通过；**已在运行的进程绝不处理**。
2. 用 pywebview 打开 1280×800（最小 1024×700）的 JazzAmbient 窗口，加载 /player。
3. 关闭窗口时确认「关闭后乐队将停止演奏」，只停止本进程拉起的服务。
4. 单实例：命名互斥体 + 聚焦已有窗口。
5. 兼容旧 serve 进程：若 5400 已在运行但尚未加载 /player 路由（老进程不会热加载），
   自动启动一个只读网关（默认 5402）转发 /api 到 5400 并提供最新 player.html，
   这样不重启用户的服务也能打开播放器。

用法
----
    python desktop_app.py                 # 起服务（如缺）+ 开窗口
    python desktop_app.py --dev           # 不起服务，只开窗口指向已有 5400
    python desktop_app.py --dev --url http://127.0.0.1:5402/player
    python desktop_app.py --size 1024x700 # 验收用：指定窗口尺寸

注意：本文件不会修改/停止任何不是自己启动的服务进程。
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parent
PY = sys.executable
APP_TITLE = "JazzAmbient"
WEB_PORT = 5400
MOTIF_PORT = 5401
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 800
MIN_WIDTH = 1024
MIN_HEIGHT = 700
MUTEX_NAME = r"Local\JazzAmbientDesktopApp"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

LOG_DIR = ROOT / "data" / "desktop"


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def http_ok(url: str, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return 200 <= int(response.status) < 400
    except Exception:
        return False


def http_status(url: str, timeout: float = 1.5) -> Optional[int]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except Exception:
        return None


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def message_box(text: str, title: str = APP_TITLE, flags: int = 0x40) -> None:
    """Windows 原生消息框；非 Windows 退回 stderr。"""
    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(None, text, title, flags)
            return
        except Exception:
            pass
    print(f"[desktop] {title}: {text}", file=sys.stderr)


# --------------------------------------------------------------------------- #
# 服务管理：只管理自己 Popen 出来的进程
# --------------------------------------------------------------------------- #
class ServiceManager:
    def __init__(self) -> None:
        self.procs: List[tuple[str, subprocess.Popen]] = []
        LOG_DIR.mkdir(parents=True, exist_ok=True)

    def _start(self, name: str, script: str) -> subprocess.Popen:
        log_path = LOG_DIR / f"{name}.log"
        log_file = open(log_path, "ab", buffering=0)
        print(f"[desktop] 启动 {name}: {PY} {script}（日志 {log_path}）")
        proc = subprocess.Popen(
            [PY, str(ROOT / script)],
            cwd=str(ROOT),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
        self.procs.append((name, proc))
        return proc

    def _wait_health(self, name: str, url: str, proc: Optional[subprocess.Popen], timeout: float) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if http_ok(url):
                print(f"[desktop] {name} 健康检查通过")
                return
            if proc is not None and proc.poll() is not None:
                raise RuntimeError(f"{name} 启动后退出（exit={proc.returncode}），详见 {LOG_DIR / (name + '.log')}")
            time.sleep(0.5)
        raise RuntimeError(f"{name} 健康检查超时：{url}")

    def ensure_services(self) -> None:
        """确保 5400 / 5401 可用；只拉起缺失的服务。"""
        # --- 5400 WebUI / 引擎 ---
        if http_ok(f"http://127.0.0.1:{WEB_PORT}/api/health"):
            print("[desktop] 5400 已在运行（外部进程，保持不动）")
        elif port_open(WEB_PORT):
            print("[desktop] 5400 端口被占用但健康检查未通过，等待外部进程就绪…")
            self._wait_health("serve", f"http://127.0.0.1:{WEB_PORT}/api/health", None, timeout=90)
        else:
            proc = self._start("serve", "serve.py")
            self._wait_health("serve", f"http://127.0.0.1:{WEB_PORT}/api/health", proc, timeout=240)

        # --- 5401 MIDI ---
        if http_ok(f"http://127.0.0.1:{MOTIF_PORT}/health"):
            print("[desktop] 5401 已在运行（外部进程，保持不动）")
        elif port_open(MOTIF_PORT):
            print("[desktop] 5401 端口被占用但健康检查未通过，等待外部进程就绪…")
            self._wait_health("motif", f"http://127.0.0.1:{MOTIF_PORT}/health", None, timeout=30)
        else:
            proc = self._start("motif", "motif_server.py")
            self._wait_health("motif", f"http://127.0.0.1:{MOTIF_PORT}/health", proc, timeout=30)

    def stop_owned(self) -> None:
        """只停止本进程拉起的服务，逐个 taskkill 进程树。"""
        for name, proc in self.procs:
            if proc.poll() is not None:
                continue
            print(f"[desktop] 停止 {name} (pid={proc.pid})")
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True,
                    creationflags=CREATE_NO_WINDOW,
                    timeout=10,
                )
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
        self.procs.clear()


# --------------------------------------------------------------------------- #
# 播放器网关：兼容「5400 已在运行但还没有 /player 路由」的旧进程
# --------------------------------------------------------------------------- #
class PlayerGateway:
    """极简反向代理：/player 返回最新的 player.html，其余路径转发到 5400。"""

    def __init__(self, web_port: int = WEB_PORT, start_port: int = 5402) -> None:
        self.web_port = web_port
        self.start_port = start_port
        self.server: Optional[ThreadingHTTPServer] = None
        self.thread: Optional[threading.Thread] = None
        self.port: Optional[int] = None

    def start(self) -> str:
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):  # 静默
                pass

            def _serve_player(self) -> None:
                path = ROOT / "web" / "templates" / "player.html"
                try:
                    html = path.read_text(encoding="utf-8")
                    # 轻量展开 Jinja include（网关不是 Flask 环境）
                    def _include(match: "re.Match[str]") -> str:
                        name = match.group(1)
                        return (path.parent / name).read_text(encoding="utf-8")

                    html = re.sub(r'{%\s*include\s+"([^"]+)"\s*%}', _include, html)
                    body = html.encode("utf-8")
                except Exception as exc:
                    self.send_error(500, f"player.html 读取失败: {exc}")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _proxy(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else None
                url = f"http://127.0.0.1:{gateway.web_port}{self.path}"
                headers = {
                    key: value
                    for key, value in self.headers.items()
                    if key.lower() not in ("host", "content-length", "connection")
                }
                request = urllib.request.Request(url, data=body, headers=headers, method=self.command)
                try:
                    with urllib.request.urlopen(request, timeout=20) as response:
                        payload = response.read()
                        status = int(response.status)
                        content_type = response.headers.get("Content-Type", "application/json; charset=utf-8")
                except urllib.error.HTTPError as exc:
                    payload = exc.read()
                    status = int(exc.code)
                    content_type = exc.headers.get("Content-Type", "application/json; charset=utf-8")
                except Exception as exc:
                    payload = json.dumps({"ok": False, "error": f"gateway: {type(exc).__name__}: {exc}"}, ensure_ascii=False).encode("utf-8")
                    status = 502
                    content_type = "application/json; charset=utf-8"
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(payload)

            def do_GET(self):
                if self.path.split("?")[0] in ("/player", "/player/"):
                    self._serve_player()
                else:
                    self._proxy()

            def do_POST(self):
                self._proxy()

            def do_PUT(self):
                self._proxy()

            def do_DELETE(self):
                self._proxy()

            def do_OPTIONS(self):
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "*")
                self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,DELETE,OPTIONS")
                self.send_header("Content-Length", "0")
                self.end_headers()

        last_error: Optional[Exception] = None
        for port in range(self.start_port, self.start_port + 29):
            try:
                server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
                server.daemon_threads = True
                self.server = server
                self.port = port
                self.thread = threading.Thread(target=server.serve_forever, name="player-gateway", daemon=True)
                self.thread.start()
                print(f"[desktop] 兼容网关已启动: http://127.0.0.1:{port}/player -> 5400")
                return f"http://127.0.0.1:{port}/player"
            except OSError as exc:
                last_error = exc
                continue
        raise RuntimeError(f"找不到可用网关端口: {last_error}")

    def stop(self) -> None:
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None


def resolve_player_url(web_port: int = WEB_PORT) -> tuple[str, Optional[PlayerGateway]]:
    """返回 (播放器 URL, 可能启动的网关)。老进程没有 /player 时自动起网关。"""
    base = f"http://127.0.0.1:{web_port}"
    status = http_status(base + "/player", timeout=2.0)
    if status == 200:
        return base + "/player", None
    gateway = PlayerGateway(web_port)
    return gateway.start(), gateway


# --------------------------------------------------------------------------- #
# 单实例 / 聚焦
# --------------------------------------------------------------------------- #
def acquire_single_instance() -> tuple[object, bool]:
    if os.name != "nt":
        return None, True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    error = ctypes.get_last_error()
    return handle, error != 183  # ERROR_ALREADY_EXISTS


def focus_existing_window() -> bool:
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, APP_TITLE)
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, 9)       # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# 深色标题栏
# --------------------------------------------------------------------------- #
def apply_dark_titlebar(window) -> None:
    """用 DWM 把原生标题栏切成深色。

    注意：只通过 Win32 FindWindowW 取 HWND，不碰 window.native —— pywebview 的
    events.shown 在后台线程触发，跨线程访问 pythonnet 的 WinForms 句柄会卡死消息循环。
    """
    if os.name != "nt":
        return
    hwnd = 0
    try:
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = ctypes.c_void_p
        hwnd = int(user32.FindWindowW(None, APP_TITLE) or 0)
    except Exception:
        hwnd = 0
    if not hwnd:
        return
    try:
        value = ctypes.c_int(1)
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20（旧系统用 19）
        for attribute in (20, 19):
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# pywebview 入口
# --------------------------------------------------------------------------- #
class DesktopApi:
    """暴露给前端的极小 API（最小化 / 工程师模式）。

    注意：js_api 实例不要持有 pywebview Window —— pywebview 会把公开成员
    序列化给 JS，Window.native 上 pythonnet 的属性递归会卡死主线程。
    当前窗口放在模块级变量里。
    """

    def minimize(self) -> bool:
        try:
            if _ACTIVE_WINDOW is not None:
                _ACTIVE_WINDOW.minimize()
            return True
        except Exception:
            return False

    def toggle_max(self) -> dict:
        """最大化 / 还原，并把状态同步到页面（最大化时去掉 12px 圆角）。"""
        try:
            hwnd = _find_main_hwnd()
            if not hwnd or _ACTIVE_WINDOW is None:
                return {"maximized": False}
            user32 = ctypes.windll.user32
            is_max = bool(user32.IsZoomed(wintypes.HWND(hwnd)))
            # 用 Win32 ShowWindow 而不是 pywebview.maximize()：无边框窗口下前者
            # 能可靠触发 WebView2 的 WM_SIZE，让页面跟着铺满屏幕。
            if is_max:
                user32.ShowWindow(wintypes.HWND(hwnd), 9)   # SW_RESTORE
            else:
                user32.ShowWindow(wintypes.HWND(hwnd), 3)   # SW_MAXIMIZE
            maximized = not is_max
            time.sleep(0.12)
            apply_window_round()
            try:
                _ACTIVE_WINDOW.evaluate_js(
                    "document.body.classList.toggle('maximized', %s)" % ("true" if maximized else "false")
                )
            except Exception:
                pass
            return {"maximized": maximized}
        except Exception:
            return {"maximized": False}

    def close(self) -> bool:
        """走正常 FormClosing 流程（含关闭确认）。"""
        try:
            hwnd = _find_main_hwnd()
            if hwnd:
                ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)
                return True
        except Exception:
            pass
        return False

    def open_debug(self) -> bool:
        """工程师模式：在系统浏览器新窗口打开旧调试台。"""
        try:
            import webbrowser

            webbrowser.open_new(f"http://127.0.0.1:{WEB_PORT}/")
            return True
        except Exception:
            return False


# 模块级：当前窗口（不挂到 js_api 实例上，避免 pythonnet 递归）
_ACTIVE_WINDOW = None


def _find_main_hwnd() -> int:
    if os.name != "nt":
        return 0
    try:
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = wintypes.HWND
        return int(user32.FindWindowW(None, APP_TITLE) or 0)
    except Exception:
        return 0


def set_window_size(hwnd: int, width: int, height: int) -> None:
    if os.name != "nt" or not hwnd:
        return
    try:
        ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd), None, 0, 0, int(width), int(height), 0x0002 | 0x0004
        )
    except Exception:
        pass


def apply_window_round(radius: int = 24) -> None:
    """用 GDI 区域给无边框窗口裁 12px 视觉圆角（最大化时取消）。"""
    if os.name != "nt":
        return
    hwnd = _find_main_hwnd()
    if not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        if user32.IsZoomed(wintypes.HWND(hwnd)):
            user32.SetWindowRgn(wintypes.HWND(hwnd), None, True)
            return
        rect = wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width <= 0 or height <= 0:
            return
        gdi32.CreateRoundRectRgn.restype = ctypes.c_void_p
        region = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius, radius)
        if region:
            user32.SetWindowRgn(wintypes.HWND(hwnd), region, True)
    except Exception:
        pass


def run_window(url: str, width: int, height: int, manager: ServiceManager,
               gateway: Optional[PlayerGateway], debug: bool = False) -> int:
    import webview  # 延迟导入，--help 时不依赖 GUI

    # 让 pywebview 在创建窗口的主线程里直接采用深色标题栏。
    # 不在 events.shown 的后台线程里调 DWM —— 那会和 WinForms 消息循环互相等待。
    try:
        from webview.platforms import winforms as _winforms

        _winforms.BrowserView.is_dark_theme = lambda self: True
    except Exception:
        pass

    api = DesktopApi()
    window = webview.create_window(
        APP_TITLE,
        url,
        width=width,
        height=height,
        min_size=(MIN_WIDTH, MIN_HEIGHT),
        resizable=True,
        frameless=True,
        easy_drag=False,
        background_color="#0B0E12",
        js_api=api,
        text_select=False,
        confirm_close=False,
    )
    global _ACTIVE_WINDOW
    _ACTIVE_WINDOW = window

    closing = {"confirmed": False}

    def on_closing() -> bool:
        if closing["confirmed"]:
            return True
        if manager.procs:
            text = "关闭后乐队将停止演奏，确定关闭吗？"
        else:
            text = "关闭后乐队将继续演奏（服务由现有进程托管）。确定关闭窗口吗？"
        try:
            ok = bool(window.create_confirmation_dialog("关闭 JazzAmbient", text))
        except Exception:
            ok = True
        if ok:
            closing["confirmed"] = True
        return ok

    def after_shown() -> None:
        # pywebview 无边框窗口会比配置值略小，这里按设计尺寸校正一次。
        set_window_size(_find_main_hwnd(), width, height)
        time.sleep(0.05)
        apply_window_round()

    def after_resized() -> None:
        apply_window_round()

    window.events.closing += on_closing
    window.events.shown += after_shown
    window.events.resized += after_resized

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        webview.start(
            gui="edgechromium",
            debug=debug,
            private_mode=False,
            storage_path=str(LOG_DIR / "webview"),
        )
        return 0
    finally:
        # 无论正常关闭还是异常退出，都只清理由本进程拉起的服务
        manager.stop_owned()
        if gateway is not None:
            gateway.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="JazzAmbient 桌面应用")
    parser.add_argument("--dev", action="store_true", help="不启动服务，只打开窗口连接已有 5400")
    parser.add_argument("--url", default=None, help="调试用：覆盖播放器地址")
    parser.add_argument("--size", default=f"{DEFAULT_WIDTH}x{DEFAULT_HEIGHT}", help="窗口尺寸，如 1280x800")
    parser.add_argument("--debug", action="store_true", help="pywebview 调试模式")
    args = parser.parse_args()

    try:
        width_text, height_text = args.size.lower().split("x")
        width = max(MIN_WIDTH, int(width_text))
        height = max(MIN_HEIGHT, int(height_text))
    except Exception:
        width, height = DEFAULT_WIDTH, DEFAULT_HEIGHT

    mutex, is_first = acquire_single_instance()
    if not is_first:
        if not focus_existing_window():
            message_box("JazzAmbient 已经在运行。", "JazzAmbient")
        return 0

    if args.url:
        url = args.url
        gateway = None
    elif args.dev:
        if not http_ok(f"http://127.0.0.1:{WEB_PORT}/api/health"):
            message_box(
                "5400 服务未运行。\n\n请先运行 serve.py，或直接执行 python desktop_app.py（非 --dev 模式会自动拉起服务）。",
                "JazzAmbient",
                0x10,
            )
            return 2
        url, gateway = resolve_player_url(WEB_PORT)
    else:
        manager = ServiceManager()
        try:
            manager.ensure_services()
        except Exception as exc:
            message_box(f"服务启动失败：\n{exc}", "JazzAmbient", 0x10)
            manager.stop_owned()
            return 3
        url, gateway = resolve_player_url(WEB_PORT)
        print(f"[desktop] 打开窗口: {url} ({width}x{height})")
        return run_window(url, width, height, manager, gateway, debug=args.debug)

    manager = ServiceManager()
    print(f"[desktop] 打开窗口: {url} ({width}x{height})")
    return run_window(url, width, height, manager, gateway, debug=args.debug)


if __name__ == "__main__":
    raise SystemExit(main())
