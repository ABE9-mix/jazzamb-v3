# -*- coding: utf-8 -*-
"""P2 验收：CUDA 版 torch 七项验收（真跑，不跳过）。

验收项（与 OPTIMIZATION_BACKLOG P2 一一对应）：
  1. cuda available: True + 打印 GPU 名称
  2. 18 小节采样 ≤ 5s（清单目标；实测数字为准）
  3. 整曲 72 小节（6 次 generate_full）≤ 20s
  4. 同 seed 下 CPU vs CUDA 输出 voice 数量差异 ≤ 20%（打印两组 voice_counts）
  5. torch.cuda.max_memory_allocated() < 8 GB
  6. 回落路径：JAZZAMB_TORCH_DEVICE=cpu 子进程跑一次，行为不变
  7. 回归：scripts\\verify_gate2.py → 42/42 PASS（子进程，单进程加载模型）

单进程原则：本脚本全程只常驻一份 446 MB 权重（CPU→CUDA 用同一个模型对象
`.to()` 迁移），跑回归前置空显存与权重，避免两份权重撞内存（OSError 1455）。

运行：
  C:\\Users\\ABE9\\AppData\\Local\\Programs\\Python\\Python310\\python.exe scripts\\verify_cuda.py
"""
from __future__ import annotations

import gc
import os
import re
import statistics
import subprocess
import sys
import time
from typing import Dict, List, Optional

BASE = r"F:\Audio\jazzamb-v3"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

PY = sys.executable or r"C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe"

#: 整曲 72 小节分段（intro/build/peak/breath/build2/outro）
SONG_BARS = (7, 16, 18, 9, 13, 9)
BARS_18_TARGET_S = 5.0
SONG_TARGET_S = 20.0
VOICE_DIFF_LIMIT = 0.20
VRAM_LIMIT_B = 8 * 1000 ** 3          # 8 GB（十进制，与清单口径一致）


class Checker:
    def __init__(self) -> None:
        self.total = 0
        self.passed = 0
        self.failures: List[str] = []
        self.rows: List[dict] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.total += 1
        if ok:
            self.passed += 1
            print(f"  [PASS] {name}" + (f"：{detail}" if detail else ""))
        else:
            self.failures.append(name)
            print(f"  [FAIL] {name}" + (f"：{detail}" if detail else ""))
        self.rows.append(dict(item=name, ok=bool(ok), detail=detail))
        return ok

    def summary(self) -> bool:
        print()
        print("=" * 78)
        print(f"通过项：{self.passed}/{self.total}")
        if self.failures:
            print("未通过：" + "；".join(self.failures))
            print("P2 CUDA: FAIL")
            return False
        print("P2 CUDA: PASS")
        return True


def _rel_diff(a: int, b: int) -> float:
    """两个计数的相对差异（用于 voice 数量对照，分母取两者均值避免除零）。"""
    if a == 0 and b == 0:
        return 0.0
    base = (abs(a) + abs(b)) / 2.0
    return abs(a - b) / base if base else 0.0


# ---------------------------------------------------------------------- #
def phase_env(chk: Checker):
    """第 1 项：设备与驱动前置检查。"""
    print()
    print("=" * 78)
    print("[1] 前置：CUDA 可用性与 GPU 信息")
    print("=" * 78)
    import torch

    print(f"  torch           : {torch.__version__}")
    print(f"  cuda build      : {torch.version.cuda}")
    avail = bool(torch.cuda.is_available())
    print(f"  cuda available  : {avail}")

    gpu_name = ""
    if avail:
        try:
            gpu_name = torch.cuda.get_device_name(0)
            free, total = torch.cuda.mem_get_info()
            cap = "".join(map(str, torch.cuda.get_device_capability(0)))
            print(f"  GPU             : {gpu_name}")
            print(f"  显存            : free {free / 1024 ** 3:.2f} GiB / "
                  f"total {total / 1024 ** 3:.2f} GiB")
            print(f"  算力            : sm_{cap}")
            print(f"  cuDNN           : {torch.backends.cudnn.version()}")
        except Exception as e:
            print(f"  ⚠ 读取 GPU 信息失败：{type(e).__name__}: {e}")

    chk.check("cuda available = True", avail,
              f"{torch.__version__} / cuda {torch.version.cuda} / {gpu_name}")
    return avail


