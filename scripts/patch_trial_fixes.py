# -*- coding: utf-8 -*-
"""体验版修正：motif_server 支持 JAZZAMB_MOTIF_FILE；trial_boot 写日志。"""
import io

# 1) motif_server 尊重环境变量
p1 = r"F:\Audio\jazzamb-v3\motif_server.py"
s = io.open(p1, encoding="utf-8").read()
old = 'DEFAULT_MOTIF_FILE = ROOT / "data" / "motifs" / "current.json"'
new = ('DEFAULT_MOTIF_FILE = Path(os.environ.get(\n'
       '    "JAZZAMB_MOTIF_FILE",\n'
       '    str(ROOT / "data" / "motifs" / "current.json"),\n'
       '))')
assert old in s, "DEFAULT_MOTIF_FILE"
s = s.replace(old, new, 1)
io.open(p1, "w", encoding="utf-8", newline="\n").write(s)

# 2) trial_boot：日志落盘（windowed 模式没有控制台）
p2 = r"F:\Audio\jazzamb-v3\trial_boot.py"
t = io.open(p2, encoding="utf-8").read()
old2 = '''def configure_env() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)'''
new2 = '''_LOG_HANDLE = None


def init_log() -> None:
    """windowed 模式没有控制台：把 stdout/stderr 落到 %LOCALAPPDATA%\\\\Juke\\\\juke.log。"""
    global _LOG_HANDLE
    if _LOG_HANDLE is not None:
        return
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        path = DATA_DIR / "juke.log"
        _LOG_HANDLE = open(path, "a", encoding="utf-8", buffering=1)
        sys.stdout = _LOG_HANDLE
        sys.stderr = _LOG_HANDLE
        print(f"\\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} Juke {sys.argv} =====", flush=True)
    except Exception:
        pass


def configure_env() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)'''
assert old2 in t, "configure_env"
t = t.replace(old2, new2, 1)

old3 = '''def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()'''
new3 = '''def main() -> int:
    if getattr(sys, "frozen", False):
        init_log()
    if "--selftest" in sys.argv:
        return selftest()'''
assert old3 in t
t = t.replace(old3, new3, 1)
io.open(p2, "w", encoding="utf-8", newline="\n").write(t)
print("patched motif_server + trial_boot")
