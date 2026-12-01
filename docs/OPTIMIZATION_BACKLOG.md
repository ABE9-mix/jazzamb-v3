# JazzAmbient 优化清单（Optimization Backlog）

> 版本基线：v7.0 · 2026-12-01
> 全部数据来自本机实测，测量脚本见文末附录。
> 阅读顺序：先看「二、瓶颈定位」，再看「三、优化项」按 P0→P5 执行。

---

## 一、基线（改任何东西之前，先用这些数字对齐）

### 1.1 运行环境

| 项 | 值 |
|---|---|
| 项目根 | `F:\Audio\jazzamb-v3` |
| Python | 3.10.6（`C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe`） |
| 主服务 | `python serve.py` → **5400**（播放 + WebUI） |
| 动机服务 | `python motif_server.py` → **5401**（手机输入 + 引擎代理） |
| CPU | i9-13900HX，24 核 / 32 线程 |
| GPU | **RTX 4070 Laptop，8188 MiB**（当前未被使用） |
| torch | **2.14.1+cpu**，`cuda build: None` |
| 物理内存 | 15.7 GB（**可用仅 ~1.3 GB**；`serve.py` 实际占 927 MB） |

> ⚠ 内存约束：同时加载两份 446 MB 模型会直接 `OSError: [Errno 1455] 页面文件太小`。任何基准测试必须先停 `serve.py`。

### 1.2 性能基线

| 指标 | 实测值 | 备注 |
|---|---|---|
| Transformer 模型加载 | 11.9 s | 每次进程启动一次 |
| Transformer 采样 8 小节 | 10.7 s | |
| Transformer 采样 18 小节 | 21.6 s | |
| **Transformer 单小节成本** | **1.25 s/bar** | 线性，已使用 KV cache（`DynamicCache`），无 O(n²) |
| 整曲 72 小节生成 | **90.0 s** | 6 段 × `generate_full` |
| `generate_rhythm_harmony` | 19.2 ms / 18 小节（502 事件） | 取 5 次均值 |
| `generate_lead` | 8.0 ms / 18 小节（81 音符） | |
| `MelodyPolisher.process` | 0.9 ms | |
| `progression_for` + `comp_voicing_variant` | 0.1 ms | |
| FluidSynth 渲染 23 个 stem | ≈ 2 s | 并行 |
| 整曲播放时长 | 141.6 s @122 BPM | 循环播放 |
| 启动到出声（冷启动） | ≈ 105 s | 90 s 生成 + 渲染 + 装载 |

### 1.3 质量基线

| 项 | 值 |
|---|---|
| Gate2 客观验收 | **42/42 PASS** |
| 和弦强拍契合度 | jp 100% / us 100%（MelodyPolisher 后） |
| 动机音色绑定 | 每个 motif 单一音色（`LongContext.bind_timbre`） |
| stem 尾音 | 全部 1.80 s |

### 1.4 各声部来源（当前策略）

| 声部 | 来源 | 说明 |
|---|---|---|
| comp / pad | **Transformer**（全段） | `generate_full()`，空则 RAG 兜底 |
| lead | **Transformer**（仅 peak / build2），其余 **RAG** | `arrangement.py:156 _events_for` |
| drums / bass | **RAG** | 规则生成，未用模型产出 |
| 曲式 / 段落 / 密度曲线 | RAG（规则） | `SongArc` + `ArrangementPlan` |

---

## 二、瓶颈定位

### 2.1 时间构成（72 小节一次生成）

```
Transformer        90.0 s   ████████████████████████████████████████  ≈ 100%
RAG 生成            0.17 s   ▏
FluidSynth 渲染     2.0 s    ▊
后处理 / 拼轨      < 0.01 s   ▏
```

**结论：性能问题 100% 是「Transformer 跑在 CPU 上」，与 RAG 无关。**
给 RAG 加模型不会提速，只会更慢。

### 2.2 已排除的伪瓶颈（不要浪费时间）

| 疑似问题 | 实测 | 处理 |
|---|---|---|
| `_rag_rhythm()` 每段按 role 重复调 `generate_rhythm_harmony`（共 9 次） | 每次 19.2 ms → 重复部分仅 **0.06 s** | **不改** |
| Transformer 无 KV cache 导致 O(n²) | 已使用 `DynamicCache`（`midi_model.py::generate`） | **无问题** |
| FluidSynth 23 次进程启动 | 已并行，墙钟 ≈ 2 s | 收益 < 2 s，**低优先** |
| 旋律后处理过重 | `MelodyPolisher` 0.9 ms | **无问题** |

