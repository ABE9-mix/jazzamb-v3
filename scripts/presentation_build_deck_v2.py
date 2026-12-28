# -*- coding: utf-8 -*-
"""JazzAmbient v3 课程汇报 · FigCraft 1920×1080 deck v2.

v2 (per user feedback):
  - 字号收敛：只有 4 级——主标题 64 / 副标题 34 / 正文 22 / 批注 15（封面主标题 140 例外）
  - 不用网页截图；只用原始素材：data/blend/vdtm_raw 的 Blender VDTM 原片、docs/assets/img/scenes 原图、bake 原始贴图
  - 12 页（去掉官网六屏/四个转折/官网截图内容），直接以致谢收尾
"""
import json
from pathlib import Path

from presentation_build_deck import Deck

ROOT = Path(r"F:\Audio\jazzamb-v3")
P = ROOT / "presentation"
M = ROOT / "data" / "m3site"
VDTM = ROOT / "data" / "blend" / "vdtm_raw"

# ---- web tokens ----
BG = "#0B0E12"
LOW = "#10141A"
CONT = "#151A21"
HIGH = "#1C232C"
HIGHEST = "#232C37"
PRIMARY = "#E8A33D"
BRIGHT = "#F2B65C"
PC = "#4A3415"
OPC = "#FFE2B8"
ON = "#E6EBF2"
VAR = "#A8B4C4"
DIM = "#8E9BAD"
OUTLINE = "#6B7A8C"
OV = "#3E4A5A"
TOTAL = 12

# ---- the only four text levels ----
H1 = 64     # 主标题
H2 = 34     # 副标题
BODY = 22   # 正文
CAP = 15    # 批注


def header(d, p, idx, kicker, title, sub=None):
    d.text(p, 120, 54, 600, kicker, size=CAP, weight=600, color=PRIMARY, ls="8%")
    d.text(p, 120, 82, 1680, title, size=H1, weight=800, color=ON, lh="115%")
    if sub:
        d.text(p, 120, 162, 1600, sub, size=H2, weight=500, color=VAR, lh="125%")
    d.rect(p, 120, 1002, 1680, 1, fill=HIGHEST)
    d.text(p, 120, 1016, 500, "JazzAmbient v3 · 课程汇报", size=CAP, weight=400, color=OUTLINE, ls="4%")
    d.text(p, 1660, 1016, 140, f"{idx:02d} / {TOTAL:02d}", size=CAP, weight=500, color=DIM, align="right")


def sub(d, p, key, x, y, w, h, fill=LOW, rad=16, stroke=None):
    asname = f"v2_{key}"
    props = {"fills": [fill], "clip": True, "cornerRadius": rad}
    if stroke:
        props["strokes"] = [stroke]
        props["strokeWeight"] = 1
        props["strokeAlign"] = "inside"
    d.add("node.create", {"type": "frame", "x": x, "y": y, "width": w, "height": h,
                          "name": f"card-{key}", "parent": p, "props": props}, asname=asname)
    return {"$ref": asname}


def s01(d):
    p = d.frame(1, "01 封面 · Juke · 为这间房即兴")
    d.image(p, VDTM / "beauty_f001.png", 0, 0, 1920, 1080, "VDTM raw f001")
    d.text(p, 120, 58, 900, "JAZZAMBIENT V3 · 2026 课程汇报", size=CAP, weight=600, color=PRIMARY, ls="8%")
    d.text(p, 112, 122, 900, "Juke", size=120, weight=800, color=ON, lh="100%")
    d.text(p, 120, 292, 900, "为这间房即兴", size=H1, weight=600, color=ON)
    d.text(p, 120, 390, 1000, "一个不播放歌单的爵士氛围引擎 · Jazz, in real time", size=BODY, weight=400, color=VAR)
    d.text(p, 120, 1006, 800, "课程汇报 · [课程名称] · [汇报人占位] · 2026.12", size=CAP, weight=400, color=DIM, ls="2%")
    d.text(p, 1660, 1016, 140, "01 / 12", size=CAP, weight=500, color=DIM, align="right")


