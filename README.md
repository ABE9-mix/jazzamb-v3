# JazzAmbient v3

> **在线发布页**：https://abe9-mix.github.io/jazzamb-v3/ ｜ **体验版下载**：https://github.com/ABE9-mix/jazzamb-v3/releases/tag/v7.1

> **一句话定位**：一个常驻后台的自适应爵士氛围引擎。像房间里有一支懂分寸的乐队，根据环境与情绪持续、平滑地演奏，不抢戏、不卡顿、不依赖单一僵化技术路径。

---

## 项目文档导航

| 文档 | 回答什么问题 |
|---|---|
| [项目自述](docs/PROJECT_STATEMENT.md) | 为什么做、为什么选爵士、核心循环是什么 |
| [PRD](docs/PRD.md) | 做成什么样、做到什么程度算合格、不做什么 |
| [硬件构想](docs/HARDWARE_CONCEPT.md) | 形态 / CMF / 传感器 / 主控 / 结构 / BOM |
| [外观概念板](docs/concept/concept-board.html) | 三视图 + CMF 三方案（浏览器打开） |
| [安装包说明](packaging/README_INSTALL.md) | 安装 / 启动 / 卸载 |
| [在线部署](docs/ONLINE_DEPLOYMENT.md) | 阿里云方案、成本与在线试听服务 |
| [流程审计](docs/FLOW_AUDIT.md) | 手机→合成全链路的矛盾清单与修复记录 |
| [Basic Pitch 哼唱](docs/BASIC_PITCH.md) | 哼唱→动机：Spotify basic-pitch 音频转写接进「演奏」屏 + demo |

### 安装包

```
dist\JazzAmbient-Setup-v7.1.zip   (374 MB，含模型权重)
解压后运行 packaging\Install.ps1
```

---

## 一、核心原则

1. **体验与验收驱动，不迷信单一技术路径** —— 规则/和声语汇、RAG、符号模型都只是生成事件流的「可替换插件」；不满足音频连续性、留白呼吸感或听感要求，随时整块替换。
2. **节奏底座独立于旋律表现** —— 鼓组、贝斯、基础和声是稳定的「房间律动底座」；主奏旋律是低密度、高留白的「偶发动机」。底座不断，旋律留白。
3. **双风格并行，现代日系为默认主线**：
   - **Modern JP Club Jazz（默认）**：105~124 BPM，16 分音符网格（Four-on-the-floor / Bossa / Half-time），minor `iv-V-i`、9/11/13 延伸和声、slash chord 低音持续（Pedal）、清透电钢 + 宽合成垫。
   - **Traditional US Swing（对照）**：130~145 BPM，三连音摇摆、Walking Bass、经典 `ii-V-I`。

---

## 二、四层解耦架构

```text
[1. 感知与控制层 Input]  ──>  MoodState（主观情绪量 + 环境传感器/HA/模拟器）
          │
          ▼
[2. 氛围映射层 Mapper]   ──>  MusicalParams（风格 / BPM / 律动 / 密度 / 留白 / 张力）
          │
          ▼
[3. 独立生成层 Engine]   ──>  双通道分离输出 NoteEventStream（纯事件流，不碰音频）
   ├── 通道 A：Rhythm & Harmony Bus（和声大脑 + 鼓 + 贝斯 + 铺底，低延迟独立常驻）
   └── 通道 B：Lead & Motif Bus（偶发动机/旋律插件，高留白，可插拔替换算法）
          │
          ▼
[4. 调度与混音输出层]   ──>  单调时钟前瞻调度 + 双 Deck 小节对齐混音 + 指定声卡/VST 输出
```

### 核心数据契约（`jazzamb/contracts.py`，不可随意破坏）

| 契约 | 字段 |
|---|---|
| **MoodState**（输入） | `style`（jp_club_jazz / us_swing）、`mood`、`energy`、`airiness`、`warmth`、`tension` + 环境遥测（lux / color_temp_kelvin / occupancy / temperature / time_of_day） |
| **MusicalParams**（映射） | `style`、`bpm`、`swing`、`density`、`airiness`、`warmth`、`tension`、`bars_per_segment` |
| **NoteEvent**（生成） | `beat`、`pitch`、`duration`、`velocity`、`bus`（rhythm/harmony/lead）、`voice`（drums/bass/comp/pad/lead） |

### 引擎接口（层间唯一接口）

```python
jazzamb.mood.mapper.map_mood(mood: MoodState) -> MusicalParams
jazzamb.engine.rhythm.generate_rhythm_harmony(params: MusicalParams, bars: int) -> List[NoteEvent]
jazzamb.engine.lead.generate_lead(params: MusicalParams, bars: int, seed: int | None = None) -> List[NoteEvent]
```

---

## 三、目录结构

