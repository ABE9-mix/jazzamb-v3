# -*- coding: utf-8 -*-
"""pywebview 冒烟 B：与 desktop_app 相同参数 + js_api。"""
import threading
import time
import webview


class Api:
    def minimize(self):
        return True


def main():
    window = webview.create_window(
        "JazzAmbientSmokeB",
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
    webview.start(gui="edgechromium", debug=False)


if __name__ == "__main__":
    main()
