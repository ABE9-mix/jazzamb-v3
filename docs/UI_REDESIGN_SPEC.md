# JazzAmbient 软件界面改版 · 设计规格（v4.0 · 2026-12-21）

> 对象：`web/templates/player.html` + `tokens.css` + `m3-shell.css` + `components.css`，静态演示副本 `docs/demo/*`。
> 官网发布页：`docs/index.html`。

## 0. 出发点：官网背景

官网 `docs/index.html` 的舞台背景（`.stage-bg`，L179–181）是三层叠出来的：

```css
radial-gradient(46% 42% at 70% 58%, rgba(232,163,61,.14) 0%, rgba(232,163,61,.05) 42%, transparent 74%),
radial-gradient(38% 36% at 18% 12%, rgba(168,180,196,.07) 0%, transparent 72%),
linear-gradient(180deg, #080B0F 0%, #0B0E12 52%, #07090D 100%)
```

即：**近黑的蓝灰底（#080B0F → #0B0E12 → #07090D）+ 右下一团琥珀光（rgba(232,163,61,.14)）+ 左上一团冷灰光（rgba(168,180,196,.07)）**。

## 1. 配色：从背景采样出来的「舞台夜色」

- 把上面三层原样收成设计令牌 `--md-backdrop`，`body` 的底色改用它（不再是一块平的 `--md-surface`）；
- 表面色阶从背景的三个停靠点反推（蓝灰偏冷，比原来的偏暖灰更贴背景）：
  `--md-surface` #0B0E12（取背景中段）、container-lowest #07090D、container-low #10141A、
  container #151A21、container-high #1C232C、container-highest #232C37；
- 主色不变 `--md-primary:#E8A33D`（就是背景光晕的琥珀色），补 `--md-primary-bright`、光晕令牌
  `--md-glow-amber: rgba(232,163,61,.14)` / `--md-glow-cool: rgba(168,180,196,.07)`；
- 文字保持冷白 `--md-on-surface:#E6EBF2`，次级 `--md-on-surface-variant:#A8B4C4`；
- 浅色主题做同一色相的纸感对应（深琥珀字 + 暖纸底），两套都要过对比度：
  正文/主要文字对背景 ≥ 4.5:1，大字 ≥ 3:1。

**验收**：`python scripts/verify_ui_palette.py` 输出每个角色 pair 的对比度；改后的 `--md-*` 角色齐全。

## 2. 布局：按「功能」重新规划 + 可变比例

### 2.1 功能分区（「现在」屏）

| 区 | 功能 | 原布局 | 新布局 |
|---|---|---|---|
| A 状态 | 当前风格名 + 段落·小节 | 左上，固定 56px | 左上，字号随比例 `clamp()` |
| B 声场 | 频谱地平线（视觉主舞台） | 中间一条 | **占最大弹性区**；宽屏改到右主区 |
| C 主操作 | 播放 64px + 音量 | 一行横排 | 底部主操作条 |
| D 气氛 | 5 个气氛胶囊 | 底部一行 | **宽屏：右侧「气氛栏」竖排** |
| E 自弹 | 我来弹一段 | 底部最右 | 气氛栏底部 / 标准屏最右 |

### 2.2 可变比例（四档，@media aspect-ratio）

| 档 | 条件 | 布局规则 |
|---|---|---|
| ultrawide | `min-aspect-ratio: 21/9` | 双栏：主列 1fr + 侧栏 420px；`--content-max: 1560px` |
| wide | `min-aspect-ratio: 8/5` | 双栏：主列 1fr + 侧栏 360px；气氛胶囊转竖排 |
| standard | 3/2 ~ 8/5（含 1280×800） | 单列，纵向：状态 → 声场 → 主操作 → 气氛 |
| compact | `max-aspect-ratio: 3/2` | 单列紧凑：标题降一档、间距收紧 |

另有 `max-height: 700px` 短窗压缩、`max-width: 1000px` 收 padding 的兜底。
**硬性**：所有屏 `max-width` 改成 `clamp(880px, 88vw, var(--content-max))` 这类流体值，不要写死 1120px；
`--page-pad: clamp(16px, 3.4vw, 56px)`；字号用 `clamp()`（例如 hero 用 `clamp(32px, 4.2vw, 56px)`）；
宽屏下 `mood-bar` 变成右侧竖排（`flex-direction:column`，胶囊纵向排列，`我来弹一段` 贴底）。

### 2.3 其它屏

- 演奏：`--content-max` 同源；宽屏时钢琴/鼓垫铺满，不留孤岛；
- 设置：卡片限宽 `min(760px, 100%)` 本来就自适应，padding 用 `--page-pad`；
- 引导：视觉块和字用 `clamp()`/vh 混合。

## 3. 网页里的「偏宽矩形演示窗口」

`docs/index.html` 的 03 试听段有一个 `.demo-window`（内嵌 `docs/demo/index.html` iframe）：

- `demo-viewport` 的 `aspect-ratio` 从 `16 / 10` 改为 **`12 / 5`（2.4:1）** → 偏宽矩形；
- `.scene-listen .demo-window` 的宽度算式里的 1.6 系数改成 2.4（`calc((100svh - 190px) * 2.4)`），
  `min(1128px, 100vw - 2pad, …)` 保持；
- iframe 的基准尺寸由 **1280×800 改成 1600×667**（2.4:1），并让 `fitDemo()` 用
  `demoFrame.getAttribute('width')` 计算缩放（现在硬编码 /1280）；
- 演示默认 `screen=now&theme=dark`（宽屏布局要在该窗口里触发 wide/ultrawide 规则）。