### 2.3 功能缺失（比性能更值得先修）

引用分析（`Select-String` 全库扫描）确认以下模块**完全未接入运行时**：

| 模块 | 体积 | 影响 |
|---|---|---|
| **`jazzamb/mood/guardrails.py`** | 16.1 KB | ⚠ **爵士护栏没在跑**：BPM/swing 合法性、留白-密度一致性、慢速重摇摆修正全部失效（v4 版接入过，v5 重写时丢失） |
| **`jazzamb/mood/scenarios.py`** | 5.4 KB | ⚠ 5 个场景预设（夜晚用餐 / 深夜 / 清晨 / 聚会 / 雨天）未接入 |

其余 10 个模块为历史层死代码，见 P3。

---

## 三、优化项（按性价比排序）

> 性价比 = 收益 ÷（成本 × 风险）。每项独立提交，验收不过就回滚。

---

### P0-1 · 接回爵士护栏与场景预设

| 项 | 内容 |
|---|---|
| **问题** | `apply_jazz_guardrails()`（`guardrails.py:203`）与场景预设均未接入；参数可以非法（如 `us_swing` + 80 BPM + swing 0.72） |
| **证据** | 全库扫描：`guardrails` 仅被 `scripts/` 引用，`serve.py` / `arrangement.py` 无引用 |
| **改动点** | `serve.py:236 params_from_state()` 或 `build_arrangement()` 之前插入 `apply_jazz_guardrails(params, ctx)`；`ctx` 传 `{"scenario": ..., "previous_bpm": ...}` |
| **预期收益** | 恢复参数合法性；避免「慢速硬摇摆」「留白拉满却塞满音符」这类违和组合 |
| **成本** | 5 分钟 |
| **风险** | 极低。护栏只夹紧不破坏结构 |
| **验收** | ① `python scripts/verify_guardrails.py` → ALL PASS；② 新增 `scripts/verify_guardrails_wired.py`：构造 `MusicalParams(style="us_swing", bpm=80, swing=0.72)` 走 serve 路径，断言输出 `bpm≥115 且 swing≤0.55`；③ 启动日志出现 `[serve] guardrails: [...]` |

---

### P0-2 · 用起已被丢弃的 Transformer 声部 ★品质最大提升

| 项 | 内容 |
|---|---|
| **问题** | `generate_full()` 同时产出 `drums / bass / comp / pad / lead`，但 `arrangement.py:156 _events_for` 只取 `comp`/`pad` 和 peak·build2 的 `lead`，**其余全部丢弃** |
| **证据** | 实测一次 18 小节 `generate_full` 产出：`drums 150 / bass 38 / comp 72 / pad 60 / lead 45`。当前被丢弃：drums 全部、bass 全部、以及 intro/build/breath/outro 的 lead |
| **改动点** | `jazzamb/engine/arrangement.py:156 _events_for`：`lead` 全段优先用 `full["lead"]`；`drums`/`bass` 优先用 `full["drums"]`/`full["bass"]`；空则 RAG 兜底；保留 `stem_sources` 标记。**每段仍只调一次 `generate_full`（沿用 `_full_voices` 缓存），不得增加采样次数** |
| **预期收益** | 品质最大提升，**零额外算力**（数据已在内存）。Transformer 覆盖率从 ~45% 声部提升到 ~90%+ |
| **成本** | 约 10 行代码 + 验收脚本改造（半天） |
| **风险** | 中。`verify_gate2.py` 的 42 项断言里有针对 RAG 乐理的硬规则（walking bass 必须四分音符落点、ride 后半拍数量、三连音网格），改用 Transformer 后会失败 |
| **验收** | ① `stem_sources` 统计：`transformer` 占比 ≥ 80%；② 打印每 stem 的 `source` + 事件数；③ 导出 jp/us 各 1 段 32 小节**旧版 vs 新版**对比 WAV 到 `data/segments/ab_test/`（人耳判断为主）；④ 把 Gate2 的鼓/贝斯硬断言改为**统计性指标**（音程分布、每小节鼓点数区间、低音音域、comp/lead program 不同），新增 `scripts/verify_voice_sources.py` 输出占比表；⑤ 稀疏保护：`len(events) < bars*1` 时回落 RAG |

---

### P1-1 · stem 磁盘缓存

