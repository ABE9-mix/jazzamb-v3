# 手机 → 音乐合成 全流程审计（FLOW AUDIT）

> 审计对象：`F:\Audio\jazzamb-v3`（jazzamb-v3）
> 审计方式：**只读**。不改任何代码；不启停任何服务。语义验证用 `python -c` / 临时目录探针直接调 `jazzamb.engine.motif_bank`、`motif_server.MotifStore`（不加载模型、不碰 `data/motifs/current.json`）。
> 产出：本文件 + 附录 A 的可复现探针。

---

## 0. 审计基线（重要：审计期间代码正在被并行修改）

审计开始于 **2026-12-02 09:09**，本文件写于 **09:2x**。这期间工作树里有另一路改动在**持续写入**，因此必须先把"我在审哪一版"说清楚，否则行号会骗人。

| 基线 | 含义 | 依据 |
|---|---|---|
| **B0 = HEAD `72fcc2b`** | 已提交的版本。上一轮用户实际体验到的行为（`data/motifs/ms_v9.err` 最后一行时间 17:13:20 对应这一版）。 | `git log -1` |
| **B1 = 工作树（T0 快照）** | 未提交的 P5「素材消费 / 动作连续性」补丁：`motif_bank.py` +206/−23、`motif_server.py` +148、`serve.py` +60、`mobile.html` +214。 | `git status --porcelain` / `git diff --stat` |

T0 快照（行号以此为准）：

| 文件 | 行数 | 大小 | mtime | md5 |
|---|---|---|---|---|
| `serve.py` | 1800 | 79244 | 12-02 09:14:35 | `4A8C927D7CF302DE2CCD4A3C3D0EB759` |
| `motif_server.py` | 1284 | 54929 | 12-02 09:15:24 | — |
| `jazzamb/engine/motif_bank.py` | 854 | 33472 | 12-02 09:13:30 | `ADA38B3562CAD1AC5A11F2F69B190CDC` |
| `web/templates/mobile.html` | 2596 | 104336 | 12-02 09:19:35 | — |
| `web/templates/index.html` | 2344 | 119868 | 12-01 14:19:02 | 未改 |

**读法约定**：本文件里 `file:line` 是 T0 行号。若行号漂移，用每处引用的**锚点片段**（引号里的代码原文）`Select-String` 即可重新定位。B0/B1 行为不同的地方会显式标注。

**T0 的另一个事实**：5400 / 5401 **当前都没有在跑**（`Invoke-WebRequest` 127.0.0.1:5400、:5401 均"积极拒绝"；`Get-NetTCPConnection -LocalPort 5400,5401` 无监听）。所以本报告全部结论来自静态阅读 + 离线探针，没有"正在播的实例"可对照。**建议**：重启后按 §2 逐条复验一次（重启会把 B1 装进进程）。

**B1 在 T0 还不是可运行状态**：`mobile.html:1051` 引用了 `applyCommitAck`，该函数虽已存在（`mobile.html:2395`），但同一轮改动里 `flow-bar` 的 DOM/JS 仍在补；`motif_server._commit` 与本报告 §3-E 的落盘缺陷并存。审计按"语义是否正确、接线是否完整"来判，不按"此刻能否打开页面"。

---

## 1. 完整流程地图

主链路（happy path）：

```
[手机] GET :5401/mobile → WS 连接 → 发 mode → 录旋律/律动/姿态 → 按 ✓
   → :5401 写 data/motifs/current.json（committed_at）
   → :5400 MotifWatcher 1s 轮询 motif_digest → RebuildGate(150s 冷却/3s 去抖)
   → rebuild_whole_track（build_arrangement → Transformer/RAG → stems → 组装）
   → playback.stage + commit_at_next_bar → 下一小节线 5ms 交叉换版
   → 听到新编曲
```

### 阶段 0 · 进程托管

| 步骤 | 触发 | 数据/形态 | 落点 | 消费者 | 失败时 |
|---|---|---|---|---|---|
| 起 5400/5401 | `python studio.py` | 两个子进程 | — | — | 缺一个：手机能连 WS 但 `/engine/status` 全 404/502（`motif_server.py:957` 代理失败 → 竖栏"离线"） |
| 5400 启动即建 v1 | `serve.py:main`（`build_arrangement` → `_build_stems:947`；重建走 `rebuild_whole_track:1050`，其 `build_arrangement` 在 `1068`） | `ArrangementPlan` / stems WAV | `runtime.plan/rack/playback` | — | 生成慢（冷启 ~2 分钟）；此时 `player` **不 start**，只有 `/api/rack/start`(`serve.py:1703`) 或 `/api/deck/start`(`web/app.py:1031`) 才发声 |

管道：`studio.py:40`（serve 5400）、`studio.py:41`（motif 5401）。

### 阶段 1 · 手机打开页面

| 步骤 | 触发 | 数据/形态 | 落点 | 消费者 | 失败时 |
|---|---|---|---|---|---|
| GET `/mobile` | 手机浏览器 | 静态 HTML（无服务端渲染） | — | 浏览器 | `motif_server.py:1001` 读不到模板 → 404 |
| 首屏 tab | `location.hash` | `#melody/#rhythm/#sensor/#status` | `currentTab`（`mobile.html:852`） | 渲染 | hash 非法 → 回落 `melody`（`mobile.html:2579`） |
| 本地模式初值 | 脚本初始化 | 字符串 | `inputMode = "melody"`（`mobile.html:856`） | `setInputMode` | — |
| WS open | 自动 | `ws://HOST:5401` | — | — | 断线重连 + `outbox`（≤64 条，`send` at `mobile.html:988`） |
| **发 mode（写操作）** | `ws.onopen` | `{type:"mode", mode:inputMode}` | 服务端 `input_mode` | `active_input_mode` / `motion_is_live` | **打开页面就把服务端模式改成页面本地值**，见 §2-1 / §3-K |
| 拉快照 | `ws.onopen` | `GET :5401/motifs` | `localMelody` / `state.grid` / `serverCounts` | UI | 失败 → 静默（`.catch(()=>{})`，`mobile.html:1084` 附近） |

### 阶段 2 · 选输入模式

