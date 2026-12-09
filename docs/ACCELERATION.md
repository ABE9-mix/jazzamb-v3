# 加速后端与端侧部署

> 结论先行：**通用做法是 ONNX + ONNX Runtime Execution Provider；Rockchip NPU 走 RKNN。**
> 现在代码里已经有一层可探测的后端选择（`jazzamb/engine/accel.py`），不改变现有生成逻辑，
> 只为将来移植留出接口。

---

## 一、为什么需要中间层

当前推理写死在 PyTorch：

```
jazzamb/engine/transformer_backend.py
  └── TransformerBackend.generate_full()   ← torch + safetensors
```

PyTorch 没有 Rockchip NPU 后端，也不适合直接搬到 4GB 内存的开发板。要换平台，
必须换运行时；换运行时需要统一模型格式——这个格式就是 **ONNX**。

```
PyTorch checkpoint（446 MB）
      │  torch.onnx.export（自回归 + KV cache 静态化）
      ▼
   model.onnx
      ├── onnxruntime + CUDAExecutionProvider      NVIDIA GPU
      ├── onnxruntime + DmlExecutionProvider       Windows GPU / NPU
      ├── onnxruntime + OpenVINOExecutionProvider  Intel CPU / iGPU / NPU
      ├── onnxruntime + CoreMLExecutionProvider    Apple Silicon
      └── rknn-toolkit2 → model.rknn → rknnlite    RK3566 / RK3576 NPU
```

---

## 二、平台矩阵

| 平台 | 运行时 | Provider / 工具 | 预期收益 | 工作量 |
|---|---|---|---|---|
| 本机 RTX 4070 | torch CUDA | — | 已有（batch=4 段 9s） | 已完成 |
| Windows 任意 GPU | onnxruntime | `DmlExecutionProvider` | 中（受驱动限制） | 导出 + 接入 1 天 |
| NVIDIA | onnxruntime | `CUDAExecutionProvider` | 与本机 torch 接近 | 导出 + 接入 1 天 |
| Intel NUC / 笔记本 | onnxruntime | `OpenVINOExecutionProvider` | 1.5–3×（CPU/iGPU） | 1–2 天 |
| **RK3576（6 TOPS NPU）** | **rknn-toolkit-lite2** | **`.rknn` INT8** | **目标 72 小节 ≤ 25s** | **3–5 天（含量化校准）** |
| RK3566（1 TOPS NPU） | rknn-toolkit-lite2 | `.rknn` INT8 | 目标 72 小节 ≤ 60s | 同上 |

> 表中 RK 的数字是**基于 6 TOPS / 1 TOPS INT8 的估算**，不是实测；必须按清单里的
> 验收方法在开发板上跑 `bench_transformer.py` 再定。

---

## 三、当前代码里的接入点

```
jazzamb/engine/accel.py
  probe()    → 列出 torch-cuda / torch-cpu / ort-* / rknn / openvino 是否可用
  choose()   → 按优先级选（NPU > CUDA > DML > OpenVINO > CPU），支持 --accel 强制
  describe() → 人类可读表格

jazzamb/engine/transformer_backend.py
  TransformerBackend.generate_full(params, bars)   ← 唯一需要替换的函数
  内部 _sample() / generate() 负责自回归解码
```

接入新运行时的最小改动：

```python
# transformer_backend.py
from jazzamb.engine.accel import choose

class TransformerBackend:
    def __init__(self):
        self.backend = choose(os.environ.get("JAZZAMB_ACCEL", "auto"))

    def generate_full(self, params, bars):
        if self.backend.kind == "onnxruntime":
            return self._generate_onnx(params, bars)
        if self.backend.kind == "rknn":
            return self._generate_rknn(params, bars)
        return self._generate_torch(params, bars)     # 现有实现
```

---

## 四、导出 ONNX 的关键难点

这个模型不是普通分类网络，是**逐 token 自回归**的 MIDI 生成器：

1. **动态形状**：`max_events = max(24, bars*16)` 随小节数变。
   → 导出时固定几个档位（8 / 16 / 18 / 32 小节），运行时按档位取模型。
2. **KV cache**：`DynamicCache` 每步 `cat`，ONNX 不支持动态增长。
   → 导出成**预分配静态 KV**（max_len 固定），用 attention mask 控制有效长度。
3. **采样循环**：top-k / top-p / temperature 在 Python 里做。
   → 建议把采样留在 CPU（numpy），只把 forward 放进 ONNX；或整图导出并固化采样参数。
4. **INT8 量化**：RKNN 需要校准集。
   → 用 24 首 MIDI 生成的 200–500 条 prompt 做校准，W8A8，逐层敏感度分析。

---

## 五、验收（上开发板前必须过）

| 项 | 方法 | 通过线 |
|---|---|---|
| 数值一致性 | 同 seed，ONNX vs torch 的 voice 数量差 | ≤ 20% |
| 延迟 | `bench_transformer.py --backend onnx/rknn` | RK3576：72 小节 ≤ 25s |
| 内存 | 峰值 RSS | ≤ 1.5 GB（4GB 板） |
| 音质 | 导出对比 WAV，人耳盲听 | 无明显劣化 |
| 回退 | 运行时不可用 | 自动回 torch-cpu，不崩 |

---

## 六、备选方案（按成熟度排序）

1. **ONNX Runtime**（推荐）：EP 覆盖最广，Windows/Linux/Android 都有。
2. **RKNN-Toolkit2**：Rockchip 官方，只有它能把模型真正跑在 NPU 上。
3. **MNN**（阿里）：移动端推理快，但对自回归 + KV cache 支持一般。
4. **NCNN**（腾讯）：体积小，适合纯 CNN；Transformer 支持较弱。
5. **ExecuTorch**：PyTorch 官方端侧方案，生态新，RK NPU 后端尚不成熟。

---

## 七、现在能做什么

```bash
# 看本机有哪些后端
python -m jazzamb.engine.accel

# 机器可读
python -m jazzamb.engine.accel --json

# 强制指定（不可用时自动回退）
python -m jazzamb.engine.accel --accel cpu
```

在 RK3576 上，只需要把 `rknn-toolkit-lite2` 和 `.rknn` 模型放进 `models/`，
`choose()` 会自动识别 `rknn` 并优先使用；不需要改生成层的业务代码。
