# -*- coding: utf-8 -*-
"""JazzAmbient 进程管家（studio.py）

解决的问题
----------
`serve.py`(5400) 与 `motif_server.py`(5401) 之前由工具代跑，用的是
``Start-Process``：子进程与调用它的 shell 脱钩，shell 退出后它们变成**孤儿**，
继续占着端口和声卡。没人管、也没法「一键停」。

本脚本把两个服务放进一个 **Windows Job Object**，并可选地绑定一个「锚点进程」
（默认自动识别 DSH / 终端）。锚点消失 → 管家退出 → Job 句柄关闭 →
系统自动杀掉 Job 内所有进程。这是内核级保证，连 `kill -9` 管家也杀得掉子进程。

用法
----
    python studio.py                    # 前台托管（Ctrl+C 全停）；自动锚定 DSH
    python studio.py --anchor none      # 不锚定（退出后服务继续跑，等同旧行为）
    python studio.py --anchor 1028      # 锚定到指定 PID
    python studio.py --status           # 看当前谁在跑
    python studio.py --stop             # 停掉所有 serve/motif 进程（含孤儿）
    python studio.py --restart          # 先停再起
    python studio.py --detach           # 起好就返回，服务独立存活（不进 Job）
"""
from __future__ import annotations

import argparse
import ctypes
import os
import signal
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent
PY = sys.executable
SERVICES = [
    ("serve", str(ROOT / "serve.py"), 5400),
    ("motif", str(ROOT / "motif_server.py"), 5401),
]
LOG_DIR = ROOT / "data" / "segments"

# --------------------------------------------------------------------------- #
# Windows Job Object：KILL_ON_JOB_CLOSE
# --------------------------------------------------------------------------- #
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JobObjectExtendedLimitInformation = 9


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _create_kill_on_close_job() -> Optional[int]:
    """建一个「最后一个句柄关闭就杀光成员」的 Job；失败返回 None（退回无 Job 模式）。"""
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        print(f"[studio] CreateJobObject 失败: {ctypes.get_last_error()}")
        return None
    info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(
        wintypes.HANDLE(job),
        _JobObjectExtendedLimitInformation,
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not ok:
        print(f"[studio] SetInformationJobObject 失败: {ctypes.get_last_error()}")
        kernel32.CloseHandle(wintypes.HANDLE(job))
        return None
    return job


def _assign_to_job(job: int, pid: int) -> bool:
    if os.name != "nt" or not job:
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # PROCESS_SET_QUOTA(0x0100) | PROCESS_TERMINATE(0x0001)
    handle = kernel32.OpenProcess(0x0100 | 0x0001, False, int(pid))
    if not handle:
        return False
    try:
        return bool(kernel32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(handle)))
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


# --------------------------------------------------------------------------- #
# 进程枚举（用 WMIC 替代，避免依赖 psutil）
# --------------------------------------------------------------------------- #
def list_services() -> List[dict]:
    """列出跑着的 serve / motif 进程。"""
    if os.name != "nt":
        return []
    cmd = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -match 'serve\\.py|motif_server' } | "
        "Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True, text=True, timeout=20,
        ).stdout.strip()
    except Exception:
        return []
    if not out:
        return []
    import json
    try:
        data = json.loads(out)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    rows = []
    for item in data:
        cl = str(item.get("CommandLine") or "")
        kind = "serve" if "serve.py" in cl else "motif"
        rows.append(dict(pid=int(item["ProcessId"]),
                         ppid=int(item.get("ParentProcessId") or 0),
                         kind=kind, cmdline=cl))
    return rows


def port_owner(port: int) -> Optional[int]:
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue).OwningProcess"],
            capture_output=True, text=True, timeout=15,
        ).stdout.strip()
        return int(out.splitlines()[0]) if out else None
    except Exception:
        return None


def _name_of(pid: int) -> Optional[str]:
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-Process -Id {pid} -ErrorAction SilentlyContinue).ProcessName"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
        return out.splitlines()[0] if out else None
    except Exception:
        return None