`setInputMode`（`mobile.html:879`）→ 先给旧模式收尾（`releaseAllPointers` / `stopSequencer` / `endTouch`）→ 发 `{type:"mode"}`（`mobile.html:888`）→ 服务端 `_mode`（`motif_server.py:519`）→ `handle` 尾部 `_touch`（`motif_server.py:315`）→ `_rebuild`（`motif_server.py:720`）→ `writer_loop` 0.2s 写盘（`motif_server.py:1075`）。

- **落字段**：`current.json.input_mode`
- **消费者**：`active_input_mode()`（`motif_bank.py:678`，仅 UI/状态展示）；B1 起 `mode_allows()`（`motif_bank.py:691`）**不再看模式**，只看内容有没有；`motion_is_live()`（`motif_bank.py:717`）**仍然硬绑 `input_mode=="sensor"`**。
- **失败**：未连接时 mode 进 outbox，重连补发；服务端重启后 `committed_at` 会丢（§3-D），mode 本身不丢。

### 阶段 3 · 录旋律

| 步骤 | 触发 | 数据 | 字段 | 消费者 |
|---|---|---|---|---|
| 首次按键 | `pressKey`（`mobile.html:1357`） | `{type:"transport",action:"start",target:"melody"}`（`1365`） | **清空** `melody_notes`（`motif_server.py:527` 起） | — |
| 按下 | pointerdown | `note_on` ch1 + `quantize` | `active_notes[(ch,note)]`（`_note_on:324`） | — |
| 抬起 | pointerup | `note_off` | `melody_notes[]`（`_close_note`） | `_rebuild`（`720`）派生 |
| 派生 | 每个 touch | — | `melody.{notes,pitch_sequence,intervals,rhythm,contour,note_count,bars,range,velocity_mean}` | `melody_snapshot`（`motif_bank.py:354`）→ `get_motif_theme`（`388`）→ `lead.generate_lead`（`lead.py:981`） |

**关键限制**：生产路径里 `get_motif_theme` 只在 `arrangement.py:419-431` 的 **RAG 兜底**分支被调用（`lead = generate_lead`，`arrangement.py:428`）；`serve.py:995` 把 backend 固定成 `"transformer"`，所以**模型正常时用户旋律根本不进曲**（§3-G）。

**失败**：页面刷新后 `melodyTakeStarted=false`，再按一个键即清空服务端已录旋律（B1 用"水合成功才置 true"缓解，`mobile.html:1102`；`/motifs` 拉到空旋律时仍会清）。

### 阶段 4 · 录律动

| 步骤 | 触发 | 数据 | 字段 | 消费者 |
|---|---|---|---|---|
| 点格 | `toggleStep`（`mobile.html:1588`） | `note_on/note_off` ch10 + `step` + `bars`（开→`note_on`，关→`note_off{remove:true}`） | `rhythm_events[(note,step)]`（`_drum_hit:408`） | — |
| 打击垫 / 走带 | `pads` / sequencer | 同上 | 同上 | — |
| 派生 | 每个 touch | — | `rhythm.{events,tracks,step_pattern,note_count,bars}` | `get_rhythm_pattern`（`motif_bank.py:454`）→ `render_drum_events/render_bass_events`（`rhythm.py:524-531`） |

**失败**：`_step_from_msg`（`motif_server.py:398`）在缺 `step` 时用 `beat` 推导，而 `transport_t0_ms` 只在 `target in ("melody","all")` 时重置（`_transport:527` 起）——纯律动会话里第一个鼓点会被归到 step 0，后续靠 `step % (bars*16)` 回绕（`398` 附近）。

### 阶段 5 · 姿态（触摸板 / 传感器）

`motion_sample`（`mobile.html:1932`）→ `_motion_message`（`motif_server.py:456` 起）：3 秒环形缓冲、0.2s 节流 → `motion_features.extract_features` → `motion{...params}`；`sensor`/`cc` → `sensor.{density,tension,updated_at}`。

- **消费者**：`rhythm.py:483`（`motion_is_live` 门控，缺一不可）／`lead.py:934`、`lead.py:947`（**无任何门控**，§3-F）。
- **失败**：不在 `sensor` 模式 → `motion_is_live=False` → 鼓不吃；但 lead 照吃旧值。

### 阶段 6 · 按 ✓

| 步骤 | 触发 | 数据 | 落点 | 消费者 | 失败时 |
|---|---|---|---|---|---|
| 手机侧 | `commitNow`（`mobile.html:2414`） | `{type:"commit",target,force,note_count,hits,quantize,bpm,bars}`（`2434`） | — | — | 断线 → 进 outbox，提示"确认已暂存"（`2445`） |
| 空动机拦截 | 本地计数为 0 | 5s 内二次确认才 `force`（`2422`） | — | — | 首按只提示，不发 |
| 服务端 | `handle`（`motif_server.py:275`）→ `_commit`（`600`） | — | `_committed_at`、`commit_ack` | `motif_digest`（`motif_bank.py:332`） | 空内容 → `accepted=false` |
| 回执 | WS `state` | `{commit:{seq,accepted,queued,wait_sec,...}}` | 手机 `applyCommitAck`（`2395`） | 页面三阶段提示 | — |
| **落盘** | `writer_loop`（`motif_server.py:1075`） | 仅在 `dirty` 时写 | `current.json` | `motif_digest` | **B1：commit 不再置 `dirty` → 不写盘**（§3-E，P0） |

### 阶段 7 · 引擎收到 → 重建

| 步骤 | 触发 | 数据 | 落点 | 消费者 | 失败时 |
|---|---|---|---|---|---|
| 监听 | `MotifWatcher`（`serve.py:1021`，1s） | `motif_digest()`（sha1(`committed_at`)[:8]） | `last_digest` | — | 首轮只记基线不触发（`1031` 起：`previous is not None`） |
| 回调 | digest 变化 | `True` | `make_motif_handler`（`serve.py:1246`） | — | — |
| 闸门 | `evaluate_rebuild`（`serve.py:1180`） | `motif_changed` | `GATE`（`serve.py:443`，150s/3s/0.25） | — | 冷却中 → `pending`，`GatePump`（`1254`）0.5s 后补跑一次 |
| 重建 | 放行 | `MusicalParams` | `_run_rebuild`（`serve.py:1152`）→ `_describe_motif_source`（`488`）→ `rebuild_whole_track`（`1050`） | — | 异常 → `_synth_fail`（`558`），旧版继续播 |
| 素材 | `build_arrangement` | `ArrangementPlan` | `_build_stems`（`947`，缓存 key 见 `stem_cache.py:728`） | Transformer / RAG | 缓存命中直接复用 WAV |
| 状态 | — | `_synth_begin/ready`（`543`/`551`） | `/api/synthesis/status`（`656`） | WebUI 1.5s 轮询 | — |

