# RAG 多风格扩展设计（v8.0 · 2026-12-21）

目标：把 RAG 合成从 2 个风格（jp_club_jazz / us_swing）扩到 8 个风格，
并为每个风格补齐「和声进行 → 旋律主题 → 节奏声部 → 音色 → 护栏 → 映射」全链路。

## 新增 6 个风格

| id | 中文名 | BPM 范围（典型） | swing | 感觉 |
|---|---|---|---|---|
| `bossa_lounge` | 波萨诺瓦 | 88–118（100–112） | 0.0 | 巴西 Bossa Nova：16 分直网格、nylon 吉他切分、长笛主奏 |
| `modal_nocturne` | 调式夜曲 | 66–96（72–88） | 0.0 | 慢速 modal 爵士：长音铺底、留白多、疏朗 |
| `blues_shuffle` | 蓝调摇摆 | 92–132（104–124） | 0.66 | 12 小节 blues、三连音 shuffle、boogie/走低音 |
| `lofi_chill` | 慵懒 Lo-fi | 68–92（76–88） | 0.0 | 慢速 Lo-fi 爵士：慵懒 16 分鼓、电钢、软垫 |
| `latin_jazz` | 拉丁爵士 | 96–130（106–122） | 0.0 | 拉丁爵士：2-3 clave、tumbao 低音、铜管 |
| `soul_jazz` | 灵魂爵士 | 92–128（100–120） | 0.15 | 灵魂爵士：backbeat、风琴感、短句呼应 |

## 各模块必须补齐的入口

- `jazzamb/engine/harmony.py`
  - `PROGRESSION_POOLS[style]`：至少两个池（`core` + 一个 alt 池，名字自定，如 `bossa_alt`）
  - `PROGRESSIONS[style]`：= core
  - `scale_pitch_classes(style)`：该风格的旋律音阶 pitch class 集合（要覆盖该风格和弦音）
  - Chord 用 `Chord(name, root_pc, intervals, degree)`；延伸音（9/11/13）写进 intervals 的 >=12 项
- `jazzamb/engine/lead.py`
  - `STYLE_PROFILE[style]`：`vel=(lo,hi)`、`land_pref=(...)`、`micro=0.0`、`contour_amp`
  - `THEME_LIBRARY[style]`：11 个 `MotifTheme`（4 个音程的 tuple）
  - 节奏 cell：`_cells_for(style)` 按风格返回专属 cell 库（4~9 条）
  - `_bar_index_theme` 的 style 过滤映射（bar_index 只有 jp_club_jazz / us_swing / bossa / blues 四个桶）：
    bossa_lounge→bossa、blues_shuffle→blues、latin_jazz→bossa、
    modal_nocturne→jp_club_jazz、lofi_chill→jp_club_jazz、soul_jazz→us_swing
  - 摆动判定 `strict_resolution = params.style != "us_swing"` 之类 -> 改用 `params.swing`（<0.5 即是直）
- `jazzamb/engine/rhythm.py`
  - 每个新风格：鼓/贝斯/comp/pad 各一套函数 + `generate_rhythm_harmony` 的分派分支
  - 每个风格按 energy（density）至少 2 档鼓型可切换
- `jazzamb/mood/mapper.py`
  - `_style_step` 的允许列表接受新风格
  - `map()` 的 bpm / swing 逐风格公式：
    - bossa_lounge: `round(96 + 14*e)`，swing 0.0
    - modal_nocturne: `round(70 + 16*e)`，swing 0.0
    - blues_shuffle: `round(96 + 24*e)`，swing 0.66
    - lofi_chill: `round(72 + 16*e)`，swing 0.0
    - latin_jazz: `round(102 + 20*e)`，swing 0.0
    - soul_jazz: `round(98 + 20*e)`，swing 0.15
- `jazzamb/mood/guardrails.py`
  - `_KNOWN_STYLES` 纳入 6 个新风格
  - 每个新风格加 BPM 夹紧 + swing 上限（范围见上表）
- `jazzamb/output/timbre_orchestrator.py`
  - `PALETTES`：bossa_lounge / modal_nocturne 已有（别改）；新增 blues_shuffle / lofi_chill / latin_jazz / soul_jazz 的 5-role palette
- `jazzamb/mood/scenarios.py`：`style_options` 补新风格
- `web/app.py`：`apply_mood` 的 style 白名单（一处字面量 tuple）扩为 8 个风格（**只改这一处，别碰模板/页面**）

## 硬约束

1. jp_club_jazz / us_swing 的现有输出必须逐音不变（同 seed 同输出）。只做「新增分支」。
2. `python scripts/verify_gate2.py` → 42/42 PASS；`verify_song_arc.py` → ALL PASS
3. 每个新风格 `generate_lead(params, 16, seed)` 非空、`generate_rhythm_harmony(params, 16)` 的 drums/bass/comp/pad 非空
4. 新风格之间要能听出区别：音阶/和声/鼓型/音色都不能雷同
5. 不新加载 Transformer；纯 RAG 路径验证

---

## 落地状态（2026-12-21 · v9.0）

已实现并通过全部验收：

| 项 | 验收 |
|---|---|
| 6 新风格全链路（harmony / lead / rhythm / timbre / guardrails / mapper） | verify_style_pack 102/102 · verify_style_rhythm 104/104 · verify_style_wiring 79/79 |
| 每风格 2 个和声池，peak 段自动用 alt（同风格第二方向） | verify_style_directions 73/73 |
| 去机械重复：短语计划循环轮换 + 主题循环变奏（倒序/镜像）+ 2 小节块级重复断路器 + 4 音 n-gram 去重 + 强拍和弦契合兜底 | verify_rag_variety ALL PASS（8 风格 × 3 seeds：ngram4_rep 0.04~0.13 → 0.00，rhythm_block_rep 3~9 → 0） |
| 旧回归 | Gate2 42/42 · song_arc ALL PASS · lead_retrieval 70/70 · melody_quality ALL PASS |

新增验收脚本：scripts/verify_style_pack.py、erify_style_rhythm.py、erify_style_wiring.py、
erify_style_directions.py、erify_rag_variety.py。

备注：MusicalParams 增加 progression_id（默认 "core"，向后兼容）；arrangement 的 peak 段
自动切到该风格的 alt 和声池（如 jp → modal_bossa，bossa_lounge → bossa_alt）。
