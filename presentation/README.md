# JazzAmbient v3 · 课程汇报（Juke · 为这间房即兴）

12 页 · 1920×1080 · 深色 M3 视觉，沿用官网设计令牌：`#0B0E12` 底、`#E8A33D` 主色、MiSans 字族。

**v2 修订**：字号收敛为四级——主标题 64（封面 120）/ 副标题 34 / 正文 22 / 批注 15；不用网页截图，只用原始素材（`data/blend/vdtm_raw` Blender VDTM 原片、`docs/assets/img/scenes` 场景原图、`docs/assets/models/bake*` 贴图）；12 页直接以致谢收尾。

## 文件

| 文件 | 说明 |
|---|---|
| `jazzamb-v3-course-deck.figcraft` | **主文件**：FigCraft 0.21 原生设计稿，单页 12 个 1920×1080 frame（可编辑 TEXT 层） |
| `jazzamb-v3-course-deck.pdf` | 12 页 PDF（FigCraft 导出） |
| `jazzamb-v3-course-deck.pptx` | 12 页 PPTX 伴生版（全幅渲染图 + 演讲备注） |
| `outline.md` | 12 页文本大纲（主标题/副标题/正文/批注四级） |
| `export/01…12*.png` | 12 张 1920×1080 逐页 PNG |
| `contact_full.png` | 4×3 总览联报 |
| `build_pptx.cjs` | 由 export PNG 生成 pptx（pptxgenjs）的脚本 |
| `../scripts/presentation_build_deck_v2.py` | FigCraft 构建脚本 → `deck_build_script.json` → `figcraft-cli run` |

## 页序

01 封面 · Juke · 为这间房即兴
02 它是什么 · 不播放歌单的爵士氛围引擎
03 项目理念 · 三条设计信条
04 系统架构 · 四层解耦，双通道各司其职
05 产品体验 · 3D 舞台（VDTM 原片）
06 场景与默认值 · 四种场合，四套默认值
07 硬件构想 · 像功放，也像会呼吸的家具
08 开发历程 · 31 天，108 次提交，六个阶段
09 工程纵深 · 性能
10 工程纵深 · LOD
11 验收与证据 · 三道 Gate
12 致谢 · 谢谢 · 欢迎提问

## 重建

```powershell
python scripts/presentation_build_deck_v2.py
figcraft-cli run presentation/deck_build_script.json --out presentation/jazzamb-v3-course-deck.figcraft
figcraft-cli export presentation/jazzamb-v3-course-deck.figcraft -o presentation/export
figcraft-cli export presentation/jazzamb-v3-course-deck.figcraft --format pdf -o presentation/jazzamb-v3-course-deck.pdf
node presentation/build_pptx.cjs
```
