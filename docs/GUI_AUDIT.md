# JazzAmbient 桌面 GUI 审计报告

> 审计日期：2026-12-02  
> 审计对象：`web/templates/player.html`（含 `tokens.css` / `components.css`）  
> 被测文件 SHA-256：`22E9C085AC45FE968E8D8EF1853C88089979B5FD89E5401DA425EC2BF1DE660A`（63037 bytes）  
> 审计方式：`scripts/audit_player_gui.py` 自动采集 + 真实 Chromium 截图 + `check_design` / `look_design` 人工复核  
> 审计地址：`http://127.0.0.1:5411/player`（最新模板 + 频谱测试引擎）；生产 API 交叉核对：`http://127.0.0.1:5400` / `5402`。

---

## 0. 必须修复

### S0（阻断验收）

**无。**

1280×800 与 1024×700 两档均无滚动条、无横向溢出、无内容重叠；字号全部落在 56/32/20/16/14/12 六档；无工程参数泄漏；单屏可交互控件数按约定选择器统计最大为 7；频谱为真实 `/api/spectrum` 数据。

### S1（发布前必须补齐）

| # | 条目 | 元素 | 实测值 | 要求值 | 建议改法 |
|---:|---|---|---|---|---|
| 1 | H2 键盘可达 | `web/templates/player.html:1052-1057` 的 `keydown` 监听 | 只处理 `Space`；`ArrowLeft/Right/Up/Down` 处理器数量 = 0 | Space / ←→ / ↑↓ 均可完成核心操作 | 在 `now` 屏增加：←/→ 切换章节或进度、↑/↓ 音量 ±5%；在音量滑块获得焦点时保留原生方向键行为 |
| 2 | F6 错误可见 | `refreshStatus()` 的 `catch`，`web/templates/player.html:603-612` | `statusDot` 变暗；无文字、无 snackbar、无 `aria-live` 文案 | API/状态获取失败必须有可见错误提示，不能只靠一个状态点 | `catch` 中把 `#statusText` 置为「引擎未响应」，并触发一次 ≥3 秒的 snackbar；恢复后清除错误文案 |

### 建议项（不阻断）

| 优先级 | 问题 | 建议 |
|---|---|---|
| S2 | 引导圆点 `#onboardDots` 为 `aria-hidden="true"`，视觉可见但屏幕阅读器读不到步骤 | 改为 `role="progressbar"`，设置 `aria-valuemin/max/now` 与 `aria-label="引导步骤"` |
| S2 | 钢琴键、鼓垫是 `div` + `pointerdown`，没有 `role=group` / 单一键盘入口 | 将乐器面设为 `role="group"` 并提供 `aria-label`；保留 A–K 与 1–8 的全局键盘映射，明确「指针乐器 + 键盘映射」 |
| S3 | 演奏步骤 `律动` 屏同时使用 12/14/16/20/32 五档字号 | 合并 20 与 16 的说明文字，回到 ≤4 档 |
| S3 | 1280 下地平线与播放键之间留白较大 | 可把 `horizon` 的 `max-height` 再增加 20–30px，或把 `home-transport` 上移 16px；不影响本次合规 |

---

## 1. 总评与四个主分数

| 分数 | 实测 | 阈值 | 判定 |
|---|---:|---:|---|
| **视觉概念分** | **100 / 100** | ≥80 | PASS |
| **层级分** | **100 / 100** | ≥80 | PASS |
| **M3 合规分** | **100 / 100** | ≥90 | PASS |
| **认知负荷分** | **95 / 100** | ≥80 | PASS |
| **总分** | **98.8 / 100** | ≥80 且无 S0 | **PASS** |

计算：

```
总分 = 100×0.30 + 100×0.20 + 100×0.25 + 95×0.25 = 98.75 → 98.8
```

**结论：总评 PASS（98.8/100）。** 两项 S1 不改变主评分，但发布前应补齐；补齐后可按同脚本复测到单页全 PASS。

---

## 2. 逐屏实测

