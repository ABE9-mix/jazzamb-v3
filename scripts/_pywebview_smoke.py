# -*- coding: utf-8 -*-
"""最小 pywebview 冒烟（临时脚本，不参与交付）。"""
import threading
import time
import webview


def main():
    window = webview.create_window("JazzAmbientSmoke", "http://127.0.0.1:5402/player?screen=now", width=800, height=600)

    def stop_later():
        time.sleep(8)
        try:
            window.destroy()
        except Exception:
            pass

    threading.Thread(target=stop_later, daemon=True).start()
    webview.start(gui="edgechromium")


if __name__ == "__main__":
    main()