| 项 | 内容 |
|---|---|
| **问题** | 每次 `serve.py` 重启都重跑 90 s 生成；调 UI、改无关代码也要等 |
| **改动点** | 新增 `jazzamb/core/stem_cache.py`：<br>· key = `sha1(style|bpm|bars|density|airiness|warmth|tension|seed|model_name)`<br>· 目录 `data/cache/stems/<key>/`，存 `secXX_stage_role.wav` + `manifest.json`（含元数据与代码版本 hash）<br>· `get/put` 原子写（tmp → rename）<br>· LRU 保留最近 20 个 key<br>· `serve.py:638 _build_stems()` 接入；`--no-cache` 强制重算 |
| **预期收益** | 二次启动 **105 s → < 20 s**（省下 90 s 生成） |
| **成本** | 约 2 小时 |
| **风险** | 低。key 覆盖全部影响生成的参数即可；注意 `model_name` 与代码版本要进 key，否则改了 rhythm/lead 会命中旧缓存 |
| **验收** | ① 首次启动日志显示未命中 + 耗时；② 二次启动日志显示命中，进程启动到 `音频已启动` < 20 s；③ 改 style 后必然未命中；④ `data/cache/stems/` 目录数 ≤ 20 |

---

### P1-2 · 段落复用（AABA）

| 项 | 内容 |
|---|---|
| **问题** | 6 段 72 小节全部独立生成，但真实曲子会重复段落。当前段落划分（实测）：intro 1-7 / build 8-23 / peak 24-41 / breath 42-50 / build2 51-63 / outro 64-72 |
| **改动点** | 新增 `jazzamb/engine/section_reuse.py`：把 6 段映射为 4 个唯一素材（`intro / A / B / outro`）；`breath` = A 的稀疏化（`density_scale` 降 + 去鼓）；`build2` = B 的变奏（移调 ±2~5 半音 / 换音色 / 加 ghost note，**至少应用 2 项**）；`ArrangementPlan` 增加 `reuse_of` 字段标注来源 |
| **预期收益** | 生成量 72 → ~40 小节，**时间 90 s → ≤ 55 s**；音乐上也更合理（真实曲子本就有再现部） |
| **成本** | 约 1 天 |
| **风险** | 中。复用不当会被听出「同一段原样重播」 |
| **验收** | ① 前后耗时对比打印；② 审计输出：6 段各自的 `reuse_of` + 应用的变形项；③ 人工试听：`build` 与 `build2` 不可听出原样复读；④ Gate2 PASS |

---

### P2 · CUDA 版 torch（性能分水岭；需确认约 2.5 GB 下载）

| 项 | 内容 |
|---|---|
| **问题** | 机器有 RTX 4070 8 GB，但装的是 `torch 2.14.1+cpu`，模型全程 CPU 推理 |
| **改动点** | ① 卸载 CPU wheel，装 `+cu124`（匹配 Python 3.10）；② `transformer_backend.py`（`_sample` L184 / `generate` L226 / `generate_full` L233）加 `device = "cuda" if torch.cuda.is_available() else "cpu"`，模型与张量 `.to(device)`；③ 采样用 `torch.inference_mode()`；④ 显存 < 1 GB 余量时自动回落 CPU；⑤ `batch_size` 参数化，一次 `generate_full` 处理 2–4 段 |
| **预期收益** | **5–15×**（90 s → 6–18 s）；同时权重进显存，释放 ~450 MB 系统内存，缓解 1.3 GB 可用内存的压力 |
| **成本** | 安装 10 分钟 + 改代码半天 |
| **风险** | 中。小模型 batch=1 时 GPU 受 kernel launch 延迟限制，收益要靠 batch≥4 才充分体现 |
| **验收** | ① `scripts/bench_transformer.py` 输出 `cuda available: True`，18 小节 ≤ 5 s；② 整曲 ≤ 20 s；③ 同 seed 下 CPU vs GPU 输出 voice 数量差异 ≤ 20%；④ `torch.cuda.max_memory_allocated()` < 8 GB |

---

### P3-1 · int8 动态量化（CPU 路径备选）

