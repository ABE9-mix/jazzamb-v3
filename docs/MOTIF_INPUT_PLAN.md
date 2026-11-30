# 动机输入驱动音乐生成 · 规划文档

> 版本：v1.0（POC）
> 模块：手机 MIDI 键盘 / 打击垫 / 步进序列 / 传感器 → WebSocket → 动机库 → 生成引擎
> 目标项目：F:\Audio\jazzamb-v3
> 端口约定：Flask 主服务 `5400`，动机 WebSocket / HTTP 服务 `5401`

---

## 1. 背景与目标

现有 JazzAmbient 的生成链路是「情绪 / 环境遥测 → MusicalParams → 引擎生成 NoteEvent」。
本功能在链路最前端增加一个**演奏输入层**：用户在手机浏览器上弹 2 个八度的 MIDI 键盘、敲 4×4 打击垫、点 16 步进序列，或倾斜手机，把动作编码成 MIDI 消息，经 WebSocket 送到 `motif_server`，量化后落入 `data/motifs/current.json`，成为下一次生成的「曲目动机」。

核心目标：

1. **旋律动机（melody motif）**：音高序列 + 节奏 + 力度 + 轮廓，作为 `lead.generate_lead` 的主题素材（theme）或 prompt / seed。
2. **律动动机（rhythm / groove）**：kick / snare / hat / open hat 的 16 步 pattern（可 1–2 小节循环），作为 `drums` 与 `bass` 的节奏骨架。
3. **传感器表达**：手机姿态（β / γ / α 与加速度）映射为密度、张力两个参数，用 `cc` 消息送入引擎，作为演奏中的连续表情。
4. **零安装**：手机浏览器打开 `http://<局域网 IP>:5401/mobile` 即用，不装 App。
5. **不破坏现有主链路**：`serve.py` / `web` 主页面保持原样，只新增 `/mobile` 路由与 `jazzamb/engine/motif_bank.py`。

非目标（POC 阶段）：

- 不做多用户同时编辑同一动机的冲突合并（采用「最后写入覆盖」）。
- 不做音频实时监听（手机端只发 MIDI 事件，声音仍由 5400 的机架输出）。
- 不做 MIDI 文件导入导出（后续扩展）。
- 不做账号体系与持久化历史版本（后续扩展）。

---

## 2. 总体架构

### 2.1 文字架构图

```
┌──────────────────────────── 手机浏览器（web/templates/mobile.html） ────────────────────────────┐
│                                                                                                │
│  ┌───────────────┐   ┌────────────────────┐   ┌────────────────────┐   ┌──────────────────┐   │
│  │ MIDI 键盘      │   │ 4×4 打击垫          │   │ 16 步进序列         │   │ 传感器            │   │
│  │ C3–B4 24 键    │   │ 16 个 GM 鼓音色      │   │ 4 轨 × 16/32 步     │   │ β/γ/α + 加速度    │   │
│  │ Note On/Off    │   │ Note On/Off (ch10)  │   │ Note On/Off (ch10)  │   │ → CC1 / CC2      │   │
│  │ ch1 · 力度/滑音 │   │ 力度 = 按压位置       │   │ 1–2 小节循环        │   │ 密度 / 张力       │   │
│  └───────┬───────┘   └─────────┬──────────┘   └─────────┬──────────┘   └────────┬─────────┘   │
│          │                     │                        │                       │             │
│          └─────────────────────┴───────────┬────────────┴───────────────────────┘             │
│                                            ▼                                                   │
│                              JSON 编码 / WebSocket 客户端（自动重连）                            │
└────────────────────────────────────────────┼───────────────────────────────────────────────────┘
                                             │ ws://<LAN_IP>:5401
                                             ▼
┌────────────────────────────── motif_server.py（asyncio + websockets，0.0.0.0:5401） ──────────────────────────────┐
│                                                                                                                  │
│  连接管理 ──► 消息路由 ──► 量化器（16 分 / 三连音） ──► MotifStore（内存状态 + 原子写盘）                          │
│                                                                                                                  │
│  HTTP（同端口 process_request）：GET /mobile 返回页面 · GET /motifs 返回当前动机 · GET /health 健康检查             │
│                                                                                                                  │
└────────────────────────────────────────────┼─────────────────────────────────────────────────────────────────────┘
                                             │ 原子写入（tmp → os.replace）
                                             ▼
                              data/motifs/current.json
                       ┌──────────────────────┴──────────────────────┐
                       │ melody: notes / intervals / rhythm / contour │
                       │ rhythm: tracks / events / bars / bpm         │
                       │ sensor / cc / stats                          │
                       └──────────────────────┬──────────────────────┘
                                             │ 读取（mtime + schema 校验）
                                             ▼
                    jazzamb/engine/motif_bank.py
        ┌────────────────────────────────────┼────────────────────────────────────┐
        │ get_motif_theme()                  │ get_rhythm_pattern()               │
        │ → MotifTheme(intervals, rhythm,     │ → RhythmPattern(events, tracks,    │
        │   contour)                          │   bars, bpm)                       │
        └────────────────┬───────────────────┴────────────────┬───────────────────┘
                         ▼                                    ▼
            jazzamb/engine/lead.py                 jazzamb/engine/rhythm.py
            generate_lead()                        generate_rhythm_harmony()
            theme_a = 用户动机                      drums = 用户 pattern
            cell = 用户节奏                          bass = 跟随 kick / 和弦根音
                         │                                    │
                         └──────────────┬─────────────────────┘
                                        ▼
                        ArrangementGenerator → stem WAV → StemRack → sounddevice
```

