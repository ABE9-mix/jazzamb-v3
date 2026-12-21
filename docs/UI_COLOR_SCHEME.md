# JazzAmbient UI 配色方案 ·「舞台夜色」

> 日期：2026-12-21 · 依据：`docs/UI_REDESIGN_SPEC.md` §0–1
> 实现：`web/templates/tokens.css` = `docs/demo/tokens.css`（两份逐字节一致，9555 bytes）
> 验收：`python scripts\verify_ui_palette.py`（16/16 PASS）

## 1. 采样源：`docs/index.html` 的 `.stage-bg`（L179–181）

官网舞台背景是三层叠出来的（原文，逐值引用）：

```css
background:
  radial-gradient(46% 42% at 70% 58%, rgba(232,163,61,.14) 0%, rgba(232,163,61,.05) 42%, transparent 74%),
  radial-gradient(38% 36% at 18% 12%, rgba(168,180,196,.07) 0%, transparent 72%),
  linear-gradient(180deg, #080B0F 0%, #0B0E12 52%, #07090D 100%);
```

| # | 层 | 原值里的数值 | 落成的令牌 |
|---|---|---|---|
| ① | 琥珀光（右下 70% 58%） | `rgba(232,163,61,.14)`（0%）→ `rgba(232,163,61,.05)`（42%）→ `transparent`（74%） | `--md-glow-amber` / `--md-glow-amber-soft`；`--md-primary:#E8A33D` = 232,163,61 的十六进制 |
| ② | 冷灰光（左上 18% 12%） | `rgba(168,180,196,.07)` | `--md-glow-cool`；`--md-on-surface-variant:#A8B4C4` = 168,180,196 的十六进制 |
| ③ | 纵向基底 | `#080B0F` 0% → `#0B0E12` 52% → `#07090D` 100% | 整段进 `--md-backdrop`；中段 `#0B0E12`→`--md-surface`，底端 `#07090D`→`--md-surface-container-lowest` |

**`--md-backdrop` 就是上面三层 background 的完整原值**（三个 gradient 的次序、色停、括号一字不改），可直接 `background:var(--md-backdrop)`。`--md-backdrop-soft` 是可选弱化版（琥珀 α .14→.07、冷灰 α .07→.05、基底上移一阶），给卡片/局部用。

### 1.1 背景层令牌（dark 原文）

```css
--md-backdrop:radial-gradient(46% 42% at 70% 58%,rgba(232,163,61,.14) 0%,rgba(232,163,61,.05) 42%,transparent 74%),radial-gradient(38% 36% at 18% 12%,rgba(168,180,196,.07) 0%,transparent 72%),linear-gradient(180deg,#080B0F 0%,#0B0E12 52%,#07090D 100%);
--md-backdrop-soft:radial-gradient(60% 60% at 80% 20%,rgba(232,163,61,.07) 0%,transparent 70%),radial-gradient(45% 45% at 10% 5%,rgba(168,180,196,.05) 0%,transparent 70%),linear-gradient(180deg,#0D1117 0%,#090C11 100%);
--md-glow-amber:rgba(232,163,61,.14);
--md-glow-amber-soft:rgba(232,163,61,.05);
--md-glow-cool:rgba(168,180,196,.07);
```

### 1.2 背景层令牌（light 对应）

```css
--md-backdrop:radial-gradient(46% 42% at 70% 58%,rgba(232,163,61,.14) 0%,rgba(232,163,61,.05) 42%,transparent 74%),radial-gradient(38% 36% at 18% 12%,rgba(168,180,196,.07) 0%,transparent 72%),linear-gradient(180deg,#FFFCF5 0%,#F8F3E8 52%,#F2EBDC 100%);
--md-backdrop-soft:radial-gradient(60% 60% at 80% 20%,rgba(232,163,61,.08) 0%,transparent 70%),radial-gradient(45% 45% at 10% 5%,rgba(168,180,196,.05) 0%,transparent 70%),linear-gradient(180deg,#FFFCF4 0%,#F3ECDF 100%);
--md-glow-amber:rgba(232,163,61,.14);
--md-glow-amber-soft:rgba(232,163,61,.05);
--md-glow-cool:rgba(168,180,196,.07);
```

（light 的光晕保持同一组数值与同一几何；基底换成同色相暖纸三段 `#FFFCF5 → #F8F3E8 → #F2EBDC`。）

## 2. 配色总表（dark / light，每个颜色角色）

表里每个值都取自 `web/templates/tokens.css`。非颜色 token（字号/间距/圆角/动效/字体）未动，不列。