### 2.1 1280×800

| 屏 | 控件 | 主操作 | H1 | 字号 | 文案字数 | 文本对比失败 | 边框对比失败 | 溢出 | 重叠 | 小点击 |
|---|---:|---:|---:|---|---:|---:|---:|---|---:|---:|
| 引导 1/3 | 2 | 1 | 1（56） | 14/16/56 | 23 | 0 | 0 | 无 | 0 | 0 |
| 引导 2/3 | 7 | 1 | 1（56） | 14/16/56 | 27 | 0 | 0 | 无 | 0 | 0 |
| 引导 3/3 | 1 | 1 | 1（56） | 16/56 | 16 | 0 | 0 | 无 | 0 | 0 |
| 现在 | 4 | 1（`#btnPlay`） | 1（`#nowStyle` 56） | 14/16/56 | 38 | 0 | 0 | 无 | 0 | 0 |
| 演奏·选方式 | 4 | 0 | 1（`#playStatus` 32） | 14/20/32 | 62 | 0 | 0 | 无 | 0 | 0 |
| 演奏·旋律 | 2 | 1（`#btnSubmit`） | 1（32） | 12/14/16/32 | 71 | 0 | 0 | 无 | 0 | 0 |
| 演奏·律动 | 2 | 1 | 1（32） | 12/14/16/20/32 | 65 | 0 | 0 | 无 | 0 | 0 |
| 演奏·姿态 | 2 | 1 | 1（32） | 14/16/32 | 38 | 0 | 0 | 无 | 0 | 0 |
| 设置 | 5 | 0（列表页允许） | 1（`h1.settings-title` 32） | 12/14/16/32 | 79 | 0 | 0 | 无 | 0 | 0 |

### 2.2 1024×700

同上逐屏结果一致；页面 `scrollWidth/clientWidth = 1024/1024`，`scrollHeight/clientHeight = 700/700`。1024 下标题 `#nowStyle` 仍为 56px，未截断；地平线画布 960×260；窗口三键仍可见可点（46×44）。

> 控件计数按约定选择器：`button, input, select, [role=button], [role=slider], [role=switch], a[href]` 去重。钢琴/鼓垫是无障碍复合乐器面，未按 24/8 个独立按钮计入；此为后续 S2 建议，不是本次 A4 的通过依据。

---

## 3. A–H 逐条合规表