### 2.2 数据流一句话版

```
手机按键/敲击/倾斜
  → 浏览器编码 JSON（note_on / note_off / cc / sensor / transport）
  → WebSocket :5401
  → motif_server 量化（1/16 或 1/8T）
  → data/motifs/current.json（melody + rhythm + sensor）
  → motif_bank.get_motif_theme() / get_rhythm_pattern()
  → lead.generate_lead() 的主题 + rhythm.generate_rhythm_harmony() 的鼓/贝斯
  → ArrangementGenerator 渲染下一段 / 下一首
```

### 2.3 模块职责

| 模块 | 路径 | 职责 | 是否新增 |
|---|---|---|---|
| 移动端页面 | `web/templates/mobile.html` | MIDI 键盘、打击垫、步进序列、传感器、连接状态、发送监视 | 新增 |
| 动机服务 | `motif_server.py` | WebSocket 接入、消息校验、量化、状态存储、`/motifs`、`/mobile` | 新增 |
| 动机库 | `jazzamb/engine/motif_bank.py` | 读取 `current.json`，输出 `MotifTheme` / `RhythmPattern`，提供 prompt 文本与鼓/贝斯渲染 | 新增 |
| 页面路由 | `web/app.py` | `GET /mobile` → `render_template("mobile.html")` | 仅加一个路由 |
| 引擎接入 | `jazzamb/engine/lead.py` | `theme_a` 优先取用户动机；乐句 cell 优先用用户节奏 | 极小钩子 |
| 引擎接入 | `jazzamb/engine/rhythm.py` | 有用户 pattern 时替换默认鼓型，贝斯跟随 pattern | 极小钩子 |
| 数据文件 | `data/motifs/current.json` | 当前动机快照（原子写） | 运行时生成 |

---

## 3. WebSocket 协议

### 3.1 传输

- 地址：`ws://<LAN_IP>:5401`（本机调试 `ws://127.0.0.1:5401`）
- 编码：UTF-8 JSON 文本帧；单帧上限 1 MiB。
- 心跳：客户端每 10 秒发 `ping`，服务端回 `pong`；服务端自身每 20 秒发 WebSocket ping。
- 重连：客户端指数退避（0.5s → 1s → 2s → 4s，上限 8s），页面不可见时暂停重连。

### 3.2 消息总表

所有消息都带 `type`。除 `ping` / `pong` 外，建议都带 `ts`（客户端毫秒时间戳，`Date.now()`）。

| type | 方向 | 字段 | 说明 |
|---|---|---|---|
| `hello` | C→S | `client`, `version`, `ua` | 连接后自我介绍（可选） |
| `note_on` | C→S | `note`, `velocity`, `channel`, `ts`, `source?`, `beat?`, `step?`, `bars?` | 音符按下。`channel=1` 旋律，`channel=10` 鼓 |
| `note_off` | C→S | `note`, `velocity`, `channel`, `ts`, `beat?`, `step?`, `remove?` | 音符抬起；鼓序列删除某步时 `remove=true` |
| `cc` | C→S | `controller`, `value`, `channel`, `ts` | 连续控制器：CC1=密度，CC2=张力（0–127） |
| `sensor` | C→S | `alpha`, `beta`, `gamma`, `ax`, `ay`, `az`, `gx`, `gy`, `gz`, `mapped:{density,tension}`, `ts` | 原始姿态 + 映射值，10 Hz 节流 |
| `transport` | C→S | `action`: `start`/`stop`/`clear`, `target`: `melody`/`rhythm`/`all`, `bpm?`, `bars?`, `quantize?`, `ts` | 传输控制：开始一次录制、停止、清空 |
| `ping` | C→S | `ts` | 延迟测量 |
| `pong` | S→C | `ts`, `server_ts` | 回显客户端时间戳 |
| `hello` | S→C | `server`, `version`, `motif_url`, `stats` | 握手信息 |
| `state` | S→C | `stats`, `melody_notes`, `rhythm_hits`, `updated_at` | 状态广播（≤ 5 Hz） |
| `ack` | S→C | `of`, `ok`, `count?` | 可选逐条回执（默认只广播 state） |
| `error` | S→C | `message`, `detail?` | 协议错误 |

