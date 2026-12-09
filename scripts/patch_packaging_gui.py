# -*- coding: utf-8 -*-
"""让完整版安装包默认启动 GUI（desktop_app.py），并把新文件纳入 stage。"""
import io

# --- Install.ps1：cmd 默认启动 GUI ---
p1 = r"F:\Audio\jazzamb-v3\packaging\Install.ps1"
s = io.open(p1, encoding="utf-8").read()
old = '''      "if ""%~1""=="""" (",
      "    ""%PY%"" ""%ROOT%studio.py"" --anchor none",
      ") else (",
      "    ""%PY%"" ""%ROOT%serve.py"" %*",
      ")",'''
new = '''      "if ""%~1""=="""" (",
      "    ""%PY%"" ""%ROOT%desktop_app.py""",
      ") else (",
      "    ""%PY%"" ""%ROOT%serve.py"" %*",
      ")",'''
assert old in s, "cmdLines block not found"
s = s.replace(old, new, 1)

# 安装摘要里改成桌面应用说明
s = s.replace('Write-Host "  3. 浏览器打开 http://127.0.0.1:5400（默认端口）。"',
              'Write-Host "  3. 或直接运行 desktop_app.py 打开桌面播放器。"')
io.open(p1, "w", encoding="utf-8", newline="\n").write(s)

# --- Build.ps1：requiredFiles 增加 desktop_app.py / trial_boot.py ---
p2 = r"F:\Audio\jazzamb-v3\packaging\Build.ps1"
t = io.open(p2, encoding="utf-8").read()
old2 = '$requiredFiles = @("serve.py", "motif_server.py", "studio.py", "run.py")'
new2 = '$requiredFiles = @("serve.py", "motif_server.py", "studio.py", "run.py", "desktop_app.py", "trial_boot.py")'
assert old2 in t, "requiredFiles not found"
t = t.replace(old2, new2, 1)
io.open(p2, "w", encoding="utf-8", newline="\n").write(t)
print("packaging updated")