def s02(d):
    p = d.frame(2, "02 它是什么 · 不播放歌单的爵士氛围引擎")
    header(d, p, 2, "它是什么", "不播放歌单的爵士氛围引擎",
           "一个常驻后台的自适应爵士氛围引擎。像房间里有一支懂分寸的乐队。")

    d.rect(p, 120, 300, 4, 190, fill=PRIMARY)
    d.text(p, 150, 296, 760, "不是播放器，是驻场。", size=H2, weight=600, color=BRIGHT)
    d.text(p, 150, 356, 760, "— PROJECT STATEMENT", size=CAP, weight=400, color=DIM, ls="4%")

    items = [
        ("01", "歌单会断，环境音没内容，乐手请不起"),
        ("02", "常驻后台，持续、平滑地演奏"),
        ("03", "房间与人的状态，都是输入"),
        ("04", "不重复，可响应，不出错"),
    ]
    for i, (num, txt) in enumerate(items):
        yy = 300 + i * 112
        d.text(p, 1010, yy + 4, 44, num, size=CAP, weight=600, color=PRIMARY)
        d.text(p, 1062, yy - 4, 718, txt, size=BODY, weight=500, color=ON)
        if i < 3:
            d.rule(p, 1010, yy + 78, 790, HIGHEST)


def s03(d):
    p = d.frame(3, "03 项目理念 · 三条设计信条")
    header(d, p, 3, "项目理念", "为这间房即兴，靠三条设计信条", "爵士不是审美偏好，是工程判断。")

    blocks = [
        ("01", "双风格并行", "日系俱乐部爵士 × 美式摇摆", "105–124 BPM ｜ 130–145 BPM"),
        ("02", "节奏底座独立", "鼓、贝斯、和声常驻；旋律可退场，底座不断", "Rhythm & Harmony Bus · 低延迟常驻"),
        ("03", "留白是硬指标", "airiness ≥ 0.60 → 每 4 小节休止 ≥ 35%", "实测最低 59.1% · 2 小节一个呼吸单元"),
    ]
    for i, (num, ttl, desc, meta) in enumerate(blocks):
        x = 120 + i * 568
        d.rect(p, x, 286, 544, 430, fill=LOW, rad=24, stroke=HIGHEST, sw=1)
        d.text(p, x + 28, 308, 60, num, size=CAP, weight=600, color=PRIMARY)
        d.text(p, x + 28, 350, 490, ttl, size=H2, weight=600, color=ON)
        d.text(p, x + 28, 420, 490, desc, size=BODY, weight=400, color=VAR, lh="145%")
        d.text(p, x + 28, 610, 490, meta, size=CAP, weight=400, color=DIM, lh="145%")

    d.text(p, 120, 780, 1680, "规则写成约束，约束之内是即兴空间。", size=BODY, weight=400, color=DIM)