| Token | dark | light | 来源 / 依据 |
|---|---:|---:|---|
| `--md-backdrop` | 见 §1.1 | 见 §1.2 | `.stage-bg` L179–181 原值（3 层 gradient） |
| `--md-backdrop-soft` | 见 §1.1 | 见 §1.2 | 弱化版，卡面/局部 |
| `--md-glow-amber` | `rgba(232,163,61,.14)` | 同左 | `.stage-bg` L179 外层中心 |
| `--md-glow-amber-soft` | `rgba(232,163,61,.05)` | 同左 | `.stage-bg` L179 42% 内圈 |
| `--md-glow-cool` | `rgba(168,180,196,.07)` | 同左 | `.stage-bg` L180 |
| `--md-surface` | `#0B0E12` | `#F8F3E8` | dark = L181 52% 停靠点（锚）；light = 暖纸中段 |
| `--md-surface-container-lowest` | `#07090D` | `#FFFBF2` | dark = L181 100% 停靠点（锚） |
| `--md-surface-container-low` | `#121A24` | `#F3ECDF` | 阶梯重定（见 §3） |
| `--md-surface-container` | `#1B2531` | `#EDE4D4` | 阶梯重定 |
| `--md-surface-container-high` | `#263240` | `#E5DAC8` | 阶梯重定 |
| `--md-surface-container-highest` | `#323F50` | `#D7CBB4` | 阶梯重定 |
| `--md-on-surface` | `#E6EBF2` | `#151B24` | 冷白正文（dark 保持）；light 墨蓝黑 |
| `--md-on-surface-variant` | `#A8B4C4` | `#46525F` | dark = 168,180,196 的十六进制；light 深蓝灰 |
| `--md-outline` | `#7C8DA1` | `#5A6775` | 蓝灰化（原 #6B7A8C / #7A7468） |
| `--md-outline-variant` | `#46576A` | `#C7BAA2` | 蓝灰化 |
| `--md-primary` | `#E8A33D` | `#7B4B0E` | dark = 琥珀光原色 rgb(232,163,61)；light = 深琥珀字 |
| `--md-primary-bright` | `#F2B65C` | `#9A5D16` | dark = 官网 `--md-primary-bright` 原值；light 对应深一档 |
| `--md-on-primary` | `#241703` | `#FFF7E4` | 琥珀上的深字 / 暖白 |
| `--md-primary-container` | `#4A3415` | `#F0DAB2` | **实值**（原 color-mix 拆实，不再靠 color-mix） |
| `--md-on-primary-container` | `#FFE2B8` | `#3F2608` | 与 primary-container 成对 |
| `--md-primary-container-high` | `#553C18` | `#E6CCA0` | 官网同名值；hover 用 |
| `--md-secondary-container` | `#2B3948` | `#E8DCC6` | 蓝灰容器 / 暖纸容器 |
| `--md-on-secondary-container` | `#D6E3F3` | `#2B2417` | 成对 |
| `--md-error` | `#F2B8B5` | `#A63A32` | 保留 / 同色相压深 |
| `--md-on-error` | `#601410` | `#FFF8F4` | 新增，成对 |
| `--md-rim` | `rgba(255,255,255,.07)` | `rgba(255,255,255,.72)` | 内缘高光（沿用） |
| `--md-rim-strong` | `rgba(255,255,255,.12)` | `rgba(255,255,255,.9)` | 沿用 |
| `--md-state-hover` | `rgba(230,235,242,.08)` | `rgba(21,27,36,.06)` | light 改为新 on-surface 的 rgb(21,27,36) |
| `--md-state-focus` | `rgba(230,235,242,.12)` | `rgba(21,27,36,.10)` | 同上 |
| `--md-state-press` | `rgba(230,235,242,.14)` | `rgba(21,27,36,.12)` | 同上 |
| `--md-scrim` | `rgba(0,0,0,.55)` | `rgba(30,24,14,.35)` | 暖黑压暗 |

## 3. 表面阶梯怎么"拉开"（定量）

深色阶梯用 CIELAB L*（`#07090D` 的 L*=2.4 起）与 OKLCH 色相/色度标定：

| 级 | 旧值 | 旧 L* | 新值 | 新 L* | 新 OKLCH C / H |
|---|---:|---:|---:|---:|---:|
| surface-container-lowest | `#07090D` | 2.4 | `#07090D` | 2.4 | 0.010 / 262°（锚，不动） |
| surface | `#0B0E12` | 3.9 | `#0B0E12` | 3.9 | 0.010 / 256°（锚，不动） |
| surface-container-low | `#10141A` | 6.2 | `#121A24` | 8.9 | 0.023 / 254° |
| surface-container | `#151A21` | 9.1 | `#1B2531` | 14.3 | 0.027 / 253° |
| surface-container-high | `#1C232C` | 13.4 | `#263240` | 20.3 | 0.030 / 253° |
| surface-container-highest | `#232C37` | 17.6 | `#323F50` | 26.2 | 0.034 / 255° |