### 3.3 字段约定

#### note_on / note_off（旋律，channel = 1）

```json
{
  "type": "note_on",
  "note": 60,
  "velocity": 96,
  "channel": 1,
  "ts": 1795700000123,
  "source": "keyboard",
  "beat": 0.0
}
```

- `note`：MIDI 音高 0–127；页面键盘范围 C3(48)–B4(71)。
- `velocity`：1–127；页面按「按键位置」计算（顶部 40 → 底部 115）。
- `beat`：可选。页面若按本地节拍器演奏可精确给出；缺省时服务端按 `ts` 与传输起点换算。
- 服务端在 `note_off` 时计算 `duration_beats`，最小 1 个量化格，最大 8 拍。

#### note_on / note_off（鼓，channel = 10）

```json
{
  "type": "note_on",
  "note": 36,
  "velocity": 110,
  "channel": 10,
  "ts": 1795700000456,
  "source": "sequencer",
  "step": 0,
  "bars": 1
}
```

- `step`：0 起算的 16 分步索引，1 小节 0–15，2 小节 0–31；缺省时按 `beat` 推算。
- `bars`：本次 pattern 的小节数（1 或 2）。
- 鼓音符按 General MIDI 映射：36 Kick、38 Snare、42 Closed Hat、46 Open Hat、39 Clap、37 Rim、49 Crash、51 Ride 等。
- 同一 `(note, step)` 重复发送视为覆盖（幂等）；`note_off` + `remove:true` 删除该步。

#### cc

```json
{"type":"cc","controller":1,"value":96,"channel":1,"ts":1795700000789}
```

- CC1 → `density = value/127`；CC2 → `tension = value/127`。
- 页面在开启倾斜控制后每 100ms 发送一次（同时发 `sensor` 原始值）。

#### sensor

```json
{
  "type": "sensor",
  "alpha": 12.4, "beta": -18.0, "gamma": 32.7,
  "ax": 0.02, "ay": -0.31, "az": 9.78,
  "gx": 0.1, "gy": -0.2, "gz": 0.0,
  "mapped": {"density": 0.74, "tension": 0.36},
  "ts": 1795700000999
}
```

#### transport

```json
{"type":"transport","action":"start","target":"melody","bpm":112,"quantize":"1/16","ts":1795700000000}
{"type":"transport","action":"start","target":"rhythm","bpm":112,"bars":1,"ts":1795700000000}
{"type":"transport","action":"clear","target":"all","ts":1795700001200}
```

- `start + target=melody`：清空旧旋律，建立 `t0`，进入一次新 take。
- `start + target=rhythm`：更新 BPM / 小节数，不清空 pattern。
- `clear`：清空指定目标。

### 3.4 通道映射

| 通道 | 用途 | 音符范围 | 量化 |
|---|---|---|---|
| 1 | 旋律 lead | C3–B4（48–71），允许更宽 | 1/16（0.25 拍）或 1/8T（1/3 拍） |
| 10 | 鼓组 drums / bass 骨架 | GM 鼓 35–59 | 固定 16 分步进（0.25 拍） |

> 通道 10 是 MIDI 标准鼓通道。前端只发 Note On/Off，服务端按 channel 分流，不依赖额外 `type:"drum"`。

---

## 4. 移动端页面设计

### 4.1 页面结构（从上到下）

