# -*- coding: utf-8 -*-
"""pywebview 冒烟 F：dark patch + closing/loaded 事件，复现 desktop_app。"""
import threading
import time
import webview
from webview.platforms import winforms

winforms.BrowserView.is_dark_theme = lambda self: True


class Api:
    def __init__(self):
        self.window = None

    def minimize(self):
        self.window.minimize()
        return True


def main():
    api = Api()
    window = webview.create_window(
        "JazzAmbientSmokeF",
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
        try:
            ok = bool(window.create_confirmation_dialog("关闭", "关闭后乐队将停止演奏，确定关闭吗？"))
        except Exception:
            ok = True
        if ok:
            closing["confirmed"] = True
        return ok

    def after_shown():
        print("loaded", flush=True)

    window.events.closing += on_closing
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