### 阶段 8 · 换版 → 听到

`rebuild_whole_track`（`serve.py:1050`）→ `playback.stage(version)` + `playback.commit_at_next_bar()`（`1106`/`1413` 一带）→ 小节线 5ms 等功率交叉 → `RackPlayer._adopt`（`serve.py:1361`）把 `plan/cond/timbre` 挂上 → `/api/status` 的 `current_bar/active_params` 与耳朵一致。

**失败**：`staged/committed` 失败 → 保持旧版（`serve.py:1111` 的日志），UI 无感。

---

## 2. 动作连续性检查（逐条）

> 每条都给"用户会怎么感觉"，以及 T0/B0 下的真实行为。★ = 用户最容易说"我做了 A 但系统不按预期反应"。

### 2-1 ★ 打开页面必须先选模式吗？不选直接弹琴会怎样？

- **不必选**。默认 `melody`：`mobile.html:856`（本地）、`motif_server.py:147`（store 初值）、`motif_bank.py:686`（读不到时回落 `melody`）。
- 打开即"选中"：`ws.onopen` 直接发 `{type:"mode",mode:"melody"}`（`mobile.html:1027`），服务端 `_mode`（`519`）落盘。所以服务端模式**永远被页面本地值覆盖**，不存在"服务端有记忆、页面跟随"。
- 直接弹琴：`note_on` ch1 → `_note_on`（`324`）→ 进 `melody_notes`，一切正常。手机侧 `inputAllowedForMode`（`mobile.html:971`）在 `melody` 模式下放行 ch1、拦掉 ch10/`cc`/`motion`。
- **真正的坑**（§3-K）：页面刷新后 url 若是 `#status`/`#rhythm`，`inputMode` 仍是 `melody`（`856` 只在脚本初始化时赋值；`showTab("status")` 不会改 `inputMode`，`mobile.html:892`）→ 一条 `mode:melody` 打上去 → **姿态模式的实时性判定（`motion_is_live`）立刻失效**，鼓不再随动作变化，而引擎没有任何提示。

### 2-2 ★ 从「旋律」切到「律动」：已录的旋律还在吗？还会被用吗？UI 提示了吗？

- **还在**。切模式只改 `input_mode`（`motif_server.py:519`），不动 `melody_notes`。
- **还会被用**（B1）：`mode_allows`（`motif_bank.py:691`）按内容判定，`get_motif_theme` 与 `get_rhythm_pattern` 可以同时为真；实测见附录 A-1（三种模式下 `theme?/rhythm?` 全为 True）。
- **B0 不是这样**：B0 的 `mode_allows` 是严格互斥（`melody` 只放行旋律、`rhythm` 只放行律动、`sensor` 全挡）→ **这就是原矛盾 A：切到律动加鼓再按 ✓，旋律被整段丢弃**。B1 已修好消费端。
- **UI 提示**：B0 无任何提示。B1 加了 `announceModeSwitch`（`mobile.html:870` 一带）"已切换：旋律 → 律动（旋律动机仍保留）" + 竖栏模式名右侧 ●/○（`updateRailStash`，`mobile.html:835`）。**注意**：`●/○` 取的是"本机计数与服务端计数取大者"（`melodyCountNow`，`819`），不是"引擎真的在用"。

### 2-3 切到「姿态」后，之前录的旋律/律动还会被引擎使用吗？

- **B1：会**（内容存在即消费，与模式无关）。`sensor` 模式下 `mode_allows("melody")` 仍为 True。
- **B0：不会**（`sensor` 全挡）。
- 但 UI 上写了"姿态只调节奏参数，不提交旋律/律动"（`mobile.html:870`）——**这句只在 B0 成立**；B1 下用户切到姿态、录的动作仍会通过 `motion` 调制，而之前录的旋律/律动也仍参与，文案与事实相反。
- 另外 `get_sensor_modulation`（`motif_bank.py:774`）没有任何模式/新鲜度门控：切到任何模式，`sensor.density/tension` 只要在 json 里就继续生效（实测 A-3：3 小时前的值照样返回）。

### 2-4 ★★ 录完不按 ✓ 直接改风格：新录的内容会不会被"顺带"用上？

**会。原矛盾 B 成立，且在 B1 里仍然成立（只修了读端，没修写端）。**

- `motif_digest`（`motif_bank.py:332`）确实只哈希 `committed_at`：实测 A-4，改内容不改 digest（`a39d900d / a39d900d`）。
- 但"重建时读什么内容"是另一回事：`get_motif_theme` → `melody_snapshot`（`354`）→ `_block_of`（`195`）优先取 `committed` 块；**而 `motif_server` 从来不写 `committed` 块**（全仓 grep 没有任何 `"committed"` 键写入；`_rebuild` 743 行的 data 里只有 `committed_at`）→ `_block_of` 永远回退 live。
- 实测 A-2/A-5：`motif_source()` 恒为 `live`；`get_motif_theme` 读到的就是"边录边变"的 live 内容。
- 所以真实链路是：改风格 → 重建 → 此刻 live 里的**未确认**音符被采用。用户感觉"我没按 ✓，它却把我刚才乱弹的东西编进去了"。
- 更糟的是 §3-E：✓ 本身不落盘，于是"按 ✓ 不生效、乱弹一个音却生效"——两件事叠在一起，现象极难归因。

### 2-5 ★★ 按 ✓ 之后 150s 内再按：发生什么？用户看得到吗？

- 服务端（`serve.py:443` `GATE = RebuildGate(cooldown_sec=150.0, ...)`；`rebuild_policy.py:335`）**不丢弃**，记 `pending`（`pending_kind="motif"`）。
- `GatePump`（`serve.py:1254`，0.5s）在冷却结束后用 `pending_reason` 补跑一次（`make_pump_tick`，`1217`）——注意它是**一次性消费**（先 `clear_pending` 再问闸门），所以不会无限重建。
- **用户看得到吗**：B0 只有 WebUI 合成面板的小字"冷却 88s · 重建已排队"（`index.html:1447-1453`），手机端**完全没有**。B1 手机加了"已排队，将在 N 秒后开始准备"（`mobile.html:2406` `startQueued`），方向对。
- **但两份冷却账各算各的**（§3-J）：手机本地按自己的 `COMMIT.lastAt` + `engineState.cooldownSec`（`2428-2432`）估，`motif_server._commit` 又按自己的 `COOLDOWN_SEC=150` + `last_commit_epoch`（`motif_server.py:69`、`600` 起）判，`serve.GATE` 再按自己一份。三者只要有一处偏（例如期间发生过一次参数重建），就会一边说"已排队"、一边立刻放行，或者反过来。

