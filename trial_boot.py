# -*- coding: utf-8 -*-
"""Juke 体验版启动器（PyInstaller 打包入口）。

与完整版的区别
--------------
* 生成后端固定为 ``rag``（纯规则，不需要 446MB Transformer 权重），
  启动从 ~19s 降到 ~2s，安装包从 ~487MB 降到 ~80MB；
* 所有可写数据放到 ``%LOCALAPPDATA%\\Juke\\data``，安装目录只读也能跑；
* 内置 serve + motif_server，两个线程起在同一进程里，关窗即全停。

命令行
------
    Juke.exe                  # 正常启动（窗口）
    Juke.exe --selftest       # 无窗口自检：起服务 → /api/health → 打印 OK → 退出
    Juke.exe --no-audio       # 无声卡环境（CI/远程桌面）
"""
from __future__ import annotations

import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

APP_TITLE = "Juke"
WEB_PORT = 5400
MOTIF_PORT = 5401


def resource_base() -> Path:
    """打包后资源在 _MEIPASS；开发时就是项目根。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


BASE = resource_base()
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Juke" / "data"


_LOG_HANDLE = None


def init_log() -> None:
    """windowed 模式没有控制台：把 stdout/stderr 落到 %LOCALAPPDATA%\\Juke\\juke.log。"""
    global _LOG_HANDLE
    if _LOG_HANDLE is not None:
        return
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        path = DATA_DIR / "juke.log"
        _LOG_HANDLE = open(path, "a", encoding="utf-8", buffering=1)
        sys.stdout = _LOG_HANDLE
        sys.stderr = _LOG_HANDLE
        print(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} Juke {sys.argv} =====", flush=True)
    except Exception:
        pass


def configure_env() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "stems").mkdir(exist_ok=True)
    (DATA_DIR / "cache").mkdir(exist_ok=True)

    os.environ.setdefault("JAZZAMB_BACKEND", "rag")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

    fluidsynth = BASE / "tools" / "fluidsynth" / "bin" / "fluidsynth.exe"
    soundfont = BASE / "soundfonts" / "GeneralUser-GS.sf2"
    if fluidsynth.exists():
        os.environ["FLUIDSYNTH_EXE"] = str(fluidsynth)
    if soundfont.exists():
        os.environ["JAZZAMB_SOUNDFONT"] = str(soundfont)

    os.environ["JAZZAMB_STEM_DIR"] = str(DATA_DIR / "stems")
    os.environ.setdefault("JAZZAMB_STEM_CACHE_DIR", str(DATA_DIR / "cache"))
    os.environ.setdefault("JAZZAMB_MOTIF_FILE", str(DATA_DIR / "current.json"))
    os.environ.setdefault("JAZZAMB_STATE_FILE", str(DATA_DIR / "state.json"))

    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))


def wait_health(url: str, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.35)
    return False


def start_services(no_audio: bool = False) -> None:
    def _serve() -> None:
        import serve  # noqa: WPS433
        argv = ["serve.py"]
        if no_audio:
            argv.append("--no-audio")
        sys.argv = argv
        try:
            serve.main()
        except SystemExit:
            pass
        except Exception as exc:  # pragma: no cover - 仅日志
            print(f"[trial] serve 退出: {type(exc).__name__}: {exc}", flush=True)

    def _motif() -> None:
        import motif_server  # noqa: WPS433
        sys.argv = ["motif_server.py"]
        try:
            motif_server.main()
        except SystemExit:
            pass
        except Exception as exc:  # pragma: no cover
            print(f"[trial] motif 退出: {type(exc).__name__}: {exc}", flush=True)

    threading.Thread(target=_serve, name="trial-serve", daemon=True).start()
    time.sleep(0.6)
    threading.Thread(target=_motif, name="trial-motif", daemon=True).start()


def selftest() -> int:
    configure_env()
    print(f"[trial] 资源目录: {BASE}")
    print(f"[trial] 数据目录: {DATA_DIR}")
    print(f"[trial] 后端: {os.environ.get('JAZZAMB_BACKEND')}")
    start_services(no_audio=True)
    ok = wait_health(f"http://127.0.0.1:{WEB_PORT}/api/health", timeout=90)
    if not ok:
        print("[trial] SELFTEST FAIL: /api/health 超时")
        return 1
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{WEB_PORT}/api/status", timeout=3) as r:
            print("[trial] /api/status OK")
    except Exception as exc:
        print(f"[trial] /api/status 失败: {exc}")
        return 1
    print("[trial] SELFTEST PASS")
    return 0


class WinApi:
    """暴露给页面标题栏的三个窗口按钮。"""

    def __init__(self) -> None:
        self.window = None

    def minimize(self) -> None:
        if self.window:
            self.window.minimize()

    def toggle_max(self) -> None:
        if not self.window:
            return
        try:
            if self.window.maximized:
                self.window.restore()
            else:
                self.window.maximize()
        except Exception:
            pass

    def close(self) -> None:
        if self.window:
            self.window.destroy()


def run_window() -> int:
    import webview  # noqa: WPS433

    api = WinApi()
    window = webview.create_window(
        APP_TITLE,
        url=f"http://127.0.0.1:{WEB_PORT}/player",
        width=1280,
        height=800,
        min_size=(1024, 700),
        frameless=True,
        easy_drag=False,
        background_color="#0B0E12",
        resizable=True,
    )
    api.window = window
    window.expose(api.minimize, api.toggle_max, api.close)
    webview.start()
    return 0


def main() -> int:
    if getattr(sys, "frozen", False):
        init_log()
    if "--selftest" in sys.argv:
        return selftest()

    configure_env()
    no_audio = "--no-audio" in sys.argv
    start_services(no_audio=no_audio)
    print("[trial] 等待引擎就绪…", flush=True)
    if not wait_health(f"http://127.0.0.1:{WEB_PORT}/api/health", timeout=90):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, "引擎启动超时，请重试。", APP_TITLE, 0x10)
        except Exception:
            pass
        return 2
    print("[trial] 引擎就绪，打开窗口", flush=True)
    return run_window()


if __name__ == "__main__":
    raise SystemExit(main())