def phase_gpu_bench(chk: Checker, avail: bool):
    """第 2/3/4/5 项：18 小节、整曲、voice 对照、显存峰值。"""
    from jazzamb.engine.transformer_backend import MODEL_DIR, TransformerBackend
    from jazzamb.mood.scenarios import scenario_to_params

    params = scenario_to_params("evening_dining", "jp_club_jazz")
    print()
    print("=" * 78)
    print("[2] 加载模型（显式先落 CPU，只常驻一份权重）")
    print("=" * 78)
    t0 = time.time()
    backend = TransformerBackend(model_dir=MODEL_DIR, device="cpu")
    load_cpu = time.time() - t0
    print(f"  加载到 CPU : {load_cpu:.2f}s  load_info={backend.load_info}")

    if avail:
        t0 = time.time()
        dev = backend.to_device("cuda")
        print(f"  迁移 CUDA  : {time.time() - t0:.2f}s → {dev}（{backend.device_note}）")
        if dev != "cuda":
            print("  ⚠ 迁移失败，本节按 CPU 计；第 2/3/5 项将判 FAIL")

    # ---------------- [2] 18 小节 ≤ 5s ----------------
    print()
    print("=" * 78)
    print("[2] 18 小节采样 ≤ 5s（CUDA，3 次取均值；另附 CPU 基线）")
    print("=" * 78)
    cpu18 = []
    backend.to_device("cpu")
    for i in range(3):
        t = time.time()
        backend.generate_full(params, bars=18, seed=900 + i)
        cpu18.append(time.time() - t)
    print(f"  CPU  18 小节 : {statistics.mean(cpu18):6.2f}s "
          f"(3 次 {', '.join(f'{x:.1f}' for x in cpu18)})")

    cuda18: List[float] = []
    counts_cuda: Dict[str, int] = {}
    counts_cpu: Dict[str, int] = {}
    if avail:
        backend.to_device("cuda")
        import torch
        torch.cuda.reset_peak_memory_stats()
        backend.generate_full(params, bars=18, seed=999)      # 预热（cuBLAS/上下文）
        for i in range(3):
            t = time.time()
            v = backend.generate_full(params, bars=18, seed=900 + i)
            cuda18.append(time.time() - t)
            counts_cuda = {k: len(x) for k, x in v.items()}
        print(f"  CUDA 18 小节 : {statistics.mean(cuda18):6.2f}s "
              f"(3 次 {', '.join(f'{x:.2f}' for x in cuda18)})")
        print(f"  加速比       : {statistics.mean(cpu18) / statistics.mean(cuda18):.2f}x")

        # 证据：抽一个更小的分段做 batch 扫描，证明单流延迟受 kernel launch 限制
        print("  —— batch 扫描（18 小节，墙钟基本不变 = 吞吐线性放大）——")
        for bs in (1, 4):
            backend.batch_size = bs
            backend.generate_full(params, bars=4, seed=2)
            t = time.time()
            backend.generate_full(params, bars=18, seed=888)
            dt = time.time() - t
            print(f"     batch={bs:<2} 墙钟 {dt:6.2f}s  单条等效 {dt / bs:5.2f}s")
        backend.batch_size = 1

    t18 = statistics.mean(cuda18) if cuda18 else statistics.mean(cpu18)
    chk.check("18 小节采样 ≤ 5s", bool(cuda18) and t18 <= BARS_18_TARGET_S,
              f"CUDA {t18:.2f}s（目标 ≤ {BARS_18_TARGET_S}s）"
              + ("" if cuda18 else "；CUDA 不可用，按 CPU 计时"))

    # ---------------- [3] 整曲 72 小节 ≤ 20s ----------------
    print()
    print("=" * 78)
    print("[3] 整曲 72 小节（6 次 generate_full，段小节数 %s）≤ 20s" % (SONG_BARS,))
    print("=" * 78)
    backend.to_device("cpu")
    t = time.time()
    for i, bars in enumerate(SONG_BARS):
        backend.generate_full(params, bars=bars, seed=500 + i)
    song_cpu = time.time() - t
    print(f"  CPU  6 次调用 : {song_cpu:6.2f}s")
    song_cuda = None
    if avail:
        backend.to_device("cuda")
        backend.generate_full(params, bars=7, seed=1)          # 预热
        t = time.time()
        for i, bars in enumerate(SONG_BARS):
            backend.generate_full(params, bars=bars, seed=500 + i)
        song_cuda = time.time() - t
        print(f"  CUDA 6 次调用 : {song_cuda:6.2f}s")
        print(f"  加速比        : {song_cpu / song_cuda:.2f}x")
    song_t = song_cuda if song_cuda is not None else song_cpu
    chk.check("[3] 整曲 72 小节（6 次调用）≤ 20s",
              song_t is not None and song_t <= SONG_TARGET_S,
              f"{song_t:.2f}s（目标 ≤ {SONG_TARGET_S}s，{'CUDA' if song_cuda else 'CPU'}）")

    # [3b] 批量路径：一次采样出 6 段（每次 generate_full 的循环是 launch-bound，
    #      batch 几乎不增墙钟，因此 6 段一次生成 ≈ 单段代价）
    print()
    print("[3b] 整曲 72 小节（generate_full_batch 一次出 6 段）≤ 20s")
    song_batch = None
    if avail:
        backend.to_device("cuda")
        t = time.time()
        rows, binfo = backend.generate_full_batch(params, SONG_BARS, seed=520)
        song_batch = time.time() - t
        print(f"  CUDA batch=6  : {song_batch:6.2f}s"
              f"（model {binfo['model_ms']} ms，单段等效 {song_batch / 6:.2f}s）")
        for bars, c in zip(SONG_BARS, binfo["voice_counts"]):
            print(f"    段 bars={bars:<3} voices={c}")
        chk.check("[3b] batch 一次出 6 段 ≤ 20s", song_batch <= SONG_TARGET_S,
                  f"{song_batch:.2f}s（目标 ≤ {SONG_TARGET_S}s）")
    else:
        print("  CUDA 不可用，跳过")

    # ---------------- [4] 同 seed CPU vs CUDA voice 数量 ----------------
    print()
    print("=" * 78)
    print("[4] 同 seed CPU vs CUDA：voice 数量差异 ≤ 20%")
    print("=" * 78)
    SEED4 = 4242
    backend.to_device("cpu")
    v_cpu = backend.generate_full(params, bars=18, seed=SEED4)
    counts_cpu = {k: len(x) for k, x in v_cpu.items()}
    counts_cpu = dict(counts_cpu)

    diff_detail = "CUDA 不可用，未对照"
    worst = 1.0
    if avail:
        backend.to_device("cuda")
        v_cuda = backend.generate_full(params, bars=18, seed=SEED4)
        counts_cuda = {k: len(x) for k, x in v_cuda.items()}
        print(f"  CPU  voice_counts = {counts_cpu}")
        print(f"  CUDA voice_counts = {counts_cuda}")
        diffs = {k: _rel_diff(counts_cpu.get(k, 0), counts_cuda.get(k, 0))
                 for k in counts_cpu}
        for k, d in diffs.items():
            flag = "OK " if d <= VOICE_DIFF_LIMIT else "✗  "
            print(f"    {flag}{k:<6} cpu={counts_cpu.get(k, 0):>4} "
                  f"cuda={counts_cuda.get(k, 0):>4}  差异 {d * 100:5.1f}%")
        worst = max(diffs.values())
        tot_c = sum(counts_cpu.values())
        tot_g = sum(counts_cuda.values())
        print(f"  总计：cpu={tot_c} cuda={tot_g} 差异 {_rel_diff(tot_c, tot_g) * 100:.1f}%")
        print(f"  最大单项差异 {worst * 100:.1f}%（阈值 {VOICE_DIFF_LIMIT * 100:.0f}%）")
        diff_detail = f"最大单项差异 {worst * 100:.1f}%"
    chk.check("同 seed voice 数量差异 ≤ 20%",
              bool(avail) and worst <= VOICE_DIFF_LIMIT, diff_detail)

    # ---------------- [5] 显存峰值 < 8GB ----------------
    print()
    print("=" * 78)
    print("[5] torch.cuda.max_memory_allocated() < 8 GB")
    print("=" * 78)
    peak = resize = 0
    if avail:
        import torch
        # 重新跑一轮把峰值打满（预热之外的稳态），再读峰值
        backend.to_device("cuda")
        torch.cuda.reset_peak_memory_stats()
        backend.generate_full(params, bars=18, seed=77)
        peak = int(torch.cuda.max_memory_allocated())
        resize = int(torch.cuda.max_memory_reserved())
        free, total = torch.cuda.mem_get_info()
        print(f"  max_memory_allocated : {peak} B = {peak / 1024 ** 3:.2f} GiB")
        print(f"  max_memory_reserved  : {resize} B = {resize / 1024 ** 3:.2f} GiB")
        print(f"  总显存               : {total / 1024 ** 3:.2f} GiB（本机 8188 MiB）")
    chk.check("显存峰值 < 8 GB", bool(avail) and 0 < peak < VRAM_LIMIT_B,
              f"{peak / 1024 ** 3:.2f} GiB" if avail else "CUDA 不可用")

    # 释放权重，给第 7 项回归腾内存
    try:
        backend.to_device("cpu")
    except Exception:
        pass
    del backend
    gc.collect()
    if avail:
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass
    return counts_cpu, counts_cuda, peak