def _cmdline_of(pid: int) -> str:
    if os.name != "nt":
        return ""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
        return out
    except Exception:
        return ""


def find_dsh_anchor() -> Optional[int]:
    """沿父进程链往上找 DSH（node.exe 且命令行含 dsh）。找不到返回 None。"""
    if os.name != "nt":
        return None
    pid = os.getpid()
    for _ in range(12):
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"$p=Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\"; "
                 f"if($p){{ \"$($p.ParentProcessId)|$($p.Name)\" }}"],
                capture_output=True, text=True, timeout=10,
            ).stdout.strip()
            if not out:
                return None
            ppid, name = out.split("|", 1)
            ppid = int(ppid)
            if ppid <= 0:
                return None
            if name.lower() == "node.exe":
                cl = _cmdline_of(ppid)
                if "dsh" in cl.lower():
                    return ppid
            pid = ppid
        except Exception:
            return None
    return None


# --------------------------------------------------------------------------- #
# 启停
# --------------------------------------------------------------------------- #
def stop_all(quiet: bool = False) -> int:
    rows = list_services()
    if not rows:
        if not quiet:
            print("[studio] 没有在跑的 serve / motif 进程")
        return 0
    for r in rows:
        try:
            subprocess.run(["taskkill", "/PID", str(r["pid"]), "/F"],
                           capture_output=True, text=True, timeout=15)
            if not quiet:
                print(f"[studio] 已停止 {r['kind']} PID={r['pid']}")
        except Exception as exc:
            print(f"[studio] 停止 PID={r['pid']} 失败: {exc}")
    time.sleep(1.2)
    return len(rows)


def show_status() -> int:
    rows = list_services()
    print("[studio] 当前服务")
    if not rows:
        print("  （无）")
    for r in rows:
        ports = [p for _n, _c, p in SERVICES if port_owner(p) == r["pid"]]
        parent = _name_of(r["ppid"]) or "(已退出 → 孤儿进程)"
        print(f"  {r['kind']:<6} PID={r['pid']:<6} 端口={ports or '-'} "
              f"父进程={r['ppid']}({parent})")
    for name, _path, port in SERVICES:
        owner = port_owner(port)
        state = f"PID {owner}" if owner else "未监听"
        dupes = find_duplicates(name)
        warn = "" if len(dupes) <= 1 else f"  ⚠ 共 {len(dupes)} 个实例：{dupes}"
        print(f"  端口 {port} ({name}): {state}{warn}")
    return 0


def find_duplicates(kind: str) -> List[int]:
    """找出「同名服务的所有存活进程」，用于检测重复实例（端口只能看到一个）。"""
    mine = os.getpid()
    return [r["pid"] for r in list_services() if r["kind"] == kind and r["pid"] != mine]


