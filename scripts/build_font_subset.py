# -*- coding: utf-8 -*-
"""生成 MiSans 网页字体子集（只含发布页用到的字符）。"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"F:\Audio\jazzamb-v3")
HTML = ROOT / "docs" / "index.html"
OUT = ROOT / "docs" / "assets" / "fonts"
OUT.mkdir(parents=True, exist_ok=True)

text = HTML.read_text(encoding="utf-8")
chars = sorted(set(text))
# 加常用 ASCII 与标点，防止遗漏
extra = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ .,:;!?()[]{}<>/\\|-—_+=*&%$#@'\"，。、；：？！“”‘’（）《》【】…·"
all_chars = "".join(sorted(set("".join(chars) + extra)))
text_file = OUT / "_chars.txt"
text_file.write_text(all_chars, encoding="utf-8")
print(f"字符集: {len(all_chars)} 个")

FONTS = [
    (r"C:\Windows\Fonts\MiSans-Light.otf", "MiSans-Light.woff2", 300),
    (r"C:\Users\ABE9\AppData\Local\Microsoft\Windows\Fonts\MiSans-Medium.otf", "MiSans-Medium.woff2", 500),
    (r"C:\Users\ABE9\AppData\Local\Microsoft\Windows\Fonts\MiSans-Demibold.otf", "MiSans-Demibold.woff2", 600),
]
for src, name, weight in FONTS:
    s = Path(src)
    if not s.exists():
        print(f"  缺失: {src}")
        continue
    dst = OUT / name
    cmd = [
        sys.executable, "-m", "fontTools.subset", str(s),
        f"--text-file={text_file}",
        f"--output-file={dst}",
        "--flavor=woff2",
        "--layout-features=*",
        "--no-hinting",
        "--desubroutinize",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"  失败 {name}: {r.stderr[-300:]}")
    else:
        print(f"  {name}  {dst.stat().st_size/1024:.1f} KB  (weight {weight})")

text_file.unlink(missing_ok=True)