def s04(d):
    p = d.frame(4, "04 系统架构 · 四层解耦 双通道")
    header(d, p, 4, "系统架构", "四层解耦，双通道各司其职", "4 层 · 2 通道 · 3 契约 · 5 声部")

    def layerbox(y, h, name, subc):
        d.rect(p, 120, y, 940, h, fill=LOW, rad=14, stroke=OV, sw=1)
        d.text(p, 142, y + 10, 800, name, size=22, weight=600, color=ON)
        d.text(p, 142, y + 44, 800, subc, size=22, weight=400, color=VAR)

    layerbox(250, 80, "L1 · 感知与控制层  Input", "光线 · 温湿度 · 人  →  MoodState")
    d.text(p, 568, 330, 50, "↓", size=22, weight=500, color=PRIMARY, align="center")
    layerbox(364, 80, "L2 · 氛围映射层  Mapper", "状态 → 风格 · 速度 · 密度 · 留白")
    d.text(p, 568, 444, 50, "↓", size=22, weight=500, color=PRIMARY, align="center")

    d.rect(p, 120, 480, 940, 214, fill=LOW, rad=14, stroke=PRIMARY, sw=1.5)
    d.text(p, 142, 492, 800, "L3 · 独立生成层  Engine", size=22, weight=600, color=ON)
    d.text(p, 880, 498, 160, "双通道", size=CAP, weight=600, color=PRIMARY, align="right")
    d.rect(p, 142, 540, 442, 128, fill=CONT, rad=12)
    d.text(p, 160, 550, 400, "A · Rhythm & Harmony Bus", size=22, weight=600, color=OPC)
    d.text(p, 160, 586, 400, "和声大脑 + 鼓 + 贝斯 + 铺底", size=22, weight=400, color=VAR)
    d.text(p, 160, 614, 400, "常驻 · 低延迟 · 不断", size=CAP, weight=400, color=DIM)
    d.rect(p, 596, 540, 442, 128, fill=CONT, rad=12)
    d.text(p, 614, 550, 400, "B · Lead & Motif Bus", size=22, weight=600, color=OPC)
    d.text(p, 614, 586, 400, "偶发动机 / 旋律插件", size=22, weight=400, color=VAR)
    d.text(p, 614, 614, 400, "高留白 · 可插拔替换算法", size=CAP, weight=400, color=DIM)

    d.text(p, 568, 692, 50, "↓", size=15, weight=500, color=PRIMARY, align="center")
    layerbox(716, 80, "L4 · 调度与混音输出层", "单调时钟前瞻调度 + 双 Deck 小节对齐 · 指定声卡 / VST 输出")

    labels = ["MoodState", "MusicalParams", "NoteEvent"]
    xs = [120, 470, 840]
    for i, lab in enumerate(labels):
        w = 270 if i < 2 else 220
        d.rect(p, xs[i], 824, w, 40, fill=PC, rad=999)
        d.text(p, xs[i], 831, w, lab, size=22, weight=600, color=OPC, align="center")
        if i < 2:
            d.text(p, xs[i] + 272, 824, 84, "→", size=22, weight=500, color=PRIMARY, align="center")

    d.text(p, 1110, 264, 690, "三份数据契约", size=22, weight=600, color=ON)
    contracts = [
        ("MoodState · 输入", "style · mood · energy · airiness · warmth · tension"),
        ("MusicalParams · 映射", "style · bpm · swing · density · airiness · warmth · tension · bars_per_segment"),
        ("NoteEvent · 生成", "beat · pitch · duration · velocity · bus · voice"),
    ]
    yy = 304
    for name, body in contracts:
        d.rect(p, 1110, yy, 690, 112, fill=LOW, rad=14, stroke=HIGHEST)
        d.text(p, 1130, yy + 12, 650, name, size=22, weight=600, color=PRIMARY)
        d.text(p, 1130, yy + 46, 650, body, size=15, weight=400, color=VAR, lh="145%")
        yy += 126

    d.text(p, 1110, 704, 690, "接口：map_mood() → generate_rhythm_harmony() / generate_lead()", size=CAP, weight=400, color=DIM)


def s05(d):
    p = d.frame(5, "05 产品体验 · 3D 舞台 原片")
    header(d, p, 5, "产品体验 · 3D 舞台", "滚动即镜头，3D 功放一镜到底",
           "Blender VDTM 原片 · 96 帧相机轨迹 · 不是视频")

    shots = [
        ("beauty_f001.png", "f001 · 全景"),
        ("beauty_f035.png", "f035 · 抬升"),
        ("beauty_f069.png", "f069 · 俯视"),
        ("beauty_f096.png", "f096 · 特写"),
    ]
    for i, (fn, cap) in enumerate(shots):
        x = 120 + i * 426
        fr = sub(d, p, f"s5{i}", x, 300, 402, 226, fill=LOW, rad=12)
        d.image(fr, VDTM / fn, 0, 0, 402, 226, fn)
        d.text(p, x, 536, 402, cap, size=CAP, weight=400, color=DIM)
    d.text(p, 120, 610, 1680, "同一个 GLB，一条相机轨迹：滚动位置 p 0 → 0.92 贯穿三屏", size=BODY, weight=500, color=ON)
    d.text(p, 120, 660, 1680, "VDTM 原片 · 2560×1440 · 96 帧 beauty", size=CAP, weight=400, color=DIM)