| 项 | 内容 |
|---|---|
| **问题** | 若不装 CUDA，CPU 上仍有压缩空间 |
| **改动点** | `transformer_backend.py` 增加可选 `quantize="int8"`：`torch.quantization.quantize_dynamic(model, {nn.Linear}, dtype=torch.qint8)`；量化本身耗时 **11.2 s**，必须缓存到 `models/cache/int8.pt` 二次直读；提供 A/B 开关（默认关） |
| **预期收益** | CPU 上预计 1.5–2.5×（本次因内存不足未能实测——加载第二份权重即 `OSError 1455`） |
| **成本** | 约 1 小时 |
| **风险** | 中。量化可能损伤旋律细节；且 `torch.ao.quantization` 在 PyTorch 2.10 后废弃，需注意版本 |
| **验收** | ① 单进程（先停 serve）实测 18 小节 baseline vs int8 耗时表，加速比 ≥ 1.5× 才采纳；② 同 seed voice 数量差异 ≤ 25%；③ 导出对比 WAV 盲听 |

---

### P3-2 · 死代码清理

| 项 | 内容 |
|---|---|
| **问题** | 运行路径只需 20 个模块（296 KB），但仓库里有 32 个（441 KB） |
| **证据** | 引用扫描：以下 10 个模块**零引用** |
| **改动点** | `git rm` 以下文件（删前用 `git grep` 复核引用为 0，有引用则保留并在报告说明）： |

| 文件 | 体积 | 被谁取代 |
|---|---|---|
| `jazzamb/core/deck.py` | 20.1 KB | 旧 A/B 双轨 → `continuous_player` + `stem_rack` |
| `jazzamb/engine/role_cache.py` | 27.9 KB | 旧多角色缓存 |
| `jazzamb/engine/songform.py` | 20.9 KB | 旧曲式状态机 → `song_arc` + `arrangement` |
| `jazzamb/core/event_bus.py` | 14.4 KB | 旧事件总线 |
| `jazzamb/core/buffer_pipeline.py` | 10.4 KB | 旧双层缓冲 → `continuous_player` |
| `jazzamb/engine/artistic.py` | 7.0 KB | 已被 `melody_polish` 取代 |
| `jazzamb/core/transition.py` | 6.5 KB | 旧 BPM 斜坡 |
| `jazzamb/core/clock.py` | 8.8 KB | 旧音乐时钟 |
| `jazzamb/engine/long_context.py` | 4.2 KB | 动机记忆已并入 `motif_bank` |
| `jazzamb/engine/style_blueprint.py` | 8.0 KB | 蓝图参数已并入 `arrangement` + `timbre_orchestrator` |
| **合计** | **128.2 KB** | |

| 项 | 内容 |
|---|---|
| **预期收益** | 维护面 −40%，新人读代码不必猜哪套是活的 |
| **成本** | 约 2 小时（含回归） |
| **风险** | 低。但必须逐个 `git grep` 复核——`scripts/` 里的旧补丁脚本会引用它们，需一并清理或改写 |
| **验收** | ① 删除前每个模块引用清单为 0；② 删除后 `serve.py` / `motif_server.py` 正常启动；③ Gate1 / Gate2 / Gate3 全 PASS；④ 打印剩余运行时模块清单（应为 20 个） |

#### 执行结果（v7.1 实际落地 · 2026-12-01）

`songform` / `role_cache` / `event_bus` / `buffer_pipeline` / `artistic` / `transition` /
`style_blueprint` 共 **7 个（95.1 KB）已 `git rm`**；清单里另外 3 个经复核**仍在用，保留**：

| 文件 | 保留原因（实测） |
|---|---|
| `jazzamb/core/deck.py` | `serve.py:35` 导入 `jazzamb.core.stem_rack` 会先执行 `jazzamb/core/__init__.py`，其中 `from .deck import Deck, DeckEngine` → **运行时真实导入**；`web/app.py:183` 有 `DeckEngineBridge` 可选桥接（`/api/status` 的 `deck.engine.import_ok` 依赖它）；`scripts/verify_gate1.py` 用 `DeckEngine` 做「双 Deck 小节对齐」用例 |
| `jazzamb/core/clock.py` | `deck.py:22` 的依赖，同时被 `jazzamb/core/__init__.py` 与 `verify_gate1.py` 导入 |
| `jazzamb/engine/long_context.py` | `scripts/verify_song_arc.py:8` 直接 `from jazzamb.engine.long_context import LongContext`（Gate 验收脚本），且 `timbre_orchestrator` 以其实例为入参 |

连带清理：6 个旧补丁脚本（`patch_buffer_timbre` / `patch_blueprint_wire` / `patch_serve_arc` /
`patch_serve_scope` / `patch_serve_timbre` / `patch_serve_v41`）+ 8 个只测被删模块的脚本
（`verify_songform` / `verify_songform_pipeline` / `verify_event_bus` / `verify_pipeline` /
`verify_style_timbre` / `diag_fsm` / `diag_stems_baseline` / `debug_leap`），共 14 个。