def phase_cpu_fallback(chk: Checker):
    """第 6 项：JAZZAMB_TORCH_DEVICE=cpu 强制走 CPU 兼容路径。"""
    print()
    print("=" * 78)
    print("[6] 回落路径：JAZZAMB_TORCH_DEVICE=cpu 子进程")
    print("=" * 78)
    code = """
import sys,time,json
sys.path.insert(0, r"{base}")
from jazzamb.engine.transformer_backend import TransformerBackend,_device
from jazzamb.mood.scenarios import scenario_to_params
p=scenario_to_params('evening_dining','jp_club_jazz')
d,n=_device();print('resolve:',d,'|',n)
b=TransformerBackend.instance()
assert b.device=='cpu',('device=%r'%b.device)
t=time.time();v=b.generate_full(p,bars=8,seed=11);dt=time.time()-t
c={k:len(x) for k,x in v.items()}
print('device:',b.device,'| voices:',c,'| %.2fs'%dt)
assert set(c)=={'drums','bass','comp','pad','lead'}
assert sum(c.values())>0
print('CPU_FALLBACK_OK')
""".replace("{base}", BASE)
    env = dict(os.environ)
    env["JAZZAMB_TORCH_DEVICE"] = "cpu"
    try:
        r = subprocess.run([PY, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=900,
                           cwd=BASE, env=env)
        out = (r.stdout or "") + (r.stderr or "")
        for line in out.strip().splitlines():
            if line.strip():
                print("  " + line.rstrip())
        ok = r.returncode == 0 and "CPU_FALLBACK_OK" in out
        chk.check("强制 cpu 回落路径行为不变", ok,
                  "device=cpu，5 声部齐全" if ok else f"rc={r.returncode}")
    except subprocess.TimeoutExpired:
        chk.check("强制 cpu 回落路径行为不变", False, "子进程超时 900s")


def phase_regression(chk: Checker):
    """第 7 项：verify_gate2.py → 42/42 PASS（子进程，模型已释放）。"""
    print()
    print("=" * 78)
    print("[7] 回归：scripts\\verify_gate2.py → 42/42 PASS")
    print("=" * 78)
    script = os.path.join(ROOT, "scripts", "verify_gate2.py")
    try:
        r = subprocess.run([PY, script], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=1800,
                           cwd=BASE)
        out = (r.stdout or "") + (r.stderr or "")
        # 只打尾部摘要，避免刷屏
        tail = [ln for ln in out.strip().splitlines() if ln.strip()][-14:]
        for line in tail:
            print("  " + line.rstrip())
        m = re.search(r"通过项：\s*(\d+)/(\d+)", out)
        got, total = (int(m.group(1)), int(m.group(2))) if m else (0, 42)
        ok = ("GATE 2: PASS" in out) and got == total and total == 42
        chk.check("Gate2 回归 42/42 PASS", ok,
                  f"{got}/{total}，GATE 2: {'PASS' if 'GATE 2: PASS' in out else 'FAIL'}")
    except subprocess.TimeoutExpired:
        chk.check("Gate2 回归 42/42 PASS", False, "子进程超时 1800s")


def main() -> int:
    chk = Checker()
    print("=" * 78)
    print("P2 · CUDA 版 torch 验收（scripts/verify_cuda.py）")
    print("=" * 78)
    print(f"  python : {PY}")
    print(f"  项目   : {BASE}")
    print(f"  设备   : JAZZAMB_TORCH_DEVICE={os.environ.get('JAZZAMB_TORCH_DEVICE', '(未设→auto)')}")

    avail = phase_env(chk)
    phase_gpu_bench(chk, avail)
    phase_cpu_fallback(chk)
    phase_regression(chk)
    return 0 if chk.summary() else 1


if __name__ == "__main__":
    raise SystemExit(main())