def s06(d):
    p = d.frame(6, "06 场景与默认值 · 四种场合 四套默认值")
    header(d, p, 6, "场景与默认值", "四种场合，四套默认值",
           "不是四张歌单，也不是一台调音台 —— 音乐有默认值，界面只留必要的动作")

    scenes = [
        ("01", "餐厅 · 晚间", "不抢谈话，能待久", "restaurant.webp", "0.62", "0.38"),
        ("02", "家庭 · 客厅", "有存在感，不打扰", "living.webp", "0.45", "0.55"),
        ("03", "酒吧 · 夜间", "有氛围，有节奏", "bar.webp", "0.30", "0.72"),
        ("04", "书房 · 工作", "帮助专注", "study.webp", "0.78", "0.24"),
    ]
    for i, (num, name, line, img, air, den) in enumerate(scenes):
        x = 120 + i * 426
        fr = sub(d, p, f"s6{i}", x, 290, 402, 560, fill=LOW, rad=24)
        d.image(fr, ROOT / "docs" / "assets" / "img" / "scenes" / img, 0, 0, 402, 226, name)
        d.text(fr, 24, 244, 350, f"{num} · {name}", size=22, weight=600, color=PRIMARY)
        d.text(fr, 24, 280, 350, line, size=H2, weight=600, color=ON)
        d.text(fr, 24, 360, 160, "airiness", size=CAP, weight=400, color=DIM, ls="4%")
        d.text(fr, 24, 384, 170, air, size=34, weight=700, color=BRIGHT, lh="100%")
        d.text(fr, 220, 360, 160, "density", size=CAP, weight=400, color=DIM, ls="4%")
        d.text(fr, 220, 384, 170, den, size=34, weight=700, color=BRIGHT, lh="100%")

    d.text(p, 120, 890, 1680, "场景是起点，之后由房间与人继续改写。", size=CAP, weight=400, color=DIM)


def s07(d):
    p = d.frame(7, "07 硬件构想 · 像功放 也像会呼吸的家具")
    header(d, p, 7, "硬件构想", "像功放，也像会呼吸的家具", "概念设计 · 不是实物 · 软件 v7.1 已跑")

    fr = sub(d, p, "s7img", 120, 290, 760, 428, fill=LOW, rad=20)
    d.image(fr, VDTM / "beauty_f096.png", 0, 0, 760, 428, "VDTM raw f096")
    d.text(p, 120, 730, 760, "Blender VDTM 原片 · f096", size=CAP, weight=400, color=DIM)

    specs = [
        ("形 态", "360×240×100 mm", "卧式无屏，只留一个旋钮"),
        ("交 互", "42mm 旋钮 + 2mm 导光环", "手不靠屏"),
        ("CMF · 午夜蓝调", "海军蓝铝 + 胡桃木 + 黄铜", "像会呼吸的家具"),
        ("感 知", "OPT3001 · SHT40 · LD2410B", "光 · 温湿度 · 存在"),
        ("主 控", "RK3576 · 6 TOPS NPU", "8GB / 64GB · ¥1,168"),
        ("声 学", "ES9038Q2M → TPA3116D2", "4Ω 20W×2 · 无风扇 · BOM < ¥1,200"),
    ]
    for i, (k, v, s2) in enumerate(specs):
        col = i % 2
        row = i // 2
        x = 920 + col * 444
        y = 290 + row * 136
        d.rect(p, x, y, 420, 122, fill=LOW, rad=14, stroke=HIGHEST, sw=1)
        d.text(p, x + 20, y + 10, 380, k, size=CAP, weight=500, color=PRIMARY, ls="6%")
        d.text(p, x + 20, y + 38, 380, v, size=BODY, weight=600, color=ON)
        d.text(p, x + 20, y + 80, 380, s2, size=CAP, weight=400, color=DIM)



