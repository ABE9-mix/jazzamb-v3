# -*- coding: utf-8 -*-
"""pywebview 冒烟 D：事件同 desktop_app，但 DWM 不做任何事。"""
import threading
import time
import webview


class Api:
    def minimize(self):
        return True


def main():
    window = webview.create_window(
        "JazzAmbientSmokeD",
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
    closing = {"confirmed": False}

    def on_closing():
        if closing["confirmed"]:
            return True
        ok = bool(window.create_confirmation_dialog("关闭", "关闭后乐队将停止演奏，确定关闭吗？"))
        if ok:
            closing["confirmed"] = True
        return ok

    def after_shown():
        print("after_shown", flush=True)

    window.events.closing += on_closing
    window.events.shown += after_shown
    window.events.loaded += after_shown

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
