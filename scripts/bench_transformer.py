# -*- coding: utf-8 -*-
"""P2 基准：CPU 版 vs CUDA 版 torch —— 模型加载 / 8 小节 / 18 小节 / 显存峰值。

单进程、**只常驻一份 446 MB 权重**：先用 CPU 跑 N 次，再把同一个模型
`.to("cuda")` 跑 N 次，避免两份权重同时驻留（本项目内存约束：
同时加载两份会 `OSError: [Errno 1455] 页面文件太小`）。

用法：
    python scripts\\bench_transformer.py                  # 默认各 3 次，8/18 小节
    python scripts\\bench_transformer.py --repeat 5
    python scripts\\bench_transformer.py --bars 8,18 --no-cuda
    python scripts\\bench_transformer.py --json data/bench_p2.json

输出：
    · 设备信息（torch 版本 / cuda build / GPU 名 / 显存余量）
    · 模型加载时间（CPU 加载 + 迁移 CUDA 的耗时分开算）
    · 8 / 18 小节采样耗时（mean / min / max）
    · torch.cuda.max_memory_allocated()
    · CPU vs CUDA 逐项对照表 + 加速比
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time

BASE = r"F:\Audio\jazzamb-v3"
sys.path.insert(0, BASE)

from jazzamb.mood.scenarios import scenario_to_params                     # noqa: E402
from jazzamb.engine.transformer_backend import (                          # noqa: E402
    MODEL_DIR, TransformerBackend, _device,
)

#: 整曲 72 小节的分段小节数（intro/build/peak/breath/build2/outro）
SONG_BARS = (7, 16, 18, 9, 13, 9)


def _gib(n: int) -> str:
    return f"{n / (1024 ** 3):.2f} GiB"


def _fmt(times) -> str:
    if not times:
        return "-"
    return (f"{statistics.mean(times):6.2f}s "
            f"(min {min(times):.2f} / max {max(times):.2f})")


def _run_batch(backend, params, bars: int, repeat: int, seed0: int):
    """同一配置连跑 repeat 次，返回 (times, 最后一次 voice_counts)。"""
    times, counts = [], {}
    for i in range(repeat):
        t = time.time()
        voices = backend.generate_full(params, bars=bars, seed=seed0 + i)
        times.append(time.time() - t)
        counts = {k: len(v) for k, v in voices.items()}
    return times, counts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=3, help="每种配置重复次数")
    ap.add_argument("--bars", default="8,18", help="逗号分隔的小节数")
    ap.add_argument("--no-cuda", action="store_true", help="只跑 CPU")
    ap.add_argument("--song", action="store_true", help="额外测整曲 72 小节（6 段）")
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--json", default="", help="把结果写成 JSON 的路径")
    args = ap.parse_args()

    bars_list = [int(x) for x in args.bars.split(",") if x.strip()]
    params = scenario_to_params("evening_dining", "jp_club_jazz")
    result: dict = {"repeat": args.repeat, "bars": bars_list, "metrics": {}}

    print("=" * 78)
    print("设备信息")
    print("=" * 78)
    import torch
    auto_dev, auto_note = _device()
    print(f"  torch            : {torch.__version__}")
    print(f"  cuda build       : {torch.version.cuda}")
    print(f"  cuda available   : {torch.cuda.is_available()}")
    if torch.cuda.is_available():
        print(f"  GPU              : {torch.cuda.get_device_name(0)}")
        free, total = torch.cuda.mem_get_info()
        print(f"  显存             : free {_gib(free)} / total {_gib(total)}")
        print(f"  CUDA 能力        : sm_{''.join(map(str, torch.cuda.get_device_capability(0)))}")
    print(f"  自动选择         : {auto_dev}  （{auto_note}）")
    print(f"  torch threads    : {torch.get_num_threads()}")
    result["env"] = dict(torch=torch.__version__, cuda_build=torch.version.cuda,
                         cuda_available=bool(torch.cuda.is_available()),
                         auto_device=auto_dev, auto_note=auto_note)
    if torch.cuda.is_available():
        result["env"]["gpu"] = torch.cuda.get_device_name(0)

    use_cuda = torch.cuda.is_available() and not args.no_cuda

    # ---------------- 加载（显式 CPU 加载，再单独计时迁 GPU） ----------------
    print()
    print("=" * 78)
    print("模型加载")
    print("=" * 78)
    t0 = time.time()
    backend = TransformerBackend(model_dir=MODEL_DIR, device="cpu")
    load_cpu = time.time() - t0
    print(f"  加载到 CPU        : {load_cpu:6.2f}s   load_info={backend.load_info}")
    result["metrics"]["load_cpu"] = load_cpu       # type: ignore[assignment]

    move_cuda = None
    if use_cuda:
        t0 = time.time()
        dev = backend.to_device("cuda")
        move_cuda = time.time() - t0
        print(f"  迁移到 CUDA       : {move_cuda:6.2f}s   device={dev}")
        print(f"  设备说明          : {backend.device_note}")
        if dev != "cuda":
            print("  ⚠ CUDA 迁移失败，后续全部走 CPU")
            use_cuda = False
        else:
            result["metrics"]["move_cuda"] = move_cuda   # type: ignore[assignment]
            torch.cuda.reset_peak_memory_stats()

    # ---------------- CPU ----------------
    backend.to_device("cpu")
    cpu_res: dict = {}
    for bars in bars_list:
        times, counts = _run_batch(backend, params, bars, args.repeat, args.seed)
        cpu_res[bars] = times
        print(f"  CPU  bars={bars:<3} {_fmt(times)}  voices={counts}")

    # ---------------- CUDA ----------------
    cuda_res: dict = {}
    peak_alloc = peak_reserved = 0
    if use_cuda:
        backend.to_device("cuda")
        torch.cuda.reset_peak_memory_stats()
        # 1 次预热（首跑含 cuBLAS autotune / 上下文初始化），不计入统计
        backend.generate_full(params, bars=min(bars_list), seed=args.seed)
        for bars in bars_list:
            times, counts = _run_batch(backend, params, bars, args.repeat, args.seed)
            cuda_res[bars] = times
            print(f"  CUDA bars={bars:<3} {_fmt(times)}  voices={counts}")
        peak_alloc = int(torch.cuda.max_memory_allocated())
        peak_reserved = int(torch.cuda.max_memory_reserved())
        print(f"  max_memory_allocated  : {peak_alloc} B = {_gib(peak_alloc)}")
        print(f"  max_memory_reserved   : {peak_reserved} B = {_gib(peak_reserved)}")
        result["metrics"]["vram_peak_allocated"] = peak_alloc     # type: ignore
        result["metrics"]["vram_peak_reserved"] = peak_reserved   # type: ignore

    # ---------------- 对照表 ----------------
    print()
    print("=" * 78)
    print("CPU vs CUDA 对照")
    print("=" * 78)
    print(f"  {'指标':<22}{'CPU':>20}{'CUDA':>20}{'加速比':>10}")
    print(f"  {'-' * 70}")
    for bars in bars_list:
        cpu_t = statistics.mean(cpu_res[bars]) if cpu_res.get(bars) else 0.0
        cuda_t = statistics.mean(cuda_res[bars]) if cuda_res.get(bars) else 0.0
        sp = (cpu_t / cuda_t) if cuda_t else 0.0
        print(f"  {f'采样 {bars} 小节':<22}{cpu_t:>18.2f}s"
              f"{cuda_t:>18.2f}s{sp:>9.2f}x")
        result["metrics"][f"bars{bars}_cpu"] = cpu_t      # type: ignore
        result["metrics"][f"bars{bars}_cuda"] = cuda_t    # type: ignore
    print(f"  {'模型加载':<22}{load_cpu:>18.2f}s"
          f"{(move_cuda or 0.0):>18.2f}s{'  (迁移)':>10}")
    if use_cuda:
        print(f"  {'显存峰值':<22}{'-':>20}{_gib(peak_alloc):>18}")
        print(f"  预算 8188 MiB → 峰值占 {peak_alloc / (8188 * 1024 ** 2) * 100:.1f}%")

    # ---------------- 整曲 72 小节 ----------------
    if args.song:
        print()
        print("=" * 78)
        print("整曲 72 小节（6 段 generate_full，小节数 %s）" % (SONG_BARS,))
        print("=" * 78)
        for label, dev in (("CPU", "cpu"), ("CUDA", "cuda")):
            if dev == "cuda" and not use_cuda:
                continue
            backend.to_device(dev)
            t = time.time()
            for i, bars in enumerate(SONG_BARS):
                backend.generate_full(params, bars=bars, seed=args.seed + i)
            dt = time.time() - t
            print(f"  {label:<5} 6 次调用 {dt:6.2f}s")
            result["metrics"][f"song72_{dev}"] = dt        # type: ignore

        # 批量路径：一次采样出 6 段（行间独立抽样，多出内容渲染时按小节截断）
        if use_cuda:
            backend.to_device("cuda")
            t = time.time()
            rows, info = backend.generate_full_batch(
                params, SONG_BARS, seed=args.seed)
            dt = time.time() - t
            print(f"  CUDA  batch=6 一次出 6 段 {dt:6.2f}s"
                  f"  （model {info['model_ms']} ms，单段等效 {dt / len(SONG_BARS):.2f}s）")
            result["metrics"]["song72_batch"] = dt         # type: ignore
            result["metrics"]["song72_batch_counts"] = info["voice_counts"]  # type: ignore

        # ---------------- batch 吞吐扫描 ----------------
        print()
        print("=" * 78)
        print("batch 吞吐扫描（18 小节，证明循环是 kernel-launch 受限）")
        print("=" * 78)
        if use_cuda:
            backend.to_device("cuda")
            for bs in (1, 2, 4, 8):
                backend.batch_size = bs
                backend.generate_full(params, bars=4, seed=1)   # 预热
                t = time.time()
                backend.generate_full(params, bars=18, seed=args.seed)
                dt = time.time() - t
                print(f"  batch={bs:<2} 墙钟 {dt:6.2f}s   单条等效 {dt / bs:5.2f}s")
                result["metrics"][f"batch{bs}_wall"] = dt      # type: ignore
            backend.batch_size = 1

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"\n结果已写入 {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
