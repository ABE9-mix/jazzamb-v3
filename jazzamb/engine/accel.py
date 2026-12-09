# -*- coding: utf-8 -*-
"""推理加速后端探测与选择（端侧部署预留）。

为什么需要这一层
----------------
Transformer 推理目前写死在 PyTorch 上（CPU / CUDA）。将来要上 RK3576 这类
带 NPU 的开发板，不能把 ``torch`` 一起搬过去——PyTorch 没有 Rockchip NPU
后端，而且体积/内存都不可接受。

通用做法是把模型导出成 **ONNX**，再用各平台自己的推理运行时执行：

    PyTorch checkpoint
          │  torch.onnx.export（带 KV cache 的静态图）
          ▼
        model.onnx
          ├── onnxruntime + CUDAExecutionProvider      (NVIDIA)
          ├── onnxruntime + DmlExecutionProvider       (Windows GPU/NPU)
          ├── onnxruntime + OpenVINOExecutionProvider  (Intel)
          ├── onnxruntime + CoreMLExecutionProvider    (Apple)
          └── rknn-toolkit2 → model.rknn → rknnlite    (Rockchip NPU)

这一层只负责**探测 + 选择 + 说明**，不改变现有生成逻辑；接入时把
``transformer_backend`` 里的 ``generate_full`` 换成对应 runtime 的实现即可。

用法
----
    python -m jazzamb.engine.accel            # 打印本机可用后端
    python -m jazzamb.engine.accel --json     # 机器可读
    from jazzamb.engine.accel import choose, describe
    backend = choose("auto")                  # 返回 BackendInfo
"""
from __future__ import annotations

import json
import os
import platform
import sys
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional


@dataclass
class BackendInfo:
    key: str                 # torch-cuda / torch-cpu / ort-cuda / ort-dml / ort-cpu / rknn / openvino
    kind: str                # torch / onnxruntime / rknn / openvino
    device: str              # cuda:0 / cpu / npu / dml
    available: bool
    priority: int            # 数字越小越优先
    detail: str = ""
    providers: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return asdict(self)


# --------------------------------------------------------------------------- #
# 探测
# --------------------------------------------------------------------------- #
def _probe_torch() -> List[BackendInfo]:
    out: List[BackendInfo] = []
    try:
        import torch  # noqa: WPS433
    except Exception as exc:
        out.append(BackendInfo("torch", "torch", "-", False, 90, f"未安装: {type(exc).__name__}"))
        return out
    try:
        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            out.append(BackendInfo("torch-cuda", "torch", "cuda:0", True, 10,
                                   f"{name} · {torch.version.cuda}"))
        else:
            out.append(BackendInfo("torch-cuda", "torch", "cuda:0", False, 10, "CUDA 不可用"))
    except Exception as exc:
        out.append(BackendInfo("torch-cuda", "torch", "cuda:0", False, 10, str(exc)))
    out.append(BackendInfo("torch-cpu", "torch", "cpu", True, 50,
                           f"torch {torch.__version__}"))
    return out


def _probe_onnxruntime() -> List[BackendInfo]:
    out: List[BackendInfo] = []
    try:
        import onnxruntime as ort  # noqa: WPS433
    except Exception as exc:
        out.append(BackendInfo("ort", "onnxruntime", "-", False, 80,
                               f"未安装: {type(exc).__name__}"))
        return out
    providers = list(ort.get_available_providers())
    mapping = [
        ("CUDAExecutionProvider", "ort-cuda", "cuda", 12),
        ("DmlExecutionProvider", "ort-dml", "dml", 20),
        ("OpenVINOExecutionProvider", "ort-openvino", "openvino", 25),
        ("CoreMLExecutionProvider", "ort-coreml", "coreml", 22),
        ("CPUExecutionProvider", "ort-cpu", "cpu", 55),
    ]
    for provider, key, device, priority in mapping:
        out.append(BackendInfo(key, "onnxruntime", device, provider in providers,
                               priority, provider, providers))
    return out