### 2-6 ★ 按 ✓ 后能不能继续弹？继续弹会不会影响正在播放的版本？

- **能弹**。但有两个后果：
  1. 正在播的版本不受影响（换版只在小节线，`rebuild_whole_track:1050` 的 `commit_at_next_bar`）；
  2. **下一次任何重建会采用你"确认之后"弹的音**（§2-4）。而且 B1 里 ✓ 不落盘，所以"下一次重建"往往就是"下一个音符触发的那次"（实测 A-5：`[B]` 按 ✓ 后 digest 不变；`[C]` 弹 3 个音后 digest 从 `71f8e797` → `35d3c912`，主题从 3 音变 6 音）。
- 另外：`_flush_active`（`motif_server.py:672`）对**仍按住**的音用 `duration = q*2` 收尾（`683`），所以"按住不放再按 ✓"会得到比实际短/长的时值，且 `source` 记成 `"auto"`。

### 2-7 ★★ 引擎 ▶/⏸ 与 WebUI 的开始/暂停是同一状态吗？

**不是同一份状态，是两份（strictly 三处视图）。**

| 位置 | 读什么 | 写什么 |
|---|---|---|
| 手机竖栏 ▶/⏸ | `GET :5401/engine/status`（`motif_server.py:957` 代理 5400）→ `running` | `POST /engine/start|stop`（`989`）→ 5400 `/api/rack/start|stop` |
| WebUI 顶部状态条 / 播放键 | `GET /api/status` → `deck.running` → **`DebugState.running`**（`web/app.py:641`，且被 `_decorate_deck_payload:553` 强制改写） | `POST /api/deck/start|stop`（`web/app.py:1031/1037`）→ `state.start_deck()/stop_deck()` |
| `/api/synthesis/status` | **`runtime.player.running`**（`serve.py:656` 内 `playing`） | 只读 |

- `/api/rack/start`（`serve.py:1703`）只做 `player.start()` + `state.running = True`，**不调用 `state.start_deck()`**：`_bar_started`、`_last_tick`、`deck_start_count`、`_deck_loaded`、日志全不更新。
- `/api/rack/stop`（`1710`）只 `player.stop()` + `state.running = False`，**不走 `state.stop_deck()`**：位置冻结（`_frozen_positions`）、`switch_pending` 清理都不做。
- 结果：手机点 ▶ → `state.running=True` 但 deck 内部没"启动过"；WebUI 点暂停 → `stop_deck()` 会顺手冻结位置 → 两边对"刚才停在哪"的理解不同。**同一时刻可能：手机显示 ▶ 运行中、WebUI 合成面板显示"已暂停"**（因为一个读 `player.running`、一个读 `state.running`）。

### 2-8 手机关掉页面/断网：引擎继续用最后的动机吗？重连后状态同步吗？

- **继续用**：引擎侧只看 `current.json` 文件（`motif_digest`/`load_current`），与连接无关。
- 断连时服务端做一次收尾：`handler` 的 `finally` → `store._flush_active(short=True)`（`motif_server.py:1071`），把仍按住的音按 `q` 收尾入 `melody_notes`；`drop_motion_client`（`motif_server.py:514`）清缓冲。
- **重连同步**：`fetchMotif()`（`mobile.html:1084`）→ `hydrateFromServer`（`1091`）。B1 改成"只补齐不清空"（`1100`），并用服务端 `input_mode` 尝试恢复 tab（`1126`）——但**顺序是错的**：`ws.onopen` 先发 `mode`（`1027`）再 `fetchMotif`，服务端此刻的 `input_mode` 已经被页面本地值覆盖，所以"按服务端恢复"读回的一定是自己刚写进去的值，等于没恢复（§3-K）。
- 断网期间的操作会进 `outbox`（≤64，`send:988`）并在 `flushOutbox`（重连时）补发：**补发的是旧时间戳的 `note_on`**，服务端 `_beat_from_msg` 用 `ts` 推 beat，可能一次性灌进一串位置错乱的音。

---

## 3. 功能/逻辑矛盾清单

格式：**现象 → 证据 → 影响 → 建议**。标注 `B0`/`B1`/`两者`。

### A. 模式互斥丢素材（原矛盾 A）——**B0 成立；B1 已修消费端，残留 2 处**

- 证据（B0）：旧 `mode_allows()` 是严格互斥——`melody→role=="melody"`、`rhythm→role=="rhythm"`、其余 `False`（`scripts/patch_mode_isolation.py` 注入的就是这套语义，B0 源码同）。
- 证据（B1）：`motif_bank.py:691` 改为按内容存在性；实测附录 A-1 三模式下 theme/rhythm 均可用。
- **残留 1**：`motion_is_live()`（`motif_bank.py:717`）仍要求 `input_mode=="sensor"` → "姿态"变成"必须停留在姿态 tab 才有效"的隐式约束。
- **残留 2**：手机每次开页面都把 mode 覆盖成本地值（`mobile.html:1027`）→ 上面那条约束随时被意外关掉。
- 影响：用户切到律动加鼓、回旋律听，鼓型突然消失/出现，无法解释。
- 建议：见 §5 P1-1、P1-4。

### B. ✓ 没有"冻结快照"语义（原矛盾 B）——**两者都成立（B1 只做了读端）**

- 证据：`motif_bank._block_of:195` 优先 `committed` 块；`motif_consumption:265` 汇报 `source`；**但 `motif_server.py` 全仓没有写入 `committed` 的地方**（`_rebuild` 的 data 组装在 `motif_server.py:750` 起，只有 `committed_at`）。实测 A-2：`source=live`。
- 影响：确认后继续弹 → 下一次重建采用未确认内容；"✓ 才生效"不成立。
- 建议：§5 P0-3（写端补快照），并让 `serve.motif_status_payload` 同时暴露快照视图（P1-3）。