`jazzamb/` 模块数 **40 → 33**，体积 **575.2 KB → 480.3 KB**；运行时 import 闭包 31 个 `.py`。
注：`jazzamb/mood/guardrails.py` 的 BPM 步进提示语里仍保留「BpmRamp」字样（`verify_guardrails.py`
会断言该字符串），只是文案，不再指向已被删除的模块。

---

### P4 · 真 RAG 检索（把模板库升级成样本检索）

| 项 | 内容 |
|---|---|
| **问题** | 现在的「RAG」是手写模板（`THEME_LIBRARY` jp 11 + us 11、`JP_CELLS` 9 / `US_CELLS` 9），**没有检索**。素材库 24 个公开爵士 MIDI（610 KB，MIT）只被人工总结成参数表，没被程序查询 |
| **改动点** | ① 新增 `jazzamb/engine/bar_index.py`：从 `data/midi_library/raw/*.mid` 按小节切分，抽特征向量（音程直方图 −12..12 归一化 + 节奏密度 + 声部数 + voicing pitch-class set），存 `data/midi_library/bar_index.npz`；② `nearest_bars(features, k=8, style=None)` 余弦相似度，纯 numpy；③ 接入 `lead.generate_lead`（`lead.py:784`）：用「当前和弦 + 上一小节轮廓」检索 k 个候选，取其中间音程序列作动机种子（**必须移调到当前调**，不可原样照搬）；④ 支持传入额外 MIDI 目录（GiantMIDI / Lakh）重建索引 |
| **预期收益** | 「地道感 / 多样性」提升；检索延迟 < 5 ms，几乎不增加生成时间 |
| **成本** | 约 2 天（含语料扩充） |
| **风险** | 中。检索结果直接照搬会产生风格错配；必须做移调 + 和弦过滤 |
| **验收** | ① 索引规模（小节数 / 向量维度）与检索延迟打印；② **lead 音程分布的 KL 散度（相对语料）改前 vs 改后必须变小**（打印数字）；③ Gate2 PASS；④ jp/us 对比 WAV |

---

### P5 · LoRA 微调（质量上限；最后做）

| 项 | 内容 |
|---|---|
| **问题** | 通用模型 `skytnt/midi-model-tv2o-medium` 未针对本项目风格训练；手头 24 首（610 KB）远不足以微调 |
| **改动点** | ① 扩语料至 ≥ 2000 首（GiantMIDI-Piano / Lakh，按 jazz tag 过滤，清洗成单轨旋律 + 和弦标注）；② 在主干上做 LoRA（rank 8–16，target `q_proj`/`v_proj`），冻结其余参数；③ `scripts/train_lora.py` → `models/lora-jazz/`；④ 推理时 `PeftModel` 热加载，原模型路径保留可回滚 |
| **预期收益** | 真正的语汇级提升（不是拼接） |
| **成本** | 1–3 天 + 需 GPU（依赖 P2） |
| **风险** | 高。数据不足会过拟合；显存 8 GB 紧张，需 batch 1 + 梯度累积 |
| **验收** | ① 训练 loss 曲线 + 验证集困惑度必须低于原模型；② 盲听 A/B（LoRA 版 vs 原版各 3 段）；③ 显存峰值 < 8 GB |

---

## 四、明确「不做」的清单

| 项 | 理由 |
|---|---|
| 优化 `_rag_rhythm()` 的重复调用 | 实测浪费仅 0.06 s |
| 给 RAG 加神经网络来「提速」 | RAG 占总时间 0.2%，只会更慢；要加模型是为了**质量**，不是为了速度 |
| 用 pyfluidsynth 替换 subprocess | 收益 < 2 s |
| 动 `continuous_player.py` / `rebuild_policy.py` | 播放层当前稳定（无缝换版已验证 1.03 ms 无塌陷），非必要不改 |
| 无 GPU 情况下强行上 LoRA | 24 首语料会严重过拟合 |

---

## 五、执行顺序与依赖