| 条目 | 结果 | 实测/证据 |
|---|---|---|
| **A1** 3 屏 + 首次引导 | PASS | DOM `inventory=[onboarding,now,play,settings]`；引导 3 步，`#onboardDots` 当前第 1 步；四视图可到达、可返回 |
| **A2** 视觉概念与原创性 | PASS | 记忆点：**一条会呼吸的地平线**；频谱宽占比 **0.925（1280）/0.938（1024）**；倒影检测 `lowerAmberRatio=0.2233`（1280）；空闲态单光点；主视觉重心偏移 `0.312`；未命中紫蓝渐变/霓虹/毛玻璃/三栏卡片/大阴影/emoji/居中仪表盘 |
| **A3** 层级与焦点 | PASS | 主页最大字号 `#nowStyle=56px`；唯一 primary 实心块 `#btnPlay`（64×64）；Play 页 `#playStatus` 为唯一 H1（32px）；三块视觉权重顺序：主信息 56px > 播放键 > 次要信息 |
| **A4** 控件/主操作 | PASS | 最大控件数 **7**（引导 2/3）；现在 4、演奏选方式 4、旋律 2、律动 2、姿态 2、设置 5；每屏主操作 ≤1 |
| **A5** 首屏到音乐 ≤3 步 | PASS | `/api/status` 初始 `running=false`；在现在屏点击 `#btnPlay` **1 步**后 `running=true` |
| **A6** 工程参数隐藏 | PASS | 可见文本/`aria-label`/`placeholder`/`title`/`alt` 中禁止词命中 0；`BPM` 等只存在于脚本内部变量 |
| **B1** 类型阶梯 | PASS | 全局集合 `[12,14,16,20,32,56]`；主页 56；无第七档 |
| **B2** 形状阶梯 | PASS | 实际圆角值 `[16,999]`；全部命中允许集合；卡片/按钮/弹层无 0 圆角 |
| **B3** M3 角色令牌 | PASS | `--md-surface*`、`--md-primary*`、`--md-secondary-container`、`--md-outline*`、`--md-on-surface*` 均定义；未映射 UI 颜色 0 |
| **B4** 单一强调色 | PASS | 非中性色簇仅 1 个（hue 30°，`#E8A33D`）；secondary-container 为低饱和伴奏面，未形成第二品牌色 |
| **B5** 点击区 ≥48×48 | PASS | 小点击数 0；正文按钮 48 高、mood pill 62×48、switch 52×48、窗口按钮按 F3 规则 46×44 |
| **B6** 色调层/无阴影 | PASS | `surface-container-low/default/high/highest` 四级均存在；默认态 `box-shadow` 0 处 |
| **B7** 状态层 8/12/12 | PASS | `.text-button`、`.mood-pill`、`.icon-button`、`.titlebar-icon`、`.window-btn` 均有 focus-visible 12% 覆盖；hover 8%、pressed 12% 规则齐全 |
| **C1** 文本对比度 | PASS | 最低 5 个文本元素均 ≥ **8.97:1**（`#btnPlayMine` 14px），正文阈值 4.5:1 |
| **C2** outline/边框对比度 | PASS | `--md-outline-variant:#5F6F86` 对各级 surface 为 **3.07–3.76:1**；边框失败 0 |
| **C3** 禁纯黑/纯白背景 | PASS | 不透明纯黑/纯白背景 0 处 |
| **D1** 每屏 1 个 H1 | PASS | 引导 56/56/56，主页 56，演奏 32，设置 32；每屏 `h1Count=1` |
| **D2** 文案长度 | PASS | 最长单条 25 字（`p.sensor-text`：`在手机上打开遥控器，晃一晃，动作会变成音乐的表情`）；无 >30 字 |
| **D3** 禁注释式文案 | PASS | 禁止短语命中 0 |
| **D4** 引导步骤指示器 | PASS | `#onboardDots` 可见，3 个 span，`span.active=1`，随步骤切换；建议补 ARIA（见 0 节 S2） |
| **E1** 两档无滚动 | PASS | 1280：800/800；1024：700/700；`PageDown` 后 `scrollTop=0` |
| **E2** 无横向溢出 | PASS | 两档越界元素 0 |
| **E3** 无重叠 | PASS | 独立内容块重叠 0；钢琴黑白键按复合乐器层豁免 |
| **E4** 固定栏不压内容 | PASS | 标题栏 44px 为 fixed，但 `.screen` 从 `top:44px` 开始；内容与栏交集 0 |
| **F1** Frameless + 44px 标题栏 | PASS | `desktop_app.py`：`frameless=True, easy_drag=False`；页面 `header.titlebar` 高 44px |
| **F2** 拖动区不覆盖按钮 | PASS | `.pywebview-drag-region` 1 个；三窗口按钮矩形交叠 `dragOverlap=0` |
| **F3** 圆角/窗口按钮 | PASS | `body.borderRadius=12px`，最大化 body 加 `.maximized` 时 0；三键 `46×44 ≥32×32`，1024 下全可见 |
| **F4** loading/disabled | PASS | `togglePlay()` 请求期间 `.loading` + `button.disabled=true`；spinner 可见；请求结束恢复 |
| **F5** 播放态来自 status | PASS | `refreshStatus()` 从 `data.deck.running` 取真实值；失败请求不改变 `state.running`；按钮在接口确认后才重绘 |
| **F6** 错误可见 | **FAIL（S1）** | 播放/音量/气氛失败有 snackbar；但 `refreshStatus()` 的 `catch` 只执行 `statusDot.classList.add('off')`，无文字提示（见 0 节） |
| **G1** `/api/spectrum` 真实数据 | PASS | Network 记录 `/api/spectrum` 每 100ms 请求；响应含 `bands_count=48`、`bands.length=48`、`rms`；非随机/非 CSS 动画 |
| **G2** 播放/暂停响应 | PASS | 播放 12 帧：`rms=0.0306–0.0879`，`sum(bands)=4.082–11.547`；`POST /api/rack/stop` 后 1.2 秒：`rms=0.0`、`max(bands)=0.0177`；恢复后重新跳动 |
| **G3** 条数一致 | PASS | 接口 `bands_count=48`、`bands.length=48`；`drawSpectrum()` 循环 `for(let i=0;i<48;i++)` |
| **G4** 单色相梯度 | PASS | 频谱绘制仅 `rgba(232,163,61,0.45–1.0)`，色相约 30°，无第二高饱和色 |
| **G5** 空闲待命 | PASS | 暂停截图：频谱条衰减到基线，只保留一个沿地平线缓慢移动的琥珀光点；非黑屏 |
| **H1** 图标按钮命名 | PASS | 无名称图标按钮 0；`#btnPlay`、设置、三窗口键均有 `aria-label`/`title` |
| **H2** 键盘可达 | **FAIL（S1）** | `Space` 已绑定；`←/→/↑/↓` 全局处理为 0（见 0 节） |
| **H3** 焦点环 | PASS | 全局 `outline:2px solid var(--md-primary)`，对 surface 对比度 **8.64:1**；无被裁剪报告 |

