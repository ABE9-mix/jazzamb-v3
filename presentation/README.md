# JazzAmbient v3 · 课程汇报（Juke · 为这间房即兴）

14 页 · 1920×1080 · 深色 M3 视觉，与官网（docs/index.html）共用同一套设计令牌：`#0B0E12` 底、`#E8A33D` 琥珀主色、MiSans 字族、M3 圆角/层次。

## 文件

| 文件 | 说明 |
|---|---|
| `jazzamb-v3-course-deck.figcraft` | **主文件**：FigCraft 0.21 原生设计稿，单页 14 个 1920×1080 frame（可编辑，文字是真文本层） |
| `jazzamb-v3-course-deck.pdf` | 14 页 PDF（由 FigCraft 直接导出，用于预览/投影） |
| `jazzamb-v3-course-deck.pptx` | 14 页 PPTX 伴生版（每页 16:9 全幅渲染图 + 演讲备注） |
| `outline.md` | 逐页文本大纲：版式 / 眉题 / 主标题 / 上屏文案 / 数据 / 配图 / 演讲备注 / 事实来源 |
| `export/01…14*.png` | 14 张 1920×1080 逐页 PNG |
| `contact_full.png` | 4×4 总览联报 |
| `build_pptx.cjs` | 由 export PNG 生成 pptx（pptxgenjs）的脚本 |
| `scripts/presentation_build_deck.py`（在仓库 scripts/） | FigCraft 构建脚本：生成 `deck_build_script.json` → `figcraft-cli run` |

## 页序

01 封面 · Juke · 为这间房即兴
02 不播放歌单的爵士氛围引擎
03 为这间房即兴，靠三条设计信条
04 四层解耦，双通道各司其职
05 官网六屏，读完一个声音产品
06 滚动即镜头，3D 功放一镜到底
07 四种场合，四套默认值
08 像功放，也像会呼吸的家具
09 31 天，108 次提交，六个阶段
10 四个转折，从能跑走到能扛
11 105 秒到 18.9 秒：把等待压下去
12 1.2Mbps 下，首屏快 37%
13 三道 Gate，每条都能复跑
14 下一步，把会即兴的家具做出来

## 重建

```powershell
python scripts/presentation_build_deck.py
figcraft-cli run presentation/deck_build_script.json --out presentation/jazzamb-v3-course-deck.figcraft
figcraft-cli export presentation/jazzamb-v3-course-deck.figcraft -o presentation/export
figcraft-cli export presentation/jazzamb-v3-course-deck.figcraft --format pdf -o presentation/jazzamb-v3-course-deck.pdf
node presentation/build_pptx.cjs
```
