# -*- coding: utf-8 -*-
"""按行替换：Install.ps1 默认启动 GUI；Build.ps1 纳入新文件。"""
from pathlib import Path

# --- Install.ps1 ---
p1 = Path(r"F:\Audio\jazzamb-v3\packaging\Install.ps1")
lines = p1.read_text(encoding="utf-8").splitlines(keepends=True)
changed = 0
for i, ln in enumerate(lines):
    if "studio.py" in ln and "--anchor none" in ln:
        lines[i] = ln.replace("%ROOT%studio.py", "%ROOT%desktop_app.py").replace(" --anchor none", "")
        changed += 1
    if "浏览器打开 http://127.0.0.1:5400" in ln:
        lines[i] = ln.replace("浏览器打开 http://127.0.0.1:5400（默认端口）", "直接运行 desktop_app.py 打开桌面播放器")
        changed += 1
p1.write_text("".join(lines), encoding="utf-8", newline="\n")
print(f"Install.ps1 改动 {changed} 处")

# --- Build.ps1 ---
p2 = Path(r"F:\Audio\jazzamb-v3\packaging\Build.ps1")
txt = p2.read_text(encoding="utf-8")
old = '$requiredFiles = @("serve.py", "motif_server.py", "studio.py", "run.py")'
new = '$requiredFiles = @("serve.py", "motif_server.py", "studio.py", "run.py", "desktop_app.py", "trial_boot.py")'
if old in txt:
    txt = txt.replace(old, new, 1)
    p2.write_text(txt, encoding="utf-8", newline="\n")
    print("Build.ps1 requiredFiles 已更新")
else:
    print("Build.ps1 requiredFiles 未匹配")