def _probe_rknn() -> List[BackendInfo]:
    """Rockchip NPU：开发板上才有意义；Windows 上探测 rknnlite 是否可导入。"""
    out: List[BackendInfo] = []
    try:
        import rknnlite  # noqa: WPS433,F401
        out.append(BackendInfo("rknn", "rknn", "npu", True, 5, "rknn-toolkit-lite2"))
    except Exception:
        out.append(BackendInfo("rknn", "rknn", "npu", False, 5,
                               "未安装 rknn-toolkit-lite2（仅 RK 开发板可用）"))
    return out


def _probe_openvino() -> List[BackendInfo]:
    try:
        import openvino  # noqa: WPS433,F401
        return [BackendInfo("openvino", "openvino", "cpu/gpu/npu", True, 24,
                            getattr(openvino, "__version__", "installed"))]
    except Exception:
        return [BackendInfo("openvino", "openvino", "-", False, 24, "未安装")]


def probe() -> List[BackendInfo]:
    """列出所有后端（可用与不可用都列，便于诊断）。"""
    rows: List[BackendInfo] = []
    rows += _probe_rknn()
    rows += _probe_torch()
    rows += _probe_onnxruntime()
    rows += _probe_openvino()
    rows.sort(key=lambda r: (not r.available, r.priority))
    return rows


def choose(prefer: str = "auto") -> BackendInfo:
    """按优先级选一个后端。

    prefer:
      auto       —— 可用后端里优先级最高（NPU > CUDA > DML > CPU）
      cuda/cpu/dml/npu/onnx/openvino —— 指定，找不到可用项时回退 torch-cpu
    """
    rows = probe()
    available = [r for r in rows if r.available]
    if not available:
        return BackendInfo("none", "none", "-", False, 999, "没有可用的推理后端")

    if prefer and prefer != "auto":
        want = prefer.lower()
        alias = {
            "cuda": ("torch-cuda", "ort-cuda"),
            "gpu": ("torch-cuda", "ort-cuda", "ort-dml"),
            "dml": ("ort-dml",),
            "npu": ("rknn", "ort-openvino"),
            "onnx": ("ort-cuda", "ort-dml", "ort-openvino", "ort-coreml", "ort-cpu"),
            "openvino": ("ort-openvino", "openvino"),
            "cpu": ("torch-cpu", "ort-cpu"),
        }.get(want, (want,))
        for key in alias:
            for r in available:
                if r.key == key:
                    return r
    return available[0]


def describe(prefer: str = "auto") -> str:
    rows = probe()
    picked = choose(prefer)
    lines = [
        "推理后端探测",
        f"  平台: {platform.platform()}",
        f"  Python: {sys.version.split()[0]}",
        "",
        f"  {'后端':<14}{'类型':<12}{'设备':<10}{'可用':<6}说明",
        "  " + "-" * 76,
    ]
    for r in rows:
        lines.append(f"  {r.key:<14}{r.kind:<12}{r.device:<10}{'是' if r.available else '否':<6}{r.detail}")
    lines += [
        "",
        f"  选择(--accel={prefer}) → {picked.key} ({picked.detail})",
        "",
        "  端侧部署建议：",
        "    · RK3576 / RK3566：torch → ONNX → rknn-toolkit2 → .rknn，运行时用 rknn-toolkit-lite2",
        "    · Windows GPU/NPU：onnxruntime + DmlExecutionProvider",
        "    · NVIDIA：onnxruntime + CUDAExecutionProvider（或继续用 torch-cuda）",
        "    · 详见 docs/ACCELERATION.md",
    ]
    return "\n".join(lines)


def main() -> int:
    args = sys.argv[1:]
    prefer = "auto"
    if "--accel" in args:
        idx = args.index("--accel")
        if idx + 1 < len(args):
            prefer = args[idx + 1]
    if "--json" in args:
        print(json.dumps({
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "backends": [r.to_dict() for r in probe()],
            "selected": choose(prefer).to_dict(),
        }, ensure_ascii=False, indent=2))
        return 0
    print(describe(prefer))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