```
jazzamb-v3/
├── jazzamb/
│   ├── contracts.py          数据契约（层间唯一通信格式）
│   ├── core/                 Agent-AudioDeck：单调时钟、前瞻调度、双 Deck
│   ├── output/               Agent-AudioDeck：声卡锁定、MIDI→WAV 渲染
│   ├── engine/               Agent-MusicEngine：和声/律动/旋律生成
│   └── mood/                 Agent-MusicEngine：情绪→参数映射
├── web/                      Agent-WebUI：Material 3 调试台
├── scripts/                  各 Gate 验证脚本
├── data/segments/            片段输出
└── run.py                    一键启动
```

---

## 四、硬性验收标准（Acceptance Gates）

### Gate 1：音频连续性与混音台基线
- [ ] **零尾端静音**：任意片段从 0 秒到最后一个拍点都有有效音频，尾部静音 < 100ms
- [ ] **双 Deck 小节对齐切换**：切换严格对齐小节线，误差 < 10ms，无咔哒、无跳拍
- [ ] **声卡显式锁定**：输出显式绑定 `SteelSeries Sonar - Media`，启动自检打印设备名

验证：`python scripts/verify_gate1.py`

### Gate 2：节奏真独立与声部呼吸感
- [ ] **节奏底座真独立**：关闭 lead 时 drums/bass/comp 仍按网格稳定推进
- [ ] **高留白**：`airiness >= 0.6` 时每 4 小节旋律休止 ≥ 35%，短动机 + 句尾落点
- [ ] **双风格与主观情绪生效**：切换风格或调 energy/airiness/warmth，2~4 小节内可听出变化

验证：`python scripts/verify_gate2.py`

### Gate 3：全链路自动化与 Material WebUI 闭环
- [ ] **无空壳控件**：所有控件真实驱动后端并实时回显
- [ ] **环境联动与持久化**：HA Webhook / 轮询，参数平滑后在下一小节生效；连续运行 30 分钟无挂音/泄漏/卡顿

验证：`python scripts/verify_gate3.py`

---

## 五、启动

```powershell
cd F:\Audio\jazzamb-v3
C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe serve.py
# WebUI: http://127.0.0.1:5400
```

`serve.py` = 真实双 Deck 音频引擎 + Material WebUI：
- Deck 卡显示真实引擎状态（不是模拟）
- Rhythm / Lead 开关真实影响下一段生成内容
- 参数变化在下一段生效

纯音频验证（不启动 WebUI）：

```powershell
python run.py --no-audio     # 只渲染并打印指标
python run.py                # 双 Deck 小节对齐播放
```

---

## 五之二、验收脚本

```powershell
python scripts/verify_gate1.py    # Gate 1：音频连续性 / 双 Deck 对齐 / 声卡锁定
python scripts/verify_gate2.py    # Gate 2：节奏独立 / 高留白 / 双风格
python scripts/verify_gate3.py    # Gate 3：无空壳控件 / 环境联动 / 持久化
python scripts/long_run.py        # Gate 3 长跑：30 分钟连续运行，每 30 秒采样
```

---

## 七、MusicEngine v2：高光窗口 / 整句呼吸 / 事件接口

Agent-MusicEngine 在 `jazzamb/engine/` 与 `jazzamb/mood/` 上的一次听感升级（不碰音频输出与 WebUI）。

### 1. 偶发高光窗口（Spotlight / Hook Window）
- `lead.py::plan_spotlights()`：每 8~16 小节最多 1 次、持续 2~4 小节，概率 `0.30 + 0.50*energy + 0.35*tension`（默认克制）。
- 窗口内用 `_make_spotlight_phrase()`：收紧留白（airiness 临时到 0.2），完整表达「起承转合」——上行推进 → 冲高点 → 回落解决到和弦音；力度 +16。窗口外回到 `_make_breath_phrase()` 的克制背景。
- `spotlight_windows(bars, params, seed)` 可提前查窗口小节范围，方便定位试听。

### 2. 整句呼吸（替代碎留白）
- 以 **2 小节为一个呼吸单元**（`LEAD_UNIT=8 拍`）：前半连贯走完一个短动机 + 句尾落点，后半留整段呼吸（airiness 高时全空）。不再把 4 小节切成多个 slot 反复打断。

### 3. 风格辨识度
| | jp_club_jazz | us_swing |
|---|---|---|
| 音阶 | A 小调 + 多利亚 F# | F 大调 + 蓝调音 (b3/b5/b7) |
| 音程 | 级进 + 四度（大跳 ~17%） | bebop 大跳 + 级进（大跳 ~21%） |
| 落点 | 9/11/13 延伸音 | 3/7 音 |
| 律动 | four-on-floor/bossa/half-time + pedal bass | swing ride + walking bass |