1. **顶栏**：品牌「Motif Input · JazzAmbient」、主题切换（深/浅）、WebSocket 连接状态胶囊。
2. **连接状态卡**：WS 地址、已发送条数、服务端回执、延迟、最后发送消息（JSON 摘要）、重连按钮。
3. **旋律动机卡（ch 1）**
   - 2 个八度钢琴键盘：C3–B4，白键 14 个、黑键 10 个；移动端横向滚动，桌面端完整展示。
   - Note On/Off：`pointerdown` / `pointerup` / `pointercancel`，支持多点触控（和弦）。
   - 力度：按指针在琴键内的纵向位置计算，越靠下越强（40–115），顶部实时显示当前力度。
   - 滑音：开关打开后，按住横向拖动，指针跨键时自动 Note Off 旧音 + Note On 新音。
   - 工具栏：量化选择（1/16、1/8T）、滑音开关、清空旋律。
   - 统计：已捕获音符数、音域、轮廓（asc / desc / arch / wave）。
4. **律动动机卡（ch 10）**
   - 运输：播放 / 停止、BPM 输入（60–180）、1/2 小节切换、录制开关、清空。
   - 16 步进序列：4 轨（Kick / Snare / Hat / Open Hat），每轨 16 或 32 步；步进格可点选；播放头实时高亮。
   - 4×4 打击垫：16 个 GM 鼓音色，按行分组（底鼓 / 军鼓 / 踩镲 / 打击乐），按压位置决定力度。
   - 录制：播放中打开「录制」，敲击打击垫会把音符写到当前步；第一行四个 pad 直接对应四条序列轨。
   - 统计：当前 pattern 的音符数、小节数、BPM。
5. **传感器卡**
   - X / Y / Z 三轴读数（γ / β / α，单位 °），以及加速度三轴小字。
   - 「用倾斜控制密度/张力」开关；iOS 需点「启用传感器权限」后授权。
   - 密度 / 张力双进度条，实时显示映射值。
6. **发送监视卡**：最近 4 条已发送 JSON（时间 + 内容），方便现场排障。
7. **页脚**：`motif_server :5401 · GET /motifs`。

### 4.2 视觉规范

- Material 3 风格：24px 大圆角卡片、填充按钮、pill 状态、switch、segmented button。
- 深色优先：默认 `data-theme="dark"`，也提供浅色主题；两套都用 CSS 变量，避免硬编码颜色。
- 字体：`MiSans / HarmonyOS Sans SC / PingFang SC / Microsoft YaHei / system-ui`；数值用等宽字体。
- 主色：M3 紫 `#D0BCFF`（深色）/ `#5B3FA8`（浅色）；强调色：琥珀 `#FFC46B`（播放头、当前步）。
- 深色背景 `#0E0D12`，卡片 `#16151C`，次级表面 `#1E1C25`，文字 `#ECE8F2`，次要文字 `#B9B3C6`。
- 间距 4 / 8 / 12 / 16 / 24 / 32；卡片间距 16。
- 所有可点击元素最小 44×44（步进格 44×44，横向滚动）。
- 图标使用统一线性 SVG，不用 emoji。

### 4.3 响应式

| 宽度 | 布局 |
|---|---|
| ≥ 1000px | 12 栏网格：旋律 7 栏 + 传感器 5 栏，律动整行，监视整行 |
| 600–999px | 单列，键盘横向滚动 |
| < 600px | 单列；键盘最小宽度 672px 横向滚动；步进序列最小宽度 `步数 × 44px` 横向滚动 |

页面 `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">`，底部留 `env(safe-area-inset-bottom)`。

### 4.4 交互细节

- 琴键按下时 `setPointerCapture` 到键盘容器（保证抬起事件不丢）；滑音模式下用 `document.elementFromPoint` 命中新键。
- `touch-action: none` 只加在琴键和打击垫上，避免页面滚动被误触发。
- 步进序列播放使用 25ms lookahead 调度，步长 `60000 / bpm / 4` 毫秒；播放头只做视觉，不承担音频时钟。
- 所有发送失败都进入本地日志，不阻塞 UI；断线时按钮置灰并提示「等待连接」。
- 页面加载后自动 `GET /motifs` 水合已有 pattern 与旋律统计；不自动覆盖服务端数据。

---

## 5. 引擎接入点：`jazzamb/engine/motif_bank.py`

### 5.1 数据文件

`data/motifs/current.json`（由 `motif_server.py` 原子写入）：

