# -*- coding: utf-8 -*-
"""给 studio.py 加「重复实例检测」：同名服务已有进程（即使端口没占）也拦住。

背景：曾出现两个 serve.py 同时打开同一张声卡，互相抢流导致播放几十秒后冻结
（running=False、pos 不动、errors=0，看起来像"自己停了"）。端口只有一个持有者，
所以按端口判断不出重复。
"""
import io

p = r"F:\Audio\jazzamb-v3\studio.py"
s = io.open(p, encoding="utf-8").read()

# 1) start_services 增加重复检测（在端口检查之前）
old = '''def start_services(job: Optional[int], detach: bool) -> List[subprocess.Popen]:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    procs: List[subprocess.Popen] = []
    for name, script, port in SERVICES:
        if port_owner(port):
            print(f"[studio] {name} 已在运行（端口 {port} 被占用），跳过")
            continue'''
new = '''def find_duplicates(kind: str) -> List[int]:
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
            continue'''
assert old in s, "start_services 头部未匹配"
s = s.replace(old, new, 1)

# 2) main：加 --force 参数并传下去
old2 = '''    ap.add_argument("--anchor", default="auto",'''
new2 = '''    ap.add_argument("--force", action="store_true",
                    help="即使检测到重复实例也强制启动（可能与现有实例抢声卡）")
    ap.add_argument("--anchor", default="auto",'''
assert old2 in s
s = s.replace(old2, new2, 1)

old3 = "    procs = start_services(job, args.detach)"
new3 = "    procs = start_services(job, args.detach, force=args.force)"
assert old3 in s
s = s.replace(old3, new3, 1)

# 3) --status 里显示重复告警
old4 = '''    for name, _path, port in SERVICES:
        owner = port_owner(port)
        state = f"PID {owner}" if owner else "未监听"
        print(f"  端口 {port} ({name}): {state}")
    return 0'''
new4 = '''    for name, _path, port in SERVICES:
        owner = port_owner(port)
        state = f"PID {owner}" if owner else "未监听"
        dupes = find_duplicates(name)
        warn = "" if len(dupes) <= 1 else f"  ⚠ 共 {len(dupes)} 个实例：{dupes}"
        print(f"  端口 {port} ({name}): {state}{warn}")
    return 0'''
assert old4 in s
s = s.replace(old4, new4, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("duplicate instance detection added")