### C. `current.json` 有 `committed_at` 但没有素材 → 静默回退默认编曲（原矛盾 C）——**B0 实证；B1 半修**

- 证据（现场）：`data/motifs/current.json`：`committed_at=2026-12-01T17:13:20.347+08:00`、`melody.note_count=0`、`rhythm.note_count=0`、`stats.cleared_at=17:13:18.922`——**先清空、2 秒后按 ✓**。
- 证据（日志）：`data/motifs/ms_v9.err` 尾部 `17:13:18 客户端连接…断开` → `17:13:20 客户端连接…[WARNING] 确认时间落盘失败: name 'MOTIF_FILE' is not defined` → 断开。这两次连接正是 `serve.py:_motif_ws_send`（`200`）每次开一条 WS 发 `panic` / `commit`。
- 影响：`load_current` 返回合法 dict（所以"文件有效"），但 `get_motif_theme`/`get_rhythm_pattern` 都返回 None → 引擎照常跑，用的是默认编曲。用户："我确认了，可是听起来跟我弹的没关系。" B0 的 UI 一个字都不说。
- B1：`_commit` 增加空动机拦截（`motif_server.py:600` 起，`accepted=false, reason=empty`），`serve._apply_motif_source`（`505`）会把 `motif_empty` 写进 `_synthesis_state`（`serve.py:460-463`），**但 `index.html` 与 `mobile.html` 都还没有消费这个字段**。
- 建议：§5 P1-3 + UI 一行提示。

### D. `committed_at` 不持久化：NameError，重启即丢，并误触发整曲重建——**两者都成立**

- 证据：`motif_server.py:578`/`589` 用模块级 `MOTIF_FILE`，而模块只定义了 `DEFAULT_MOTIF_FILE`（`62`）；`MOTIF_FILE` 全文件无定义。日志实证：`确认时间落盘失败: name 'MOTIF_FILE' is not defined`（ms_v9.err 17:13:20）。侧车 `data/motifs/committed_at.json` 不存在（目录列表已确认）。
- 后果链（实测 A-6）：重启后 `_committed_at` 缺失 → 第一条 touch（手机重连发的 `mode`）→ `_rebuild` 写 `committed_at: null` → digest 从 `7f0fec03` 变回 `71f8e797` → `MotifWatcher` 判"动机变了" → **一次 ~2 分钟的整曲重建**，用户什么也没做，且 `✓` 的历史被抹掉。
- 影响：每次重启后的第一件事就是"莫名重编一次"；`motif_server.py:574` 附近的注释正是为了防止这个，但功能从未生效。
- 建议：§5 P0-2。

### E. ★ P0 回归：按 ✓ 既不落盘也不触发重建（B1 新引入）

- 证据：`handle` 的 commit 分支 `return self._commit(msg)`（`motif_server.py:308-310`）**跳过了函数尾部的 `self._touch()`（`315`）**；`_commit` 内部只在 `_flush_active()` 有挂音时才 touch（`_flush_active:689-690` 的 `if count:`）。
- 实测 A-5：录 3 音（已抬指）→ 按 ✓ → 回执"已提交"，但 `store.dirty = False`、文件 `committed_at` 仍为 `None`、`digest` 仍 `71f8e797` → **`MotifWatcher` 无变化可看 → 不重建**。
- 只有"按 ✓ 时还按着琴键"才会 touch 落盘（因为 `_flush_active` 里有 `if count`）。
- 影响：最常见的手势（弹完、松手、按 ✓）**完全无效**，而 B1 的手机端会明确显示"已提交 · 准备中"（`mobile.html:2451`）——**UI 说得越确定，越难排查**。
- 附带：即使 `_touch()` 补上，`_commit` 里 `self._committed_at = iso_now()` 之后的 `_rebuild()` 才会把 `committed_at` 写进 `data`；顺序必须是"先设 → 再 touch"。
- 建议：§5 P0-1。

### F. motion / sensor 门控不对称：lead 无门控，rhythm 有——**两者都成立**

- 证据：`rhythm.py:483` 用 `_mb.motion_is_live(max_age_sec=15.0)` 才取 `get_motion_features()`；`lead.py:934` 直接 `get_motion_features()`，`lead.py:947` 直接 `get_sensor_modulation()`。
- 实测 A-3：`input_mode=melody` + 3 小时前的 `motion` → `motion_is_live()=False`，但 `get_motion_features().params={"density":0.9,"tension":0.9}`，`get_sensor_modulation()={"density":0.93,"tension":0.88}`。
- 影响：一次"姿态"体验会永久改写 lead 的密度/张力（`lead.py:941-943` 直接 `dataclasses.replace`），直到 `panic`/`_panic`（`motif_server.py:560`）清 `sensor`/`motion`。用户："我什么都没动，旋律怎么一直这么密。"
- 建议：§5 P1-1。

### G. ★★ 用户旋律被 Transformer 覆盖：只在 RAG 兜底生效——**两者都成立（最伤"我弹了但听不出来"）**

- 证据：`serve.py:995` 固定 `backend="transformer"` → `arrangement._base_events:410` → `if role == "lead"`（`419`）先 `_transformer_voice`（`421`）；只有它返回 `None`（空/过稀疏）才 `generate_lead`（`428`）→ 才 `get_motif_theme`（`lead.py:981`）。`_transformer_voice:316` 只在 `full` 为空或事件数 `< bars*MIN_EVENTS_PER_BAR` 时返回 None。
- 律动是"半个"存活：drums/bass 走 Transformer 后还有 `_gap_fill`（`372`）→ `_rag_rhythm`（`359`）→ `generate_rhythm_harmony` → `get_rhythm_pattern`（`rhythm.py:524`），但**只填模型没覆盖的小节**。
- 影响：模型可用时，`get_motif_theme` 基本不会被调用；用户录的旋律听不出来，但日志里一切正常。这是"整条链路都通、结果却不对"的典型。
- 建议：§5 P0-4。

### H. 三处 running / 两套启停 API——**两者都成立**

见 §2-7 与 §4。证据：`serve.py:1703/1710`（rack）、`web/app.py:769/795`（deck）、`web/app.py:553`（`_decorate` 强制）、`serve.py:656`（synthesis 用 `player.running`）、`motif_server.py:957`（手机用 `/engine/status`）。
影响：任何一处独立操作，另外两处显示不同；"我按了暂停，为什么状态条还在播"。