- 相邻 L* 差：旧 `1.5 / 2.3 / 2.9 / 4.3 / 4.2` → 新 `1.5 / 5.0 / 5.4 / 6.0 / 5.9`，平均 3.0 → 4.8（+57%）；不含两个锚点的容器段平均 3.4 → 5.6（+62%）。
- 色相锁在 253–256°（蓝灰），中段 chroma 从 0.014–0.024 提到 0.023–0.034（"偏蓝灰"不靠眼睛说，有数字）。
- 浅色阶梯也重定并修好旧阶梯的倒挂（旧 `#FCF9F4` L*=98.0 比 `#F7F4EF` 的 96.3 还亮）：新 L* 98.7 → 95.9 → 93.6 → 90.9 → 87.5 → 82.1 严格单调降，暖纸色相 H≈80–87°。

## 4. 对比度表（WCAG 2.x）

算法：sRGB 相对亮度 L，`contrast = (max(L1,L2)+0.05)/(min(L1,L2)+0.05)`；与 `scripts/verify_ui_palette.py` 同式。
"改前" = 改前 tokens.css（dark 的 primary-container 按 `color-mix(in srgb, 26% primary, surface)` 的 sRGB 混合计）。

| 主题 | 角色 pair（fg / bg） | 改前 | 改后 | 阈值 | 判定 |
|---|---:|---:|---:|---:|---:|
| dark | on-surface / surface | 16.15 | 16.15 | 4.5 | PASS |
| dark | on-surface / surface-container | 14.59 | 12.93 | 4.5 | PASS |
| dark | on-surface-variant / surface | 9.20 | 9.20 | 4.5 | PASS |
| dark | on-surface-variant / surface-container | 8.31 | 7.37 | 4.5 | PASS |
| dark | on-surface / surface-container-high | 13.22 | 10.87 | 4.5 | PASS |
| dark | on-primary / primary | 8.12 | 8.12 | 4.5 | PASS |
| dark | on-primary-container / primary-container | 9.42 | 9.38 | 4.5 | PASS |
| dark | primary / surface（大字） | 8.97 | 8.97 | 3.0 | PASS |
| light | on-surface / surface | 14.59 | 15.63 | 4.5 | PASS |
| light | on-surface / surface-container | 13.61 | 13.71 | 4.5 | PASS |
| light | on-surface-variant / surface | 6.41 | 7.21 | 4.5 | PASS |
| light | on-surface-variant / surface-container | 5.98 | 6.32 | 4.5 | PASS |
| light | on-surface / surface-container-high | 12.33 | 12.51 | 4.5 | PASS |
| light | on-primary / primary | 5.92 | 6.89 | 4.5 | PASS |
| light | on-primary-container / primary-container | 9.95 | 10.31 | 4.5 | PASS |
| light | primary / surface（大字） | 5.69 | 6.65 | 3.0 | PASS |

汇总：16/16 PASS（改前也 16/16）；**全体最低对 5.69 → 6.32**，最低 5 对（改后，升序）：

1. light · on-surface-variant / surface-container — 6.32
2. light · primary / surface（大字） — 6.65
3. light · on-primary / primary — 6.89
4. light · on-surface-variant / surface — 7.21
5. dark · on-surface-variant / surface-container — 7.37

（dark 阶梯拉开后 4 对略降：14.59→12.93、8.31→7.37、13.22→10.87、9.42→9.38，仍 ≥7.37，远超 4.5 门槛；light 8 对全部上升。）

## 5. 改动摘要

- 新增：`--md-backdrop`、`--md-backdrop-soft`、`--md-glow-amber`、`--md-glow-amber-soft`、`--md-glow-cool`、`--md-primary-bright`、`--md-primary-container-high`、`--md-on-error`（dark/light 都定义）。
- 改了：dark 的 container-low → highest 四阶（+ outline / outline-variant 蓝灰微调）；light 全表重定（暖纸 + 深琥珀字）；primary-container / on-primary-container 由 color-mix 换成实值 `#4A3415` / `#FFE2B8`。
- **没有删任何原有 `--md-*` token 名**；原有 token 数量（dark 块 23 个颜色角色）全部保留，31 个角色两套齐全。
- 复核：`python scripts\verify_ui_palette.py`、`python -m py_compile scripts\verify_ui_palette.py`。