```json
{
  "schema": 2,
  "updated_at": "2026-11-30T15:20:00+08:00",
  "source": "jazzamb-mobile",
  "bpm": 112,
  "quantize": "1/16",
  "melody": {
    "notes": [
      {"pitch": 60, "velocity": 96, "start_beat": 0.0, "duration_beats": 0.5, "channel": 1}
    ],
    "pitch_sequence": [60, 62, 64, 67, 69, 67, 64, 62],
    "intervals": [2, 2, 3, 2, -2, -3, -2],
    "rhythm": [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5],
    "contour": "arch",
    "note_count": 8,
    "bars": 1,
    "range": [60, 69],
    "velocity_mean": 96
  },
  "rhythm": {
    "bpm": 112,
    "bars": 1,
    "steps_per_bar": 16,
    "events": [
      {"step": 0, "note": 36, "velocity": 110, "track": "kick"}
    ],
    "tracks": {
      "kick": [0, 4, 8, 12],
      "snare": [4, 12],
      "hat": [0, 2, 4, 6, 8, 10, 12, 14],
      "open_hat": []
    },
    "step_pattern": [[1,0,0,0]],
    "note_count": 10
  },
  "cc": {"1": 96, "2": 48},
  "sensor": {"alpha": 12.4, "beta": -18.0, "gamma": 32.7, "density": 0.74, "tension": 0.36},
  "stats": {"messages": 128, "clients": 1, "melody_notes": 8, "rhythm_hits": 10}
}
```

### 5.2 API

```python
# jazzamb/engine/motif_bank.py

def load_current(path: Optional[Path] = None) -> Optional[dict]:
    """读取并校验 current.json；文件缺失 / JSON 损坏 / schema 不兼容时返回 None。"""

def get_motif_theme(style: Optional[str] = None,
                    path: Optional[Path] = None) -> Optional["MotifTheme"]:
    """旋律动机 → lead.MotifTheme(intervals, rhythm, contour, name)。

    - intervals: 相邻音高差（最多 7 个）
    - rhythm: 相对第一个音的起始拍（最多 8 个，首项 0）
    - contour: asc / desc / arch / wave
    - 少于 2 个音时返回 None
    """

def get_rhythm_pattern(path: Optional[Path] = None) -> Optional[RhythmPattern]:
    """律动动机 → RhythmPattern(events, tracks, bars, bpm, steps_per_bar)。

    - 无 rhythm / 无 events 时返回 None
    """

def render_drum_events(params: MusicalParams, bars: int,
                       pattern: Optional[RhythmPattern] = None) -> List[NoteEvent]:
    """把用户 pattern 渲染成 drums 事件（循环 1–2 小节，力度做确定性微扰）。"""

def render_bass_events(params: MusicalParams, bars: int,
                       pattern: Optional[RhythmPattern] = None) -> List[NoteEvent]:
    """按 kick 步点 + 和弦根音生成跟随用户 groove 的贝斯线。"""

def get_sensor_modulation(path: Optional[Path] = None) -> Dict[str, float]:
    """读取手机姿态映射的密度 / 张力（0..1），供上层叠加到 MusicalParams。"""

def motif_prompt(style: Optional[str] = None) -> str:
    """把当前动机转成可读 prompt 文本（供 Transformer lead prompt / 调试）。"""
```

### 5.3 `lead.generate_lead` 接入

`lead.py` 已有 `MotifTheme` 与 `_pick_theme()`。接入方式：

```python
theme_a = _pick_theme(params.style, rng)
try:
    from jazzamb.engine.motif_bank import get_motif_theme
    _user_theme = get_motif_theme(style=params.style)
    if _user_theme is not None:
        theme_a = _user_theme
except Exception:
    pass
```

并在 `_make_breath_phrase` / `_make_spotlight_phrase` 中用 `theme.rhythm` 作为节奏 cell（有值才用，无值保持原随机 cell）：

```python
cell = _theme_cell(theme, n_notes) or _pick_cell(style, rng, n_max=max(n_notes, 5))
```

这样用户弹的**音高轮廓 + 节奏型**都会进入 lead；`theme_b` 仍从内置主题库取，形成「用户主题 A + 引擎应答 B」的 A-B-A 结构。

### 5.4 `rhythm.generate_rhythm_harmony` 接入

```python
try:
    from jazzamb.engine.motif_bank import get_rhythm_pattern, render_drum_events, render_bass_events
    _user_groove = get_rhythm_pattern()
except Exception:
    _user_groove = None
```

- `_user_groove` 为 None：完全走原逻辑，零影响。
- 有值：drums 用 `render_drum_events()` 替换默认 `_jp_drum_pattern` / `_us_drum_pattern`；bass 用 `render_bass_events()` 跟随 kick；comp / pad 仍按原逻辑，仅把 pattern 标签传为 `"bossa"` / `"four-on-the-floor"` 以保持 comp 切分合理。

### 5.5 Prompt / seed 使用