def s08(d):
    p = d.frame(8, "08 开发历程 · 31 天 108 次提交 六个阶段")
    header(d, p, 8, "开发历程", "31 天，108 次提交，六个阶段", "2026-11-27 → 12-28 · 13 个活跃日")

    phases = [
        ("11-27 → 12-02", "29", "① 引擎成形", "v4.3→v7.1 · 曲式 · 护栏 · Gate"),
        ("12-09", "25", "② 界面与发布", "M3 界面 · 发布页 · 体验版"),
        ("12-16", "8", "③ 3D 功放登场", "hero 3D 功放"),
        ("12-21", "27", "④ 3D 官网重造", "Blender 烘焙镜头 · 渐进烘焙"),
        ("12-22 → 12-23", "15", "⑤ 官网定稿", "场景展示 · webp −68% · 门禁"),
        ("12-26 → 12-28", "4", "⑥ 哼唱与 LOD", "Basic Pitch · 强制 3D · LOD"),
    ]
    cw = 280
    for i, (date, cnt, name, kw) in enumerate(phases):
        cx = 120 + cw * i
        d.text(p, cx, 250, cw, date, size=CAP, weight=500, color=VAR, align="center")
        d.text(p, cx, 280, cw, cnt, size=34, weight=800, color=BRIGHT, align="center", lh="100%")
        d.text(p, cx, 340, cw, "次提交", size=15, weight=400, color=DIM, align="center", ls="4%")
        d.text(p, cx, 372, cw, name, size=22, weight=600, color=ON, align="center")
    d.rect(p, 120, 430, 1680, 2, fill=OV)
    for i in range(6):
        cx = 120 + cw * i + cw // 2
        d.ellipse(p, cx - 6, 425, 14, 14, fill=PRIMARY)
        d.text(p, 120 + cw * i, 444, cw, phases[i][3], size=CAP, weight=400, color=DIM, align="center")

    stats = [("108", "次提交"), ("13", "个活跃日"), ("31", "天跨度"), ("27", "单日峰值 · 12-21")]
    for i, (num, lab) in enumerate(stats):
        x = 120 + i * 420
        d.text(p, x, 560, 200, num, size=34, weight=800, color=ON, lh="100%")
        d.text(p, x + 130, 586, 250, lab, size=BODY, weight=400, color=VAR)

    d.text(p, 120, 700, 1680, "按 git log 全量 108 条统计 · d36499b → faaf5ce · 单日峰值 27（12-21）", size=CAP, weight=400, color=DIM)