def start_services(job: Optional[int], detach: bool, force: bool = False
                   ) -> List[subprocess.Popen]:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    procs: List[subprocess.Popen] = []
    for name, script, port in SERVICES:
        dupes = find_duplicates(name)
        owner = port_owner(port)
        # 重复实例检测：端口只有一个持有者，另一个会抢声卡（曾导致播放冻结）
        if len(dupes) > 1 or (dupes and not owner):
            print(f"[studio] ⚠ 检测到 {name} 有 {len(dupes)} 个实例在跑（端口持有者="
                  f"{owner or '无'}）：{dupes}")
            if not force:
                print(f"[studio]   已跳过启动。若确认是僵尸进程，运行："
                      f"python studio.py --stop 再启动")
                continue
            print("[studio]   --force：仍按要求启动新实例（可能与现有实例抢声卡）")
        if owner:
            print(f"[studio] {name} 已在运行（端口 {port} 被占用），跳过")
            continue
        log_path = LOG_DIR / f"studio_{name}.log"
        err_path = LOG_DIR / f"studio_{name}.err"
        log = open(log_path, "a", encoding="utf-8")
        err = open(err_path, "a", encoding="utf-8")
        creation = 0
        if detach and os.name == "nt":
            creation = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen([PY, script], cwd=str(ROOT),
                                stdout=log, stderr=err, creationflags=creation,
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        procs.append(proc)
        if job and not detach:
            ok = _assign_to_job(job, proc.pid)
            print(f"[studio] 启动 {name} PID={proc.pid} → Job {'已绑定' if ok else '绑定失败（无内核保护）'}")
        else:
            print(f"[studio] 启动 {name} PID={proc.pid}{'（detach，独立存活）' if detach else ''}")
    return procs


def _proc_alive(pid: int) -> bool:
    return _name_of(pid) is not None


def supervise(procs: List[subprocess.Popen], anchor: Optional[int]) -> int:
    if anchor:
        print(f"[studio] 锚定进程 PID={anchor}（它退出后自动停止全部服务）")
    else:
        print("[studio] 未锚定：Ctrl+C 停止；直接关掉窗口则服务继续留在后台")
    print("[studio] 前台托管中…… Ctrl+C 结束")
    try:
        while True:
            time.sleep(2.0)
            if anchor and not _proc_alive(anchor):
                print("[studio] 锚点进程已退出 → 停止全部服务")
                break
            if procs and all(p.poll() is not None for p in procs):
                print("[studio] 所有服务已自行退出")
                break
    except KeyboardInterrupt:
        print("\n[studio] 收到 Ctrl+C")
    finally:
        for p in procs:
            if p.poll() is None:
                try:
                    p.terminate()
                except Exception:
                    pass
        deadline = time.time() + 8
        while time.time() < deadline and any(p.poll() is None for p in procs):
            time.sleep(0.3)
        for p in procs:
            if p.poll() is None:
                try:
                    subprocess.run(["taskkill", "/PID", str(p.pid), "/F", "/T"],
                                   capture_output=True, timeout=10)
                except Exception:
                    pass
        stop_all(quiet=True)          # 兜底：清掉残留
        print("[studio] 已全部停止")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="JazzAmbient 进程管家")
    ap.add_argument("--status", action="store_true", help="查看当前服务")
    ap.add_argument("--stop", action="store_true", help="停止所有 serve / motif（含孤儿）")
    ap.add_argument("--restart", action="store_true", help="先停再起")
    ap.add_argument("--detach", action="store_true", help="起好就返回，服务独立存活（不进 Job）")
    ap.add_argument("--force", action="store_true",
                    help="即使检测到重复实例也强制启动（可能与现有实例抢声卡）")
    ap.add_argument("--anchor", default="auto",
                    help="生命周期锚点：auto(默认，自动识别 DSH) / none / <PID>")
    args = ap.parse_args()

    if args.status:
        return show_status()
    if args.stop:
        n = stop_all()
        print(f"[studio] 共停止 {n} 个进程")
        return 0
    if args.restart:
        stop_all(quiet=False)

    anchor: Optional[int] = None
    if args.anchor == "auto":
        anchor = find_dsh_anchor()
        if anchor is None:
            print("[studio] 未自动识别到 DSH 父进程（可能不是从 DSH 终端启动）")
            print("         如需「关掉终端即停」，请在 DSH 的终端里直接运行 python studio.py")
    elif args.anchor not in ("none", "0", ""):
        try:
            anchor = int(args.anchor)
        except ValueError:
            print(f"[studio] --anchor 参数不合法: {args.anchor}")
            return 2

    job = None if args.detach else _create_kill_on_close_job()
    if job:
        print("[studio] Job Object 已创建：KILL_ON_JOB_CLOSE（管家退出即杀光子进程）")
    elif not args.detach:
        print("[studio] 警告：Job Object 创建失败，子进程退出依赖显式 taskkill")

    procs = start_services(job, args.detach, force=args.force)
    if args.detach:
        print("[studio] detach 模式：服务已在后台运行，本进程退出")
        return 0
    return supervise(procs, anchor)


if __name__ == "__main__":
    raise SystemExit(main())