- `motif_prompt()` 输出示例：
  `用户动机：从 C4 起，音程 +2 +2 +3 +2 −2 −3 −2，节奏 0/0.5/1.0/1.5/2.0/2.5/3.0/3.5 拍，轮廓拱形，平均力度 96。`
- Transformer backend 若支持 prompt，可把该文本拼到 lead prompt；RAG 路径则直接使用 `MotifTheme`。
- 若需要可复现：把 `current.json` 的 SHA-1 前 8 位作为附加 seed 混合进 `generate_lead(seed=...)`，确保同一动机生成同一主题。

---

## 6. 数据流与生命周期

### 6.1 一次输入的生命周期

```
1. 采集：手机页面按下琴键 → pointerdown
2. 编码：note_on {note, velocity, channel:1, ts, beat?}
3. 发送：WebSocket → motif_server
4. 校验：note 0–127、velocity 1–127、channel 1/10
5. 量化：
   - 旋律：start_beat = round((ts - t0) / 60000 * bpm / grid) * grid
   - 鼓：step = round(beat / 0.25)（或页面直接给 step）
6. 暂存：note_on 进入 active_notes；note_off 计算 duration 后进入 melody.notes
7. 派生：pitch_sequence / intervals / rhythm / contour / range / velocity_mean
8. 写盘：0.15s 防抖，tmp 文件 + os.replace 原子替换 current.json
9. 广播：state {melody_notes, rhythm_hits, updated_at} 给所有客户端
10. 生成：下一次 generate_lead / generate_rhythm_harmony 读取 current.json
11. 过期：默认不自动过期；用户点「清空」或下一次 take 覆盖
```

### 6.2 量化规则

- 网格：
  - `1/16`：`grid = 0.25` 拍（4/4 下每小节 16 格）。
  - `1/8T`：`grid = 1/3` 拍（三连音八分）。
  - `1/16T`：`grid = 1/6` 拍（三连音十六分，预留）。
- 起点：`q(x) = round(x / grid) * grid`。
- 时值：`dur = max(grid, q(end) - q(start))`，上限 8 拍。
- 鼓：固定 16 分步进，`step = int(round(beat / 0.25))`，对 `bars * 16` 取模。
- 同一 `(channel, note)` 的重复 note_on：先自动关闭前一个（防止丢 note_off 导致挂音）。

### 6.3 并发与一致性

- `motif_server` 单进程 asyncio，`MotifStore` 的所有变更在事件循环内串行执行，无锁竞争。
- 写盘使用 `current.json.tmp` + `os.replace()`，读者永远看到完整 JSON。
- 多客户端：最后写入者覆盖；`stats.clients` 记录当前连接数；`/motifs` 读内存快照，不读半写文件。
- 断线：服务端 flush 该客户端所有 active notes（用最后消息时间补一个 1 格时值），避免挂音。
- 崩溃恢复：启动时若 `current.json` 存在则加载，缺失则从空状态开始。

### 6.4 过期与清空

- 页面「清空旋律」→ `transport clear target=melody`。
- 页面「清空律动」→ `transport clear target=rhythm`。
- 服务启动参数 `--motif-ttl`（秒，默认 0=不过期）可设置自动过期；过期后 `motif_bank` 返回 None，引擎回到默认主题库。
- 每次清空写盘后 `stats.cleared_at` 记录时间，便于排查。

---

## 7. 实施步骤（分阶段）

### 阶段 0：接口与数据契约（0.5 天）

- [x] 确定 `current.json` schema v2（melody + rhythm + sensor + stats）。
- [x] 确定 WebSocket 消息表与通道映射。
- [x] 确定 `motif_bank` API。
- 验收：本文档评审通过；`python -c "import json; json.load(open('docs/schema.json'))"`（如有 schema 样例）通过。

### 阶段 1：motif_server 与动机库（1 天）

- [x] `motif_server.py`：asyncio + websockets 16，0.0.0.0:5401。
- [x] 消息路由、量化、原子写盘、`GET /motifs`、`GET /health`、`GET /mobile`。
- [x] `jazzamb/engine/motif_bank.py`：加载、`get_motif_theme()`、`get_rhythm_pattern()`、`render_drum_events()`、`render_bass_events()`、`motif_prompt()`。
- 验收：Python 客户端发送 8 个音符 + 鼓 pattern，`current.json` 内容正确；`motif_bank` 能读回 theme 与 pattern。

### 阶段 2：移动端页面（1.5 天）

