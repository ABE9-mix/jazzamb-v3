# -*- coding: utf-8 -*-
"""pywebview 冒烟 E：monkeypatch is_dark_theme -> True，让 pywebview 主线程自己设深色标题栏。"""
import threading
import time
import webview
from webview.platforms import winforms

winforms.BrowserView.is_dark_theme = lambda self: True


class Api:
    def minimize(self):
        return True


def main():
    window = webview.create_window(
        "JazzAmbientSmokeE",
        "http://127.0.0.1:5402/player?screen=now",
        width=1280,
        height=800,
        min_size=(1024, 700),
        resizable=True,
        background_color="#0E1116",
        js_api=Api(),
        text_select=False,
        confirm_close=False,
    )

    def stop_later():
        time.sleep(10)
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