def s09(d):
    p = d.frame(9, "09 工程纵深 · 性能 105 秒到 18.9 秒")
    header(d, p, 9, "工程纵深 · 性能", "105 秒到 18.9 秒：把等待压下去", "冷启时间 · 改前 → 改后")

    d.text(p, 120, 270, 500, "105s", size=64, weight=800, color=OUTLINE, lh="100%")
    d.text(p, 400, 290, 160, "→", size=64, weight=500, color=PRIMARY)
    d.text(p, 520, 270, 600, "18.9s", size=64, weight=800, color=BRIGHT, lh="100%")
    d.text(p, 120, 390, 1000, "冷启动 · 耗时 −82% · 72 小节整曲 90.0s", size=BODY, weight=400, color=VAR)

    d.text(p, 120, 470, 120, "改前", size=BODY, weight=500, color=VAR)
    d.rect(p, 220, 470, 1100, 20, fill=HIGHEST)
    d.text(p, 1340, 469, 120, "105s", size=BODY, weight=600, color=VAR)
    d.text(p, 120, 516, 120, "改后", size=BODY, weight=500, color=BRIGHT)
    d.rect(p, 220, 516, 198, 20, fill=PRIMARY)
    d.text(p, 440, 515, 120, "18.9s", size=BODY, weight=600, color=BRIGHT)

    stats = [("1.5s", "缓存命中"), ("75.8 → 1.8s", "重启 · stem 缓存"), ("6 → 4", "次采样 · 段落复用"), ("1.03ms", "换版 · 无塌陷")]
    for i, (num, lab) in enumerate(stats):
        x = 120 + i * 420
        d.rect(p, x, 600, 405, 132, fill=LOW, rad=14, stroke=HIGHEST, sw=1)
        d.text(p, x + 22, 612, 360, num, size=H2, weight=700, color=ON)
        d.text(p, x + 22, 664, 360, lab, size=CAP, weight=400, color=VAR)

    d.text(p, 120, 780, 1680, "P1 stem 缓存 → P1-2 段落复用 → P2 CUDA + batch · 换版交叉 5ms", size=CAP, weight=400, color=DIM)


def s10(d):
    p = d.frame(10, "10 工程纵深 · LOD 1.2Mbps 首屏快 37%")
    header(d, p, 10, "工程纵深 · LOD", "1.2Mbps 下，首屏快 37%", "低清套件先出 → 高清无缝替换")

    cards = [
        ("26.0s → 16.3s", "ready · −37.2%"),
        ("48.1s → 19.6s", "d,e ready · −59.4%"),
        ("1.87MB → 863KB", "amp_anim_lod.glb · −53.9%"),
    ]
    for i, (big, lab) in enumerate(cards):
        x = 120 + i * 568
        d.rect(p, x, 270, 544, 150, fill=LOW, rad=18, stroke=HIGHEST, sw=1)
        d.text(p, x + 24, 284, 500, big, size=H2, weight=700, color=BRIGHT)
        d.text(p, x + 24, 344, 500, lab, size=CAP, weight=500, color=VAR)

    bullets = [
        "LOD-first：162KB 低清先出，再无缝升 HD",
        "bake_lod：210 张 · 1/4 尺寸 · 162KB",
        "终态 HD 与改前：0.000 像素差",
        "400kbps：改前超时失败 → 改后 46.4s ready",
        "整页：ready 32.2→22.8s（−29%）· 门禁 47.1→26.5s（−43.8%）",
    ]
    yy = 470
    for b in bullets:
        d.text(p, 120, yy, 32, "–", size=BODY, weight=600, color=PRIMARY)
        d.text(p, 158, yy, 900, b, size=BODY, weight=400, color=ON)
        yy += 52

    # raw bake texture: HD vs LOD swatch (original asset, not screenshot)
    fr = sub(d, p, "s10a", 1150, 470, 240, 240, fill=BG, rad=12)
    d.image(fr, ROOT / "docs" / "assets" / "models" / "bake" / "a" / "bake_Material_17.webp", 0, 0, 240, 240, "bake HD")
    d.text(p, 1150, 718, 240, "bake · 2048²", size=CAP, weight=400, color=DIM)
    fr2 = sub(d, p, "s10b", 1420, 470, 240, 240, fill=BG, rad=12)
    d.image(fr2, ROOT / "docs" / "assets" / "models" / "bake_lod" / "a" / "bake_Material_17.webp", 0, 0, 240, 240, "bake LOD")
    d.text(p, 1420, 718, 240, "bake_lod · 512²", size=CAP, weight=400, color=DIM)