- [x] `web/templates/mobile.html`：键盘、打击垫、步进序列、传感器、连接状态、发送监视。
- [x] `web/app.py` 增加 `GET /mobile`（仅一个路由）。
- [x] 响应式：1440 / 390 无布局问题；深色 / 浅色均可用。
- 验收：`check_design` 1440×900 与 390×844 均为 0 问题；真机触摸可弹奏、可敲击、可倾斜。

### 阶段 3：引擎接入（1 天）

- [x] `lead.generate_lead`：`theme_a` 优先用户动机；乐句 cell 优先用户节奏。
- [x] `rhythm.generate_rhythm_harmony`：有用户 pattern 时替换鼓型、贝斯跟随。
- [x] `motif_prompt()` 供 Transformer prompt 使用。
- 验收：同一 `current.json` 下连续生成 2 次，lead 前两小节出现用户音高轮廓；drums 出现用户 kick/snare 步点。

### 阶段 4：整链路与真机（1 天）

- [x] serve.py 启动后 `/mobile` 可访问；motif_server 与 5400 并行运行。
- [x] 手机局域网访问 `http://<LAN_IP>:5401/mobile`。
- [x] 演奏 → 生成 → 听感验证；记录延迟、丢包、重连表现。
- 验收：手机端 30 分钟连续演奏无断连；下一段生成能听出用户动机；页面无控制台报错。

### 阶段 5（后续）：增强

- MIDI 文件导入 / 导出（`pretty_midi`）。
- 多个动机槽位（A/B/C）与「动机变形」（倒影、逆行、扩缩）。
- 和弦输入（三指按和弦 → 和弦动机）。
- 录制回放、撤销、节拍器声音。
- 多客户端协同编辑与冲突合并。

---

## 8. 验证方案

### 8.1 服务端自动验证

```bash
# 1) 启动
python motif_server.py --port 5401

# 2) 另一个终端跑客户端
python scripts/verify_motif_input.py

# 3) 检查文件
python -c "import json;d=json.load(open('data/motifs/current.json',encoding='utf-8'));print(d['melody']['note_count'], d['rhythm']['note_count'], d['melody']['intervals'])"
```

验收标准：

- `melody.note_count == 8`。
- `melody.pitch_sequence` 与发送顺序一致（按 start_beat 排序）。
- `melody.intervals` 长度 7，首音与末音差符合旋律轮廓。
- `rhythm.tracks.kick` 包含 `[0,4,8,12]`，`rhythm.tracks.snare` 包含 `[4,12]`。
- `GET /motifs` 返回 200，`Content-Type: application/json`。
- `GET /mobile` 返回 200，HTML 包含 `id="piano"`。

### 8.2 页面验证

```bash
# 设计工作台 / 无头浏览器
check_design screens=["mobile"] sizes=["1440x900","390x844"]
```

- 0 个文字截断 / 重叠 / 溢出 / 对比度 / 点击区问题。
- 深色模式同样 0 问题。
- 控制台无脚本错误；WS 连接状态在服务器启动时显示「已连接」。

### 8.3 真机验证

1. 电脑与手机连同一 Wi-Fi。
2. 手机浏览器打开 `http://<LAN_IP>:5401/mobile`。
3. 看右上角状态变绿「已连接」。
4. 弹 8 个音，页面「已捕获」变 8；电脑 `GET /motifs` 能看到音符。
5. 点「播放」听节拍（页面只有视觉播放头，声音由 5400 输出），敲击打击垫，`current.json` 的 rhythm 更新。
6. 打开「倾斜控制」，倾斜手机，密度/张力条变化，`cc` 消息出现在发送监视。

---

## 9. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| 手机时钟与服务端不一致 | 音符量化偏移 | 使用客户端 `ts` 与客户端 `transport.start` 的差值，不依赖服务端时钟；页面尽量直接给 `beat` / `step` |
| note_off 丢失（手指滑出、切后台） | 挂音、duration 异常长 | 服务端 4 秒自动 flush；页面 `pointercancel` / `visibilitychange` 时主动 note_off |
| iOS 传感器权限 | `DeviceOrientationEvent` 无数据 | 显示「启用传感器权限」按钮，必须在用户手势中调用 `requestPermission()` |
| WebSocket 断线 | 页面状态变红、消息丢失 | 自动重连（指数退避）；断线期间消息进本地队列（最多 64 条），重连后补发 |
| 多客户端覆盖 | A 手机把 B 手机的 pattern 清掉 | POC 采用最后写入覆盖；后续增加 `client_id` 与锁 |
| 量化过粗 | 演奏失去细微节奏 | 提供 1/16 与 1/8T 两档；保留 `beat` 原始值在 `notes[].raw_beat` 供调试 |
| 页面在 5400 打开但 WS 在 5401 | 连接失败 | 页面根据 `location.hostname` 拼 `ws://host:5401`；`/mobile` 同时由 5401 提供 |
| 主服务未重启 | `/mobile` 404 | `motif_server` 的 5401 自带 `/mobile`，手机直接访问 5401 即可；5400 重启后也有路由 |

