# -*- coding: utf-8 -*-
"""perfpage 专用静态服务：docs/ 正常静态文件；/perfpage-before.html 返回改前存档，便于同条件对比。

用法: python scripts/perfpage_server.py --port 5523 --docs F:\\Audio\\jazzamb-v3\\docs --before F:\\Audio\\jazzamb-v3\\data\\m3site\\perfpage-index-before.html
"""
import argparse
import functools
import http.server
import os
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=5523)
ap.add_argument("--docs", default=r"F:\Audio\jazzamb-v3\docs")
ap.add_argument("--before", default=r"F:\Audio\jazzamb-v3\data\m3site\perfpage-index-before.html")
args = ap.parse_args()
BEFORE = Path(args.before)


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] == "/perfpage-before.html":
            data = BEFORE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        return super().do_GET()

    def log_message(self, fmt, *a):
        pass


Handler.extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map)
Handler.extensions_map[".js"] = "application/javascript"
Handler.extensions_map[".webp"] = "image/webp"
Handler.extensions_map[".glb"] = "model/gltf-binary"
Handler.extensions_map[".woff2"] = "font/woff2"

os.chdir(args.docs)
http.server.ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