### I. ✓ 的 `target` 语义是假的——**两者都成立**

- 证据：手机发 `target: currentTab`（`mobile.html:2434`），服务端 `_commit` 只把它写进回执文案（`motif_server.py:600` 起 `target` 仅用于 `LOG`/`commit_ack`），实际行为是"提交全部（melody+rhythm）+ 写一个全局 `committed_at`"。
- 另外 `inputAllowedForMode`（`mobile.html:971`）对 `commit` 直接 `return true`，所以**在"连接"tab 按 ✓ 也会提交并触发重建**（B1 的空动机拦截只看计数，不看 tab）。
- 影响：用户以为"我在律动页确认的是鼓"，实际连旋律一起确认；在设置页误触 ✓ 也会重编。

### J. 冷却三本账——**两者都成立**

- `serve.GATE`：`cooldown_sec=150`（`serve.py:443`）+ `last_rebuild_at`（`rebuild_policy.py:335`）。
- `motif_server`：`COOLDOWN_SEC=150`（`motif_server.py:69`）+ `last_commit_epoch`（`600` 起）。
- 手机：`COMMIT.lastAt` + `engineState.cooldownSec`（`mobile.html:2428-2432`）。
影响：提示与实际不一致（"还剩 90s"其实立刻放行，或反之）。建议：只留 `serve.GATE` 一份，其余两处读 `/api/synthesis/status.cooldown_remaining_sec`（§5 P2-3）。

### K. ★ 重连时"按服务端恢复模式"是空操作——**B1 新引入**

- 证据：`ws.onopen` 先 `send({type:"mode"})`（`mobile.html:1027`），随后才 `fetchMotif()`（`1084`）→ `hydrateFromServer(..., reconnected)` 里"按服务端 `input_mode` 恢复"（`1126`）。此刻服务端值已被自己覆盖（`_mode:519` 立即改内存，`/motifs` 读的就是内存快照 `snapshot:788`）。
- 影响：`motion_is_live` 依赖 `sensor` 的地方全部失效；`sensor` tab 刷新后动作不再影响鼓。
- 建议：§5 P1-4。

### L. 面板看 live、引擎看快照/将来会看快照——**B1 引入（半修造成的两套账）**

- 证据：`serve.motif_status_payload:126` 直接读 `data["melody"]` / `data["rhythm"]`（`130-131`），不看 `committed`；而 `motif_bank` 已优先 `committed`。B1 的 `melody_snapshot` docstring 明确说要避免"UI 看 live、引擎吃快照"，但 WebUI 面板这条数据源没跟着改。
- 影响：一旦 P0-3 落地，面板会显示"旋律 8 音"，引擎实际用快照里的 3 音。
- 建议：§5 P1-3。

### M. 其它已核实的小断裂

| # | 现象 | 证据 | 影响 |
|---|---|---|---|
| M1 | 量化按钮发未定义消息 | `mobile.html:2501` 发 `{type:"quantize"}`；`handle`（`motif_server.py:275-312`）无该分支 → 实测 A-7 回 `{"type":"error","message":"未知消息类型: quantize"}` | 控制台一直报错；且只能 `1/16 ↔ 1/8T`，永远选不到 `1/16T`（`motif_server.quant_step:128` 支持它） |
| M2 | 竖栏"力度"是读数，不是控件 | `mobile.html:734` 是 `<div class="rail-meter">`，无事件；只有 `setVelocityDisplay` 写值（`mobile.html:1346`） | 用户以为能调力度，实际不能 |
| M3 | 首次按键清空旧 take | `mobile.html:1365` → `_transport` start melody 清 `melody_notes`（`motif_server.py:527`） | 刷新页面后弹一个音，服务端已录旋律被清，而 `committed_at` 不变 → 恰好制造矛盾 C |
| M4 | 缓存 key 用 digest 代理内容 | `stem_cache.py:728` `merged = dict(motif=motif_digest_soft())`；`motif_digest` 只看 `committed_at` | 快照修好后仍会"同 key 不同内容"（重启丢 `committed_at` 时）或"内容变了 key 不变" |
| M5 | 文件读失败 → digest 变空串 | `motif_bank.py:332` `except: return ""` | 瞬时读失败会让 digest 跳变并触发重建；150s 冷却能挡住大部分，但会顶掉用户真正的 ✓ |
| M6 | WebUI 面板每次刷新都探 5401 `/health`（1.5s 超时） | `serve.py:115` `_fetch_motif_health`；`motif_status_payload:126` 每次调用 | 5401 挂掉时 WebUI 面板 1.5s 才回，叠加轮询会明显卡 |
| M7 | 姿态/CC 残留无 TTL | `_is_expired`（`motif_bank.py:153`）默认 `JAZZAMB_MOTIF_TTL=0`（不过期）；`sensor`/`motion` 只在 `_panic` 清 | 旧数据永久参与生成（与 F 叠加） |

---

## 4. 状态一致性矩阵

同一份"状态"被几处维护、来源是否不同：

| 状态 | 手机竖栏 | 手机 tab 内部 | WebUI 状态条 | WebUI 手机遥控器面板 | `/api/status` | `/api/synthesis/status` | `/engine/status`(5401) | `/api/motif/status` |
|---|---|---|---|---|---|---|---|---|
| 输入模式 | `railModeName`（本地 `inputMode`）`mobile.html:856/879` | 高亮 tab（`currentTab`） | 显示 `m.input_mode`（文件）`index.html:2011` | 同左 | — | — | — | 文件里的 `input_mode`（落盘延迟 ≤0.2s）`serve.py:136` |
| 旋律条数 | — | `localMelody` + `melodyCountNow`（取大）`mobile.html:819` | — | `m.melody.notes`（live）`index.html` | — | — | — | `data.melody.note_count`（live）`serve.py:150` |
| 律动点数 | — | `state.grid` 求和 | — | `m.rhythm.hits`（live） | — | — | — | `data.rhythm.note_count`（live） |
| 最后确认时间 | — | `lastCommitSeq`/`COMMIT` | — | `m.committed_at` | — | `reason` 里间接可见 | — | 文件 `committed_at` |
| 引擎在播 | ▶/⏸ 图标 ← `engineState.running` | — | `d.running` ← `state.running`（`web/app.py:641`，被 `553` 强制） | `deck.running ?? s.running`（`index.html:2040`） | `state.running`（`web/app.py:641`） | `runtime.player.running`（`serve.py:656`） | `player.running`（`serve.py:1717`） | — |
| 合成阶段 | "准备中 · 12/23"（B1） | — | `state` + 进度 | — | — | `state/stems_done/stems_total`（`serve.py:663`） | 合并自 synthesis（`motif_server.py:957` 起） | — |
| 冷却剩余 | 本地估算 | — | `cooldown_remaining_sec` 小字（`index.html:1448`） | — | — | `cooldown_remaining_sec`（`serve.py:669`） | 同上（合并） | `commit.cooldown_remaining_sec`（自己算） |
| motion 实时性 | — | 触摸板数值 | 面板 motion 卡 | 同左 | — | — | — | `data.motion`（无新鲜度标记） |