---

## 10. 文件清单与运行方式

### 10.1 新增 / 修改文件

| 文件 | 类型 | 说明 |
|---|---|---|
| `docs/MOTIF_INPUT_PLAN.md` | 新增 | 本文档 |
| `motif_server.py` | 新增 | WebSocket + HTTP 动机服务（5401） |
| `jazzamb/engine/motif_bank.py` | 新增 | 动机库与引擎适配 |
| `web/templates/mobile.html` | 新增 | 移动端页面 |
| `scripts/verify_motif_input.py` | 新增 | POC 验证客户端（8 个旋律音符 + 16 步鼓 pattern + sensor/cc） |
| `web/app.py` | 修改 | 仅增加 `GET /mobile` 路由 |
| `jazzamb/engine/lead.py` | 修改 | 极小钩子：用户动机优先 |
| `jazzamb/engine/rhythm.py` | 修改 | 极小钩子：用户 groove 优先 |

### 10.2 启动

```bash
# 终端 1：主服务（保持原样）
python serve.py --port 5400

# 终端 2：动机服务
python motif_server.py --port 5401 --host 0.0.0.0

# 浏览器
http://127.0.0.1:5401/mobile
```

> 说明：`web/app.py` 的 `/mobile` 路由要等 5400 主服务下一次重启才会加载；POC 期间手机直接访问 5401 的 `/mobile` 即可，不依赖 5400 重启。

### 10.3 手机访问

1. 查电脑局域网 IP：

```powershell
Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' }
```

2. 手机与电脑连同一 Wi-Fi。
3. 手机浏览器打开：`http://<LAN_IP>:5401/mobile`（本机当前示例：`http://10.21.231.141:5401/mobile`）。
4. 若 Windows 防火墙拦截，放行 Python 的 5401 入站：

```powershell
New-NetFirewallRule -DisplayName "JazzAmbient Motif 5401" -Direction Inbound -Protocol TCP -LocalPort 5401 -Action Allow
```

### 10.4 只读接口

```bash
curl http://127.0.0.1:5401/motifs
curl http://127.0.0.1:5401/health
```

---

## 11. 后续扩展路线

1. **动机变形**：对 `intervals` 做倒影（`-i`）、逆行（`reversed`）、扩缩（`i*2` / `i/2`），生成 A-A'-B-A'' 的完整主题。
2. **动机槽位**：`data/motifs/slots/{A,B,C}.json`，页面可选择写入哪个槽位，引擎按段落调用不同槽位。
3. **和弦动机**：三指同时按下的音符集合 → 和弦主题，驱动 comp 的 voicing。
4. **MIDI 导出**：用 `pretty_midi` 把 `current.json` 写成 `.mid`，便于在 DAW 里继续编辑。
5. **实时生成**：把 `motif_server` 与 `serve.py` 合并为一个进程（或通过内部 HTTP 通知 `ParamWatcher`），实现「演奏完 2 小节后立即重建下一段」。
6. **节拍器与监听**：手机端用 Web Audio 生成点击声，或由 5400 提供节拍轨，降低演奏延迟感。

---

## 12. POC 验收清单

- [x] `motif_server.py` 可在 5401 独立启动，`GET /mobile` 与 `GET /motifs` 可用。
- [x] Python WebSocket 客户端发送 8 个旋律音符 + 16 步鼓 pattern，`data/motifs/current.json` 内容正确。
- [x] `jazzamb/engine/motif_bank.py` 的 `get_motif_theme()` / `get_rhythm_pattern()` 可独立导入、读取并返回主题 / 律动。
- [x] `web/templates/mobile.html` 在 1440×900 与 390×844 下无布局问题（check_design 0 问题）。
- [x] `web/app.py` 的 `GET /mobile` 返回页面（Flask test client 验证）。
- [x] 报告包含局域网访问地址（IP + 端口 + `/mobile`）。

---

*文档结束。实现细节以代码为准；协议字段变更时同步更新本文档与 `motif_server.py` 的 `PROTOCOL_VERSION`。*