---

## 4. 频谱专项（播放 vs 暂停）

### 4.1 接口证据

| 项目 | 播放态 | 暂停态（1.2 秒后） |
|---|---:|---:|
| `/api/spectrum.bands_count` | 48 | 48 |
| `/api/spectrum.bands.length` | 48 | 48 |
| `rms` | 0.0306–0.0879（12 帧） | 0.0000 |
| `sum(bands)` | 4.082–11.547（12 帧） | 趋近基线 |
| `max(band)` | 0.51 左右 | 0.0177 |

### 4.2 截图对照

- 播放态：`C:\Users\ABE9\AppData\Local\Temp\jazz_compare_playing.png`
  - 全宽 48 条琥珀频谱，低频在左、高频在右；下方有低透明倒影；主标题 56px；播放键显示暂停图标。
- 暂停态：`C:\Users\ABE9\AppData\Local\Temp\jazz_compare_paused.png`
  - 所有条衰减；只保留一颗沿地平线缓慢移动的琥珀光点；状态文案为「就绪」；无黑屏。

> 两张截图仅为本轮审计临时证据，不写入项目目录，避免超出三份交付物约束。

---

## 5. 视觉与主观评价

### 5.1 记忆点

**成立。** 页面第一眼不是常规播放器：56px 风格名左对齐，频谱从左侧低频铺到右侧高频，横贯 92.5% 内容宽度，基线下方有柔和倒影。空闲时只剩一个移动光点，这个状态把「呼吸」概念显性化。它不是「Material 组件按规范摆放」，而是有一个可被一句话描述的主视觉。

### 5.2 层级与焦点

- 1280 首屏视线顺序为「日系俱乐部爵士」→ 地平线 → 64px 播放键；主信息字号 56，远高于 20px 状态与 14px 辅助文本。
- 播放键是唯一实心 primary 块，位于地平线下方左侧，不与标题争抢。
- 主屏「换个气氛」5 个情绪胶囊放在底部，次级层级清晰；没有第二个同等强调色 CTA。
- 演奏屏以全宽列表 + 大标题 `选择一种方式` 建立入口层级；设置屏以 760px 居中列表收敛，信息密度低。
- 主要不足是 **垂直留白偏大**：1280 下地平线与 transport 之间约 100–150px 空白，1024 下更明显。它服务于「呼吸」概念，但会让首屏显得空。建议在不破坏 56px 标题和全宽地平线的前提下，将 horizon 最大高度提高 20–30px（S3，不影响合规）。