**会互相矛盾的字段（按危险度）**：

1. **`running`**：`state.running`（WebUI）vs `player.running`（synthesis/手机）——两条独立的写入路径（§3-H）。**必然可能不一致**。
2. **melody/rhythm 条数**：面板读 live（`serve.py:130`），引擎将读 `committed`（`motif_bank:195`）——B1 之后两套账（§3-L）。
3. **`input_mode`**：手机本地（`inputMode`）vs 文件（`/api/motif/status`）——打开页面即覆盖，重连"恢复"是空操作（§3-K）。
4. **冷却剩余**：三处各算（§3-J）。
5. **`committed_at`**：文件里有值，侧车里没有（NameError）——重启后两处都不对（§3-D）。
6. **motion 是否生效**：`motion_is_live`（rhythm 用）vs `get_motion_features`（lead 用）——同一份数据两种结论（§3-F）。

---

## 5. 优化建议（按优先级，标文件与风险）

### P0（不修就等于功能没做）

| # | 改什么 | 文件:行 | 做法 | 风险 |
|---|---|---|---|---|
| P0-1 | **✓ 必须落盘并触发** | `motif_server.py:308-310`、`600-670` | 让 commit 分支走 `self._touch()`：删除 `return self._commit(msg)`，改为 `reply = self._commit(msg)`，设完 `_committed_at` 后 `self._touch()`，再 `return reply`。或在 `_commit` 的 `return` 之前显式 `self._touch()`（**必须在 `_committed_at` 赋值之后**，否则 `_rebuild` 写不进新值）。 | 低（局部；`_touch` 幂等）。验收：抬指后按 ✓ → 文件 `committed_at` 变化 → `motif_digest` 变化（附录 A-5 的 `[B]` 应变成"变"） |
| P0-2 | **修 `MOTIF_FILE`** | `motif_server.py:578-586`、`589-597` | 改成 `Path(self.path).parent / self.COMMITTED_SIDECAR`（`self.path` 才是权威）。 | 低。验收：`data/motifs/committed_at.json` 出现；重启后 digest 不变 |
| P0-3 | **写端补 `committed` 快照** | `motif_server.py:600-670`（`_commit` 成功分支）+ `720-795`（`_rebuild` 的 `self.data` 组装在 `750`） | commit 时把当时的 `melody{notes,pitch_sequence,intervals,rhythm,contour,note_count,bars,range,velocity_mean}` 与 `rhythm{events,tracks,step_pattern,note_count,bars,steps_per_bar,bpm}` 深拷贝进 `data["committed"]`（含 `committed_at`、`bpm`）；`_rebuild` 用 `self.data.get("committed")` 原样带回。 | 中（schema 变更；`_block_of` 已兼容旧文件回退 live，可灰度）。验收：`motif_source()=="committed"`；确认后继续弹，`get_motif_theme` 不变 |
| P0-4 | **让 RAG lead 一定吃用户动机** | `arrangement.py:419-431` | 三条候选（按侵入度）：① `serve.py:995` 对含动机的会话临时用 `backend="rag"`（简单、但牺牲模型质量）；② `_base_events` 里若 `get_motif_theme()` 非空，则段 A 的 lead 由 `generate_lead` 生成并与 Transformer lead 做"主题替换"（A/A' 段换头，保留 B 的模型素材）；③ `MelodyPolisher` 增加"动机咬合"强约束。推荐 ②。 | 中高（涉及生成质量，需 A/B 听感验证 + `scripts/verify_bar_index.py` 回归） |

### P1（正确性与一致性）

| # | 改什么 | 文件:行 | 做法 | 风险 |
|---|---|---|---|---|
| P1-1 | lead 补 motion/sensor 门控 | `lead.py:931-955` | 用 `motif_bank.mode_allows("motion")`（B1 已提供，`motif_bank.py:691` 的 `role=="motion"`）包住 `get_motion_features()`；`get_sensor_modulation()` 同理加"新鲜度 ≤15s 且处于 sensor 模式"，否则回退无调制。 | 低（行为回退到"不乱改"，符合 rhythm 现有口径） |
| P1-2 | 统一 running | `serve.py:1703/1710` → 改调 `state.start_deck()/stop_deck()`；`web/app.py:551-566` 的强制覆盖改为"以 `player.running` 为准" | 让 `/api/rack/*` 复用 `DebugState` 的状态机（位置冻结、`switch_pending`、日志），`/api/status.deck.running` 只在拿不到 player 时兜底。 | 中（WebUI 多处读 `deck.running`，需同步改 `index.html:1722/2040`） |
| P1-3 | 面板分栏：live vs committed | `serve.py:126-197`（返回 `motif.source/melody_committed/rhythm_committed`）+ `index.html:2009` | 面板每个计数后面标"（已确认 / 录制中）"；`motif_empty` 为真时显式提示"已确认但没有素材 → 正在用默认编曲"。 | 低 |
| P1-4 | 修重连模式恢复顺序 | `mobile.html:1027` / `1084` | 先 `fetchMotif()`，在 `hydrateFromServer` 决定 `inputMode` 之后再发 `mode`；或在 payload 里加 `explicit:true` 标记，服务端只接受显式切换。 | 低 |
| P1-5 | 量化消息 | `motif_server.py:275-312`（新增 `quantize` 分支，改 `self.quantize`）或删按钮 | 建议两者都做：服务端接受 `{type:"quantize"}` → `self.quantize = qname`（校验 `1/16|1/8T|1/16T`）；手机循环加 `1/16T`。 | 低 |