def s11(d):
    p = d.frame(11, "11 验收与证据 · 三道 Gate")
    header(d, p, 11, "验收与证据", "三道 Gate，每条都能复跑")

    gates = [
        ("GATE 1 · 音频连续性", "3/3", ["尾部静音 12.9 / 22.9 / 15.5 ms（阈 <100ms）", "切换误差 0.000 / 0.000 / 0.008 ms（阈 <10ms）", "SteelSeries Sonar - Media 锁定 PASS"]),
        ("GATE 2 · 节奏独立", "42/42", ["airiness 0.60 → 最小休止 59.1%（阈 ≥35%）", "双风格与情绪可测 PASS", "节奏底座独立（关 Lead 仍推进）"]),
        ("GATE 3 · 全链路", "36/36", ["page 3/3 · env 4/4 · longrun 60/60", "117 次切换 · 0 错误", "无空壳控件 · 环境联动 · 持久化"]),
    ]
    for i, (name, score, lines) in enumerate(gates):
        x = 120 + i * 568
        d.rect(p, x, 260, 544, 380, fill=LOW, rad=22, stroke=HIGHEST, sw=1)
        d.text(p, x + 26, 280, 480, name, size=22, weight=600, color=PRIMARY, ls="4%")
        d.text(p, x + 26, 316, 300, score, size=H1, weight=800, color=BRIGHT, lh="100%")
        d.text(p, x + 310, 350, 120, "PASS", size=BODY, weight=600, color=PRIMARY)
        yy = 420
        for ln in lines:
            d.text(p, x + 26, yy, 490, ln, size=15, weight=400, color=VAR, lh="135%")
            yy += 52

    d.rect(p, 120, 670, 1680, 70, fill=PC, rad=14)
    d.text(p, 148, 688, 1620, "30 分钟长跑：60 次采样 · 0 错误 · 117 次切换 ｜ UI 审计 98.8 / 100 ｜ 色板 16/16 PASS", size=BODY, weight=500, color=OPC)
    d.text(p, 120, 772, 1680, "可复跑：python scripts/verify_gate1.py / verify_gate2.py / verify_gate3.py / long_run.py", size=CAP, weight=500, color=DIM)
    d.text(p, 120, 806, 1680, "数字来源：data/_p3_after/gate1-3.log · data/segments/longrun.json", size=CAP, weight=400, color=OUTLINE)


def s12(d):
    p = d.frame(12, "12 致谢 · 谢谢 欢迎提问")
    d.image(p, VDTM / "beauty_f096.png", 0, 0, 1920, 1080, "VDTM raw f096")
    d.rect(p, 0, 0, 1920, 1080, fill="#0B0E12B8")
    d.text(p, 120, 58, 900, "JAZZAMBIENT V3 · 2026 课程汇报", size=CAP, weight=600, color=PRIMARY, ls="8%")
    d.text(p, 120, 260, 1200, "谢谢 · 欢迎提问", size=120, weight=800, color=ON)
    d.text(p, 120, 430, 1200, "Juke · 为这间房即兴", size=H2, weight=600, color=BRIGHT)
    d.text(p, 120, 500, 1000, "一个不播放歌单的爵士氛围引擎 · Jazz, in real time", size=BODY, weight=400, color=VAR)
    d.text(p, 120, 1006, 800, "JazzAmbient v3 · 2026.12 · 课程汇报", size=CAP, weight=400, color=DIM, ls="2%")
    d.text(p, 1660, 1016, 140, "12 / 12", size=CAP, weight=500, color=DIM, align="right")


def main():
    d = Deck()
    d.add("page.rename", {"name": "JazzAmbient v3 · 课程汇报 · 12 页"})
    for fn in (s01, s02, s03, s04, s05, s06, s07, s08, s09, s10, s11, s12):
        fn(d)
    out = P / "deck_build_script.json"
    out.write_text(json.dumps(d.steps, ensure_ascii=False), encoding="utf-8")
    print("steps:", len(d.steps), "->", out)


if __name__ == "__main__":
    main()