### 4. 外部事件接口（`jazzamb/mood/events.py`）
- `AmbientEvent(event_type, source, intensity, ttl_bars, payload)`，类型含 `people_increased / people_decreased / window_opened / window_closed / custom`。
- `handle_ambient_event(event)` → 短期参数偏移（带 `ttl_bars` 线性衰减，平滑无突变）：
  - `people_increased`：energy↑、airiness↓、tension↑，强度≥0.5 触发高光
  - `window_opened`：airiness↑（更通透）、warmth↓
  - `people_decreased`：收敛、更留白
- `current_event_offsets()` 供生成层读取；`tick_event_bus(bars)` 每小节衰减。
- `stub_receive([...])` 最小占位接收口。`# TODO: 后续接入完整 Home Assistant 事件订阅/Webhook 适配`

### 验证与试听

```powershell
python scripts/verify_musicengine_v2.py   # 风格对比/高光窗口/整句呼吸/事件/节奏独立
python scripts/demo_listen.py             # 生成 demo_jp_club_jazz.wav / demo_us_swing.wav
```

---

## 七之二、MusicEngine v3：场景预设 / 主题动机 / 即兴感

### 1. 家庭场景预设（`jazzamb/mood/scenarios.py`）

| 场景 | 默认风格 | 听感目标 | energy / airiness / warmth / tension |
|---|---|---|---|
| `evening_dining` 夜晚用餐 | jp（可 us 对比） | 温暖松弛、克制有格调，偶尔浪漫/微醺亮点 | 0.42 / 0.55 / 0.82 / 0.36 |
| `late_night_unwinding` 深夜独处 | jp | 低能量、高通透、柔和延伸和弦、长留白 | 0.22 / 0.82 / 0.72 / 0.28 |
| `morning_light` 清晨 | jp | 清爽明快、轻盈律动 | 0.58 / 0.50 / 0.55 / 0.30 |
| `gathering_lively` 朋友小聚 | us（可 jp） | 高活力、丰富声部互动与高光 | 0.78 / 0.32 / 0.55 / 0.46 |
| `rainy_focus` 雨天专注 | jp | 沉稳细腻、低干扰、连贯推进 | 0.40 / 0.45 / 0.60 / 0.32 |

```python
from jazzamb.mood.scenarios import scenario_to_params, scenario_summary
p = scenario_to_params("evening_dining", style="us_swing")
print(scenario_summary("evening_dining"))
```

### 2. 主题动机记忆（Hook / Motif Memory）
`lead.py` 的 `THEME_LIBRARY` 为每种风格定义 4 个可记忆音程轮廓；每片段抽 2 个主题，乐句按 **A → A'（变奏）→ B（对比）→ A''（回归）** 规划。变奏方式：移调 / 倒影 / 节奏变形。

### 3. 戏剧化留白（Dramatic Rest）
`_render_theme(drama=True)`：主题推进到最高点后，按 55% 概率**突然抽空 1~3 拍**（甚至半小节），再让后续乐句切入/解决——不是按固定格子停顿。

### 4. 自然节奏变化
短切分与长延音交替；jp 加 ±0.04 拍微抢拍/滞后，us 加 ±0.06 拍摇摆延迟；airiness 决定整段休止单元（≥0.70 隔一空一、≥0.62 每 3 空 1）。

### 5. jp 深化
8 小节色彩转换和声：`Dm11 → E13(b9) → Am9 → Am11 → Fmaj9 → E7(b13) → Am9 → Am11`（9/11/13 + VI 级转换）；Pedal Bass + 切分电钢 comp + 宽 Pad。

### 场景验收

```powershell
python scripts/verify_scenarios.py   # 生成 4 个场景样本 + 摘要 JSON
```

---

## 八、复盘（留空，自己写）

**实际耗时**：

**卡在哪**：

**哪个判断错了**：

**下次怎么改**：

---

## 进程管理（studio.py）

两个服务（5400 合成引擎 / 5401 手机输入）由 `studio.py` 托管，不要用裸 `Start-Process` 起：

```bash
python studio.py              # 前台托管，自动锚定 DSH：关掉 DSH 就全停
python studio.py --anchor none   # 起好后独立存活（关 DSH 不停）
python studio.py --status     # 看谁在跑、父进程、端口
python studio.py --stop       # 停掉全部（含历史孤儿进程）
python studio.py --restart    # 先停再起
python studio.py --detach     # 起好就返回，服务独立（不进 Job）
```

**生命周期保证**：服务跑在 Windows Job Object 里（`KILL_ON_JOB_CLOSE`）。
管家进程一旦消失（Ctrl+C、关闭终端、甚至被强杀），系统会自动杀掉 job 内所有子进程——
不会再出现「退出 DSH 后引擎还在放音乐」的孤儿进程。

验证：`python scripts\verify_studio_job.py`（关 Job 句柄 → 子进程必须消失）