```
P0-1 接回护栏        5 分钟    ─┐
P0-2 用 Transformer  半天      ─┤ 两者互不影响，可并行
                                ↓
P1-1 stem 缓存       2 小时    ─┐ （P0-2 后再做，缓存的是新版产物）
P1-2 段落复用        1 天      ─┤
                                ↓
P2  CUDA torch       10 分钟 + 半天 ← 需确认 2.5 GB 下载
                                ↓
P3-1 int8 量化       1 小时     （若已上 CUDA 则可跳过）
P3-2 死代码清理      2 小时     （任何时候可做，建议 P0 后立即清一次）
                                ↓
P4  bar 级检索       2 天
P5  LoRA             1–3 天      （依赖 P2）
```

**最小可用路径（半天内见效）：P0-1 + P0-2 + P3-2。**
**性能优先路径：P2 → P1-1 → P1-2。**

---

## 六、通用约束

1. 每项改完**先跑该项验收**，通过才进下一项；失败即 `git checkout -- <files>` 回滚。
2. 每项独立提交，commit message 带 `perf:` / `feat:` / `refactor:` 前缀 + 实测数字。
3. **禁止同时运行两个加载模型的进程**（内存不足 → `OSError 1455`）。做基准前先停 `serve.py`。
4. 涉及听感的项必须导出可双击播放的 WAV，不以统计指标代替听感结论。
5. 修改 `rhythm.py` / `lead.py` 的生成逻辑后，必须重跑 `verify_gate2.py`（42 项）与 `verify_song_arc.py`。

---

## 附录 A · 测量脚本

| 脚本 | 作用 |
|---|---|
| `scripts/bench_transformer.py` | 模型加载 / 8 与 18 小节采样耗时 |
| `scripts/bench_breakdown.py` | RAG / 后处理 / 查表分段耗时 + 整曲时间构成估算 |
| `scripts/bench_optimize.py` | int8 量化 / batch 采样对比（**需先停 serve**，否则 OSError 1455） |
| `scripts/verify_gate1.py` | 音频连续性 |
| `scripts/verify_gate2.py` | 生成层 42 项客观验收 |
| `scripts/verify_gate3.py` | WebUI 36 项 |
| `scripts/verify_guardrails.py` | 护栏 5 项 |
| `scripts/verify_song_arc.py` | 72 小节曲式 / 密度收放 / 确定性复现 |
| `scripts/verify_melody_quality.py` | 旋律优化前后指标对比 |
| `scripts/verify_motion_features.py` | 运动特征提取（慢速/中等/快速三种轨迹） |
| `scripts/verify_style_timbre.py` | 风格-音色对应（**已在 v7.1 随 P3-2 移除**：其被测模块 `style_blueprint` / `songform` / `transition` / `buffer_pipeline` 已删除） |

## 附录 B · 复现基线

```bash
cd F:\Audio\jazzamb-v3
python scripts\bench_transformer.py      # 期望：load 11.9s；8 小节 10.7s；18 小节 21.6s
python scripts\bench_breakdown.py        # 期望：RAG 19.2ms / lead 8.0ms / polisher 0.9ms
python scripts\verify_gate2.py           # 期望：42/42 PASS
python scripts\verify_song_arc.py        # 期望：ALL PASS
```

## 附录 C · 关键代码位置

| 功能 | 位置 |
|---|---|
| 参数入口（MoodState → MusicalParams） | `serve.py:236 params_from_state()` |
| 重建闸门 | `serve.py:264` `GATE = RebuildGate(cooldown 150s, debounce 3s, Δexpressive 0.25)` |
| 并行 stem 生成 | `serve.py:583 ParallelArrangementGenerator` |
| stem 构建入口（缓存接入点） | `serve.py:638 _build_stems()` |
| 拼整曲时间线 | `serve.py:534 assemble_full_tracks()` |
| 播放器 | `serve.py:906 RackPlayer` |
| 声部来源决策 | `jazzamb/engine/arrangement.py:156 _events_for()` |
| RAG 节奏兜底 | `jazzamb/engine/arrangement.py:149 _rag_rhythm()` |
| 每段 Transformer 缓存 | `jazzamb/engine/arrangement.py:122 _full_voices()` |
| Transformer 采样核心 | `jazzamb/engine/transformer_backend.py:184 _sample()` |
| 五声部拆分 | `jazzamb/engine/transformer_backend.py:233 generate_full()` |
| 爵士护栏 | `jazzamb/mood/guardrails.py:203 apply_jazz_guardrails()` |
| 无缝换版播放 | `jazzamb/core/continuous_player.py:264 / :381` |
| 五通道混音 | `jazzamb/core/stem_rack.py:64` |
| stem 渲染 | `jazzamb/core/stem_rack.py:137` |