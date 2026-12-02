# -*- coding: utf-8 -*-
"""pywebview 冒烟 C：与 desktop_app 相同参数 + js_api + 事件。"""
import threading
import time
import ctypes
import webview


class Api:
    def __init__(self):
        self.window = None

    def minimize(self):
        try:
            self.window.minimize()
            return True
        except Exception:
            return False


def apply_dark(window):
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = wintypes.HWND
        hwnd = int(user32.FindWindowW(None, "JazzAmbientSmokeC") or 0)
        print("shown hwnd=", hwnd, flush=True)
        value = ctypes.c_int(1)
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        for attribute in (20, 19):
            result = dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), attribute, ctypes.byref(value), ctypes.sizeof(value))
            print("dwm", attribute, result, flush=True)
    except Exception as exc:
        print("dark error", exc, flush=True)


def main():
    api = Api()
    window = webview.create_window(
        "JazzAmbientSmokeC",
        "http://127.0.0.1:5402/player?screen=now",
        width=1280,
        height=800,
        min_size=(1024, 700),
        resizable=True,
        background_color="#0E1116",
        js_api=api,
        text_select=False,
        confirm_close=False,
    )
    api.window = window
    closing = {"confirmed": False}

    def on_closing():
        if closing["confirmed"]:
            return True
        print("closing asked", flush=True)
        try:
            ok = bool(window.create_confirmation_dialog("关闭", "关闭后乐队将停止演奏，确定关闭吗？"))
        except Exception as exc:
            print("dialog error", exc, flush=True)
            ok = True
        if ok:
            closing["confirmed"] = True
        return ok

    def after_shown():
        print("after_shown", flush=True)
        apply_dark(window)

    window.events.closing += on_closing
    window.events.shown += after_shown
    window.events.loaded += after_shown

    def stop_later():
        time.sleep(12)
        try:
            window.destroy()
        except Exception:
            pass

    threading.Thread(target=stop_later, daemon=True).start()
    print("start", flush=True)
    webview.start(gui="edgechromium", debug=False)
    print("done", flush=True)


if __name__ == "__main__":
    main()