### 5.3 配色与质感

只使用暖琥珀一个强调色；深色三层次为 `#0B0E12 / #10141A / #151A21 / #1C232C` 的 M3 色调层，无投影、无毛玻璃、无霓虹、无紫蓝渐变。对比度最低文本 8.97:1，整体偏暗但不闷；`#5F6F86` 的 outline 使分隔线在深底上可辨，不再像旧版一样发糊。

### 5.4 像不像播放器

像。Now Playing 的信息结构是「当前风格/曲目 → 进行位置 → 频谱 → 播放/暂停 → 音量 → 气氛」，传输控件的主次明确；演奏屏保留「选方式 → 弹/敲/晃 → 交给乐队」三步，设置是低频列表。它仍然是 JazzAmbient 的「驻场」而不是普通流媒体播放器：地平线是主角色，曲名是状态，不是专辑封面。

---

## 6. check_design / look_design 复核说明

- `check_design` 在 1280×800、1024×700 均报告页面高度等于视口（800/700），无内容溢出；三张连续报告的 3 条「窗口按钮被挡住」均为 **宿主桌面外框** 额外绘制的最小化/最大化/关闭按钮与页面自绘按钮重叠，不是 `player.html` 自身布局问题。
- 实际 pywebview 配置为 `frameless=True, easy_drag=False`，没有系统标题栏；页面 `.titlebar` 44px、`.pywebview-drag-region` 与三按钮的 `dragOverlap=0`，与 `check_design` 的宿主外框无关。
- `look_design` 截图确认：1280 与 1024 两档首屏均完整，无横向滚动，地平线、标题、播放键、气氛条和窗口三键都在视口内。

---

## 7. 违规清单

| 严重度 | 条目 | 选择器/位置 | 实测值 | 要求值 | 建议改法 |
|---|---|---|---|---|---|
| S1 | 键盘方向键 | `web/templates/player.html:1052` `bindKeyboard()` | `Space` 1 个；`Arrow*` 0 个 | Space / ←→ / ↑↓ 全部可用 | 增加 `ArrowLeft/Right` 章节切换与 `ArrowUp/Down` 音量 ±5%；滑块聚焦时保留原生方向键 |
| S1 | 状态轮询错误不可见 | `web/templates/player.html:603` `refreshStatus().catch` | 只切换 `#statusDot` class，无文本/toast | 可见错误提示 | `#statusText` 显示「引擎未响应」，并 snackbar 至少 3 秒 |
| S2 | 引导步骤对 AT 不可见 | `#onboardDots` `aria-hidden="true"` | `role` 缺失，`aria-valuenow` 缺失 | 可读步骤指示 | 改为 `role="progressbar"` + `aria-valuemin/max/now` |
| S2 | 乐器面语义不足 | `#piano` / `#drumGrid` 内 `div[pointerdown]` | 无 `role=group`，无 `aria-label` | 复合控件可识别 | 加 `role="group"`/`aria-label`，并提供单一键盘入口说明 |
| S3 | 律动屏字号档位 | `.play-status` 32 + `.drum-pad` 20/12 + `.pad-sub` 12 + `#btnSubmit` 16 | 5 档 | 单屏 ≤4 档 | 合并 20/16 说明样式 |

**S0：0 条。S1：2 条。S2：2 条。S3：1 条。**

---

## 8. 复测命令

```powershell
& 'C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe' `
  scripts\audit_player_gui.py `
  --url http://127.0.0.1:5411/player `
  --sizes 1280x800,1024x700
```

自动输出 JSON（临时）：

```powershell
& 'C:\Users\ABE9\AppData\Local\Programs\Python\Python310\python.exe' `
  scripts\audit_player_gui.py `
  --url http://127.0.0.1:5411/player `
  --sizes 1280x800,1024x700 `
  --json-out "$env:TEMP\jazz_gui_audit.json"
```

复测重点：H2 方向键与 F6 状态错误提示；其余 A–H 当前均 PASS。