### P2（体验与可维护）

| # | 改什么 | 文件:行 | 做法 | 风险 |
|---|---|---|---|---|
| P2-1 | ✓ 按 target 分块 | `motif_server.py:600` + `motif_bank._block_of:195` | 快照按 `melody`/`rhythm` 各带 `committed_at`；`target` 决定刷新哪一块；或退一步：✓ 只在内容 tab 显示（`mobile.html:2482` 加 `currentTab!=="status"`）。 | 中（`motif_digest` 也要跟着改成分块哈希） |
| P2-2 | 显式"新录音" | `mobile.html:1365` | 把"首键清空"改成独立按钮/长按；`transport start` 不再隐式清库。 | 低（用户习惯变更，需文案） |
| P2-3 | 冷却只留一份 | `motif_server.py:69/600`、`mobile.html:2428` | 手机端与 motif 侧都改成读 `/api/synthesis/status.cooldown_remaining_sec`；`motif_server` 只转发不判断。 | 低 |
| P2-4 | 手机端显示合成阶段 | `mobile.html:1198`（`fetchEngineStatus`） | 已合并的 `state/stems_done/stems_total/message`（`motif_server.py:923` `_pick_synth_status`）现在没被消费，接进竖栏 `engineInfo`。 | 低 |
| P2-5 | 竖栏"力度"变真控件 | `mobile.html:734` | 要么做成可拖（改 `state.velocity`，`pressKey` 用它做基准替代 `velocityFromPointer` 全权），要么改成纯文本标签去掉控件样式。 | 低 |
| P2-6 | 给 `sensor/motion` 加 TTL | `motif_bank.py:153` + `get_sensor_modulation:774` | 让 `_is_expired` 对 `sensor/motion` 生效（默认 30s），或统一走 `motion_is_live` 的时间判定。 | 低 |

---

## 附录 A · 探针与结果（可复现，只读）

脚本在 `F:\deepseek\evo\`（**不在项目内**，不污染仓库）：

- `_mb2.py`：`motif_bank` 语义（模式/快照/motion/digest）
- `_store_probe.py` / `_store_probe2.py`：`MotifStore`（commit 落盘/回执/重启）
- `_anchors.py` / `_final_anchors.py`：本文件全部 `file:line` 的定位脚本

### A-1 ~ A-4（`_mb2.py`，`JAZZAMB_MOTIF_FILE` 指向临时文件）

```
### A. mode 无关性                [melody]/[rhythm]/[sensor] 三模式下 theme?=True rhythm?=True
### B. committed 缺失 -> 回退 live  source=live  {'melody_notes': 6, 'rhythm_hits': 3, 'empty': False}
### C. 有 committed 块            source=committed  theme=用户动机·3音  rhythm hits=3
### D. committed 是空 dict        source=live      （边界：空 dict 视为没有快照）
### E. 空快照                     source=committed theme=None empty=True
### F. motion / sensor 门控        motion_is_live(3h old)=False
                                  get_motion_features().params={'density':0.9,'tension':0.9}
                                  get_sensor_modulation={'density':0.93,'tension':0.88}
### G. digest 只看 committed_at    内容变了 digest 变吗 = False
```

### A-5（`_store_probe2.py`，真实 `MotifStore`，临时目录）

```
[A] 录 3 音后 theme: MotifTheme(intervals=(4,3), name='用户动机·3音', ...)   文件 committed_at: None
[B] 按 ✓ 回执: 已提交 | dirty = False
    ✓ 之后文件 committed_at: None          ← 没落盘
    digest: 71f8e797                       ← 没变 → 不重建（P0）
[C] 确认后又弹 3 音（未再按 ✓）
    theme: MotifTheme(intervals=(4,3,5,2,2), name='用户动机·6音', ...)  ← 未确认内容被采用（矛盾 B）
    digest: 35d3c912                       ← 是"音符"触发了 digest 变化
[D] 150s 内再按 ✓: 已排队，将在 150 秒后开始准备 | queued = True
```

### A-6（`_store_probe.py` 场景 4：重启）

```
侧车文件存在? False
确认时间读取失败: name 'MOTIF_FILE' is not defined
重启后重新落盘的 committed_at: None
重启后 digest: 71f8e797     重启前 digest: 7f0fec03   ← 重启+重连 = 一次假重建
```

### A-7（量化消息）

```
{'type': 'error', 'message': '未知消息类型: quantize'}
```

### A-8 现场证据

`data/motifs/current.json`（12-01 17:13:20 写）：

```json
"committed_at": "2026-12-01T17:13:20.347+08:00",
"input_mode": "melody",
"melody": { "note_count": 0, "pitch_sequence": [], ... },
"rhythm": { "note_count": 0, "events": [], ... },
"stats": { "cleared_at": "2026-12-01T17:13:18.922+08:00", ... }
```

`data/motifs/ms_v9.err` 尾部：

```
17:13:18 [INFO] 客户端连接: ('127.0.0.1', 13443)（当前 1）
17:13:18 [INFO] 客户端断开: ('127.0.0.1', 13443)（剩余 0）
17:13:20 [INFO] 客户端连接: ('127.0.0.1', 1950)（当前 1）
17:13:20 [WARNING] 确认时间落盘失败: name 'MOTIF_FILE' is not defined
17:13:20 [INFO] 客户端断开: ('127.0.0.1', 1950)（剩余 0）
```

（两次连接 = `serve._motif_ws_send` 为 `panic` 与 `commit` 各开一条 WS；即"先清空、2 秒后确认"，正好制造矛盾 C。）

---

## 附录 B · 一句话总账

链路"通"在协议层（WS/HTTP/文件/闸门都齐），断在**语义层**：

1. **确认不等于生效**（P0-1 落盘 / P0-2 持久化 / P0-3 快照）；
2. **生效不等于听见**（P0-4：模型存在时用户旋律根本不进曲）；
3. **状态不等于真实**（P1-2：两条 running；P1-3：面板读 live、引擎读快照）；
4. **反馈不等于正确**（B1 手机端把"已提交"说得很确定，而服务端此刻可能什么都没写）。

先修 P0 四条，再复验 §2 的 8 个场景；P1 修完再做一次端到端听感对比（同一段旋律：有/无动机、RAG/Transformer 四个组合）。
