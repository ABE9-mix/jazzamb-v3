# -*- coding: utf-8 -*-
"""JazzAmbient v3 课程汇报 · FigCraft 1920×1080 演示文稿构建脚本。
输出：presentation/deck_build_script.json → figcraft-cli run --out presentation/jazzamb-v3-course-deck.figcraft
"""
import json
from pathlib import Path

ROOT = Path(r"F:\Audio\jazzamb-v3")
P = ROOT / "presentation"
M = ROOT / "data" / "m3site"

# ---- web design tokens (docs/index.html :root) ----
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
TOTAL = 14


class Deck:
    def __init__(self):
        self.steps = []
        self.n = 0

    def _ref(self, key):
        self.n += 1
        return {"$ref": f"e{self.n}_{key}"}

    def add(self, command, params, asname=None):
        step = {"command": command, "params": params}
        if asname:
            step["as"] = asname
        self.steps.append(step)

    def frame(self, idx, name, x=None, y=None, w=1920, h=1080, fill=BG, clip=True):
        if x is None:
            x = ((idx - 1) % 4) * 2040
        if y is None:
            y = ((idx - 1) // 4) * 1200
        asname = f"s{idx:02d}"
        self.add("node.create", {
            "type": "frame", "x": x, "y": y, "width": w, "height": h, "name": name,
            "props": {"fills": [fill], "clip": clip},
        }, asname=asname)
        return {"$ref": asname}

    # ---------- primitives (all take a parent ref) ----------
    def text(self, p, x, y, w, txt, size=30, weight=400, color=ON, lh="140%",
             ls=None, align="left", name="", h=None, va=None):
        props = {"fontFamily": "MiSans", "fontWeight": weight, "fontSize": size,
                 "fills": [color], "lineHeight": lh, "textAlign": align}
        if ls is not None:
            props["letterSpacing"] = ls
        params = {"type": "text", "parent": p, "text": txt, "x": x, "y": y, "width": w,
                  "name": name or txt[:30], "props": props}
        if h is not None:
            params["height"] = h
            props["textAutoResize"] = "none"
            if va:
                props["textAlignVertical"] = va
        self.add("node.create", params)

    def rect(self, p, x, y, w, h, fill=None, rad=0, stroke=None, sw=1,
             alpha=None, name="", effects=None, smooth=None):
        props = {}
        if fill is not None:
            props["fills"] = [fill]
        if rad:
            props["cornerRadius"] = rad
        if stroke:
            props["strokes"] = [stroke]
            props["strokeWeight"] = sw
            props["strokeAlign"] = "inside"
        if alpha is not None:
            props["opacity"] = alpha
        if effects:
            props["effects"] = effects
        if smooth is not None:
            props["cornerSmoothing"] = smooth
        self.add("node.create", {"type": "rectangle", "parent": p, "x": x, "y": y,
                                  "width": w, "height": h, "name": name, "props": props})

    def ellipse(self, p, x, y, w, h, fill=None, stroke=None, sw=1, name="", effects=None, opacity=None):
        props = {}
        if fill is not None:
            props["fills"] = [fill]
        if stroke:
            props["strokes"] = [stroke]
            props["strokeWeight"] = sw
        if effects:
            props["effects"] = effects
        if opacity is not None:
            props["opacity"] = opacity
        self.add("node.create", {"type": "ellipse", "parent": p, "x": x, "y": y,
                                  "width": w, "height": h, "name": name, "props": props})

    def image(self, p, path, x, y, w, h, name=""):
        self.add("image.place", {"path": str(path), "parent": p, "x": x, "y": y,
                                 "width": w, "height": h, "name": name or "image"})

    def rule(self, p, x, y, w, color=HIGHEST, h=1):
        self.rect(p, x, y, w, h, fill=color, name="rule")

    def glow(self, p, x, y, w, h, color="#E8A33D16"):
        self.ellipse(p, x, y, w, h, fill=color, name="glow",
                     effects=[{"type": "layerBlur", "radius": 120}])


# ---------- shared chrome ----------
def chrome(d, p, idx, kicker):
    # page badge
    d.rect(p, 120, 58, 60, 60, fill=PC, rad=14, name="page badge")
    d.text(p, 120, 58, 60, f"{idx:02d}", size=22, weight=700, color=OPC, align="center",
           h=60, va="middle", name="page no")
    d.text(p, 200, 71, 900, kicker, size=22, weight=500, color=VAR, ls="4%")
    d.text(p, 1300, 72, 500, "JUKE · 自动乐队爵士", size=20, weight=400, color=DIM, align="right", ls="4%")
    d.rule(p, 120, 1006, 1680, HIGHEST)
    d.text(p, 120, 1020, 500, "JAZZAMBIENT V3 · 课程汇报", size=17, weight=400, color=OUTLINE, ls="6%")
    d.text(p, 1600, 1020, 200, f"{idx:02d} / {TOTAL:02d}", size=17, weight=500, color=DIM, align="right")


def title(d, p, x, y, text, size=78, w=1500, color=ON, weight=800, lh="115%"):
    d.text(p, x, y, w, text, size=size, weight=weight, color=color, lh=lh)


# =====================================================================
def s01(d):
    p = d.frame(1, "01 Cover · Juke · 为这间房即兴")
    # soft glow behind screenshot
    d.glow(p, 1050, 180, 900, 760, "#E8A33D18")

    # top bar
    d.rect(p, 120, 64, 30, 30, fill=PRIMARY, rad=8)
    d.rect(p, 128, 72, 4, 14, fill=BG, rad=2)
    d.rect(p, 135, 68, 4, 22, fill=BG, rad=2)
    d.rect(p, 142, 75, 4, 8, fill=BG, rad=2)
    d.text(p, 162, 62, 300, "Juke", size=30, weight=700, color=ON, lh="120%")
    d.text(p, 250, 70, 300, "自动乐队爵士", size=20, weight=400, color=DIM, ls="4%")
    d.text(p, 1200, 70, 600, "2026 课程汇报 · JAZZAMBIENT V3", size=20, weight=400, color=DIM, align="right", ls="4%")

    d.text(p, 120, 236, 900, "JAZZAMBIENT V3 · 2026", size=24, weight=500, color=VAR, ls="8%")
    d.text(p, 112, 292, 900, "Juke", size=300, weight=800, color=ON, lh="100%")
    # amber full stop after the wordmark
    d.rect(p, 846, 505, 46, 46, fill=PRIMARY, name="amber period")
    d.text(p, 120, 590, 900, "为这间房即兴", size=112, weight=600, color=ON, lh="115%")
    d.text(p, 120, 760, 900, "一个不播放歌单的爵士氛围引擎  ·  Jazz, in real time", size=34, weight=400, color=VAR)
    d.text(p, 120, 892, 880, "108 次提交  ·  31 天  ·  1 个产品", size=22, weight=500, color=DIM, ls="2%")
    d.text(p, 120, 1016, 800, "课程汇报 · [课程名称] · [汇报人占位] · 2026.12", size=19, weight=400, color=OUTLINE, ls="2%")

    # right screenshot card
    d.rect(p, 1070, 290, 760, 434, fill=LOW, rad=24,
           effects=[{"type": "dropShadow", "color": "#00000080", "offset": [0, 24], "radius": 60, "spread": 0, "blend": "normal"}])
    d.image(p, M / "force3d-ready-1440.png", 1070, 290, 760, 416, "hero screenshot")
    d.text(p, 1070, 744, 760, "官网 01 · 封面 · 2026-12-28 最终版", size=20, weight=400, color=DIM, ls="2%")
    d.text(p, 1600, 1018, 200, "01 / 14", size=18, weight=500, color=DIM, align="right")


def s02(d):
    p = d.frame(2, "02 What · 不播放歌单的爵士氛围引擎")
    chrome(d, p, 2, "01 / 它是什么")
    # amber statement rule
    d.rect(p, 120, 208, 4, 470, fill=PRIMARY)
    d.text(p, 156, 206, 880, "不播放歌单的\n爵士氛围引擎", size=112, weight=800, color=ON, lh="112%")
    d.text(p, 156, 520, 820, "常驻后台的自适应爵士氛围引擎。\n像房间里有一支懂分寸的乐队。", size=40, weight=500, color=VAR, lh="150%")
    d.text(p, 156, 740, 820, "不是播放器，是驻场。", size=56, weight=600, color=BRIGHT)
    d.text(p, 156, 816, 820, "这不是“播放器”，是“驻场”。  —  PROJECT STATEMENT", size=20, weight=400, color=DIM, ls="4%")

    # right list card
    d.rect(p, 1070, 208, 730, 700, fill=LOW, rad=24, stroke=HIGHEST)
    d.text(p, 1110, 248, 600, "五个关键词", size=22, weight=500, color=DIM, ls="8%")
    items = [
        ("01", "歌单会断，环境音没内容，乐手请不起"),
        ("02", "不是播放器，是驻场"),
        ("03", "常驻后台，持续、平滑地演奏"),
        ("04", "房间与人的状态，都是输入"),
        ("05", "不重复，可响应，不出错"),
    ]
    yy = 306
    for i, (num, txt) in enumerate(items):
        d.text(p, 1110, yy + 6, 50, num, size=22, weight=600, color=PRIMARY)
        d.text(p, 1160, yy, 600, txt, size=30, weight=500, color=ON, lh="130%")
        if i < 4:
            d.rule(p, 1110, yy + 78, 650, HIGHEST)
        yy += 116


def s03(d):
    p = d.frame(3, "03 项目理念 · 三条设计信条")
    chrome(d, p, 3, "02 / 项目理念")
    d.text(p, 120, 172, 820, "为这间房即兴，\n靠三条设计信条", size=92, weight=800, color=ON, lh="112%")
    d.text(p, 120, 936, 760, "爵士不是审美偏好，是工程判断。", size=30, weight=600, color=BRIGHT)
    d.text(p, 120, 974, 760, "规则写成约束，约束之内是即兴空间。", size=22, weight=400, color=VAR)

    blocks = [
        ("01", "双风格并行", "日系俱乐部爵士 × 美式摇摆", "105–124 BPM  ｜  130–145 BPM"),
        ("02", "节奏底座独立", "鼓、贝斯、和声常驻；旋律可退场，底座不断", "Rhythm & Harmony Bus · 低延迟独立常驻"),
        ("03", "留白是硬指标", "airiness ≥ 0.60 → 每 4 小节休止 ≥ 35%", "实测最低 59.1% · 2 小节一个呼吸单元"),
    ]
    yy = 428
    for i, (num, ttl, desc, meta) in enumerate(blocks):
        if i > 0:
            d.rule(p, 120, yy - 20, 760, HIGHEST)
        d.text(p, 120, yy, 46, num, size=20, weight=600, color=PRIMARY, ls="2%")
        d.text(p, 172, yy - 8, 700, ttl, size=40, weight=600, color=ON)
        d.text(p, 172, yy + 48, 720, desc, size=25, weight=400, color=VAR)
        d.text(p, 172, yy + 86, 720, meta, size=19, weight=400, color=DIM, ls="2%")
        yy += 168

    d.rect(p, 940, 260, 860, 470, fill=LOW, rad=24)
    d.image(p, M / "force3d-idea-1440.png", 940, 260, 860, 470, "why jazz screenshot")
    d.text(p, 940, 744, 860, "官网 02 · 理念（Why jazz）· 2026-12-28 最终版", size=20, weight=400, color=DIM, ls="2%")


def s04(d):
    p = d.frame(4, "04 系统架构 · 四层解耦 双通道")
    chrome(d, p, 4, "03 / 系统架构")
    title(d, p, 120, 168, "四层解耦，双通道各司其职", 76)
    d.text(p, 1170, 212, 630, "4 层 · 2 通道 · 3 契约 · 5 声部", size=22, weight=500, color=DIM, align="right", ls="2%")

    # ----- four layer stack -----
    def layerbox(y, h, name, sub):
        d.rect(p, 120, y, 940, h, fill=LOW, rad=16, stroke=OV, sw=1)
        d.text(p, 144, y + 12, 800, name, size=30, weight=600, color=ON)
        d.text(p, 144, y + 54, 800, sub, size=21, weight=400, color=VAR)

    layerbox(258, 92, "L1 · 感知与控制层  Input", "光线 · 温湿度 · 人  →  MoodState")
    d.text(p, 560, 348, 60, "↓", size=28, weight=500, color=PRIMARY, align="center")
    layerbox(384, 92, "L2 · 氛围映射层  Mapper", "状态 → 风格 · 速度 · 密度 · 留白")
    d.text(p, 560, 474, 60, "↓", size=28, weight=500, color=PRIMARY, align="center")

    # L3 with two buses
    d.rect(p, 120, 510, 940, 236, fill=LOW, rad=16, stroke=PRIMARY, sw=1.5)
    d.text(p, 144, 522, 800, "L3 · 独立生成层  Engine", size=30, weight=600, color=ON)
    d.text(p, 880, 530, 160, "双通道", size=20, weight=600, color=PRIMARY, align="right")
    d.rect(p, 144, 584, 440, 132, fill=CONT, rad=12)
    d.text(p, 164, 598, 400, "A  ·  Rhythm & Harmony Bus", size=24, weight=600, color=OPC)
    d.text(p, 164, 640, 400, "和声大脑 + 鼓 + 贝斯 + 铺底", size=21, weight=400, color=VAR)
    d.text(p, 164, 670, 400, "常驻 · 低延迟 · 不断", size=18, weight=400, color=DIM)
    d.rect(p, 596, 584, 440, 132, fill=CONT, rad=12)
    d.text(p, 616, 598, 400, "B  ·  Lead & Motif Bus", size=24, weight=600, color=OPC)
    d.text(p, 616, 640, 400, "偶发动机 / 旋律插件", size=21, weight=400, color=VAR)
    d.text(p, 616, 670, 400, "高留白 · 可插拔替换算法", size=18, weight=400, color=DIM)

    d.text(p, 560, 744, 60, "↓", size=28, weight=500, color=PRIMARY, align="center")
    layerbox(776, 92, "L4 · 调度与混音输出层", "单调时钟前瞻调度 + 双 Deck 小节对齐 · 指定声卡 / VST 输出")

    # contract chips bottom
    labels = ["MoodState", "MusicalParams", "NoteEvent"]
    xs = [120, 470, 840]
    for i, lab in enumerate(labels):
        d.rect(p, xs[i], 896, 270 if i < 2 else 220, 46, fill=PC, rad=999)
        d.text(p, xs[i], 902, 270 if i < 2 else 220, lab, size=22, weight=600, color=OPC, align="center")
        if i < 2:
            d.text(p, xs[i] + 272, 896, 84, "→", size=30, weight=500, color=PRIMARY, align="center")

    # ----- right: data contracts -----
    d.text(p, 1110, 274, 690, "三份数据契约", size=30, weight=600, color=ON)
    d.text(p, 1110, 318, 690, "层间只认这三份数据，改一层不连坐", size=20, weight=400, color=DIM)
    contracts = [
        ("MoodState · 输入", "style · mood · energy · airiness · warmth · tension\n+ 环境遥测：lux / color_temp_kelvin / occupancy / temperature / time_of_day"),
        ("MusicalParams · 映射", "style · bpm · swing · density · airiness · warmth · tension\nbars_per_segment"),
        ("NoteEvent · 生成", "beat · pitch · duration · velocity · bus · voice\nbus = rhythm / harmony / lead  ·  voice = drums / bass / comp / pad / lead"),
    ]
    yy = 366
    for name, body in contracts:
        d.rect(p, 1110, yy, 690, 168, fill=LOW, rad=16, stroke=HIGHEST)
        d.text(p, 1134, yy + 14, 640, name, size=23, weight=600, color=PRIMARY)
        d.text(p, 1134, yy + 52, 640, body, size=18, weight=400, color=VAR, lh="150%")
        yy += 182

    d.text(p, 1110, 930, 690, "接口：map_mood() → generate_rhythm_harmony() / generate_lead()", size=18, weight=400, color=DIM)


# =====================================================================
def sub(d, p, key, x, y, w, h, fill=LOW, rad=24, stroke=None):
    asname = f"f_{key}"
    props = {"fills": [fill], "clip": True, "cornerRadius": rad}
    if stroke:
        props["strokes"] = [stroke]
        props["strokeWeight"] = 1
        props["strokeAlign"] = "inside"
    d.add("node.create", {"type": "frame", "x": x, "y": y, "width": w, "height": h, "name": f"card-{key}", "parent": p, "props": props}, asname=asname)
    return {"$ref": asname}


def s05(d):
    p = d.frame(5, "05 产品与体验 · 官网六屏")
    chrome(d, p, 5, "04 / 产品与体验 · 官网六屏")
    title(d, p, 120, 168, "官网六屏，读完一个声音产品", 76)
    d.text(p, 120, 270, 1500, "01–03 sticky 3D 舞台  ·  04–06 文档流  —  每一屏只回答一个问题，不写长段落", size=22, weight=400, color=VAR)

    cards = [
        ("01", "封面", "不播放歌单。让一支爵士乐队，为这间房即兴。"),
        ("02", "理念 · Why jazz", "爵士不是审美偏好，是工程判断。"),
        ("03", "试听 · Live Demo", "听见它此刻的即兴。"),
        ("04", "场景与默认值", "四种场合，四套默认值。"),
        ("05", "机制与原理", "房间在变，音乐就变。L1–L4。"),
        ("06", "下载", "把乐队带回家。 60.8 MB / 374.5 MB"),
    ]
    for i, (num, name, desc) in enumerate(cards):
        col = i % 3
        row = i // 3
        x = 120 + col * 568
        y = 318 + row * 328
        d.rect(p, x, y, 544, 308, fill=LOW, rad=24, stroke=HIGHEST, sw=1)
        d.text(p, x + 28, y + 24, 100, num, size=58, weight=800, color=PRIMARY, lh="100%")
        d.text(p, x + 128, y + 32, 390, name, size=40, weight=600, color=ON)
        d.text(p, x + 28, y + 130, 490, desc, size=28, weight=400, color=ON, lh="140%")
        tag = "sticky 3D" if i < 3 else "文档流"
        d.text(p, x + 28, y + 250, 490, tag, size=18, weight=500, color=DIM, ls="4%")


def s06(d):
    p = d.frame(6, "06 产品与体验 · 3D 舞台")
    chrome(d, p, 6, "05 / 产品与体验 · 3D 舞台")
    title(d, p, 120, 168, "滚动即镜头，3D 功放一镜到底", 76)

    shots = [
        ("force3d-ready-1440.png", "01 · 封面", "p = 0 · 功放全景，slogan 就在眼前"),
        ("force3d-idea-1440.png", "02 · 理念（Why jazz）", "镜头推到顶面 · Why jazz 三卡"),
        ("force3d-deeplink-92-1440.png", "03 · 试听（Live Demo）", "镜头落在旋钮 · p = 0.92"),
    ]
    for i, (fn, cap, subc) in enumerate(shots):
        x = 120 + i * 576
        fr = sub(d, p, f"s6{i}", x, 300, 528, 289, fill=LOW, rad=16)
        d.image(fr, M / fn, 0, 0, 528, 289, fn)
        d.text(p, x, 600, 528, cap, size=28, weight=600, color=ON)
        d.text(p, x, 642, 528, subc, size=20, weight=400, color=DIM)
        if i < 2:
            d.text(p, x + 528, 400, 48, "→", size=36, weight=500, color=PRIMARY, align="center")

    d.text(p, 120, 770, 1680, "同一个 GLB 贯穿三屏，滚动就是镜头", size=46, weight=600, color=ON)
    d.text(p, 120, 844, 1680, "Blender 烘焙相机动画 · 实时渲染，不是视频　｜　12-28：3D 成为强制路径，静态图兜底取消", size=24, weight=400, color=VAR)
    d.text(p, 120, 900, 1680, "3 个 sticky 场景  ·  p 0 → 0.92  ·  1 个 GLB 模型", size=20, weight=500, color=DIM, ls="2%")


def s07(d):
    p = d.frame(7, "07 产品与体验 · 场景与默认值")
    chrome(d, p, 7, "06 / 产品与体验 · 场景与默认值")
    title(d, p, 120, 168, "四种场合，四套默认值", 76)
    d.text(p, 120, 256, 1600, "不是四张歌单，也不是一台调音台 —— 音乐有默认值，界面只留必要的动作", size=22, weight=400, color=VAR)

    scenes = [
        ("01", "餐厅 · 晚间", "不抢谈话，能待久", "restaurant.webp", "0.62", "0.38"),
        ("02", "家庭 · 客厅", "有存在感，不打扰", "living.webp", "0.45", "0.55"),
        ("03", "酒吧 · 夜间", "有氛围，有节奏", "bar.webp", "0.30", "0.72"),
        ("04", "书房 · 工作", "帮助专注", "study.webp", "0.78", "0.24"),
    ]
    for i, (num, name, line, img, air, den) in enumerate(scenes):
        x = 120 + i * 426
        fr = sub(d, p, f"s7{i}", x, 300, 402, 600, fill=LOW, rad=24)
        d.image(fr, ROOT / "docs" / "assets" / "img" / "scenes" / img, 0, 0, 402, 226, name)
        d.rect(fr, 0, 226, 402, 374, fill=LOW)
        d.text(fr, 24, 244, 350, f"{num} · {name}", size=22, weight=600, color=PRIMARY)
        d.text(fr, 24, 284, 350, line, size=36, weight=600, color=ON)
        d.text(fr, 24, 372, 160, "airiness", size=18, weight=400, color=DIM, ls="4%")
        d.text(fr, 24, 396, 180, air, size=60, weight=700, color=BRIGHT, lh="100%")
        d.text(fr, 220, 372, 160, "density", size=18, weight=400, color=DIM, ls="4%")
        d.text(fr, 220, 396, 180, den, size=60, weight=700, color=BRIGHT, lh="100%")

    d.text(p, 120, 940, 1680, "场景是起点，之后由房间与人继续改写。", size=22, weight=400, color=DIM)


def s08(d):
    p = d.frame(8, "08 硬件构想 · 像功放 也像会呼吸的家具")
    chrome(d, p, 8, "07 / 硬件构想")
    title(d, p, 120, 168, "像功放，也像会呼吸的家具", 76)

    # ---- device schematic (concept, not a photo) ----
    d.rect(p, 120, 300, 800, 420, rad=30, fill="#151A21", stroke=OV, sw=1.5)
    # top face sheen
    d.rect(p, 126, 306, 788, 120, rad=24, fill="#232C37")
    # grille
    d.rect(p, 170, 560, 400, 46, rad=23, fill="#0B0E12", stroke="#4A3415", sw=1.5)
    for i in range(9):
        d.rect(p, 190 + i * 40, 572, 24, 22, rad=4, fill="#3E4A5A")
    # knob
    d.ellipse(p, 690, 470, 150, 150, fill="#34322A", stroke="#6B7A8C", sw=1.5)
    d.ellipse(p, 690, 470, 150, 150, fill=None, stroke="#E8A33D", sw=2, opacity=0.7)
    d.ellipse(p, 712, 492, 106, 106, fill="#4A3415")
    d.ellipse(p, 736, 516, 58, 58, fill="#E8A33D")
    # labels
    d.text(p, 170, 640, 300, "360 mm × 240 mm × 100 mm", size=20, weight=500, color=VAR)
    d.text(p, 170, 676, 300, "卧式无屏 · 只留一个旋钮", size=20, weight=400, color=DIM)
    d.text(p, 660, 640, 300, "42mm 旋钮 + 2mm 导光环", size=20, weight=500, color=VAR)
    d.text(p, 120, 750, 800, "「午夜蓝调」：海军蓝铝 + 胡桃木 + 黄铜", size=24, weight=500, color=ON, ls="1%")

    # ---- six spec cards ----
    specs = [
        ("形 态", "360×240×100 mm", "卧式无屏，只留一个旋钮"),
        ("交 互", "42mm 旋钮 + 2mm 导光环", "手不靠屏"),
        ("C M F · 午夜蓝调", "海军蓝铝 + 胡桃木 + 黄铜", "像会呼吸的家具"),
        ("感 知", "OPT3001 · SHT40 · LD2410B", "光 · 温湿度 · 存在"),
        ("主 控", "RK3576 · 6 TOPS NPU", "8GB / 64GB"),
        ("声 学", "ES9038Q2M → TPA3116D2", "4Ω 20W×2 · 无风扇 · BOM < ¥1,200"),
    ]
    for i, (k, v, s2) in enumerate(specs):
        col = i % 2
        row = i // 2
        x = 980 + col * 425
        y = 300 + row * 148
        d.rect(p, x, y, 405, 132, fill=LOW, rad=16, stroke=HIGHEST, sw=1)
        d.text(p, x + 22, y + 12, 360, k, size=18, weight=500, color=PRIMARY, ls="6%")
        d.text(p, x + 22, y + 44, 360, v, size=24, weight=600, color=ON)
        d.text(p, x + 22, y + 88, 360, s2, size=18, weight=400, color=DIM)

    d.text(p, 980, 760, 830, "主控 ¥1,168 · 目标 BOM < ¥1,200　｜　无风扇 · 4Ω 20W×2", size=19, weight=400, color=VAR)
    d.text(p, 120, 940, 1680, "硬件为概念设计，不是实物　—　软件 v7.1 已跑", size=20, weight=500, color=DIM)


def s09(d):
    p = d.frame(9, "09 开发历程 · 总览 时间线")
    chrome(d, p, 9, "08 / 开发历程 · 总览")
    title(d, p, 120, 168, "31 天，108 次提交，六个阶段", 76)
    d.text(p, 1360, 216, 440, "首提交 d36499b → 末提交 faaf5ce", size=18, weight=400, color=DIM, align="right")

    phases = [
        ("11-27 → 12-02", "29", "① 引擎成形", "v4.3→v7.1 · 曲式 · 护栏 · Gate"),
        ("12-09", "25", "② 界面与发布", "M3 界面 · 发布页 · 体验版"),
        ("12-16", "8", "③ 3D 功放登场", "hero 3D 功放"),
        ("12-21", "27", "④ 3D 官网重造", "Blender 烘焙镜头 · 渐进烘焙"),
        ("12-22 → 12-23", "15", "⑤ 官网定稿", "场景展示 · webp −68% · 门禁"),
        ("12-26 → 12-28", "4", "⑥ 哼唱与 LOD", "Basic Pitch · 强制 3D · LOD"),
    ]
    x0 = 120
    cw = 280
    for i, (date, cnt, name, kw) in enumerate(phases):
        cx = x0 + cw * i
        d.text(p, cx, 262, cw, date, size=21, weight=500, color=VAR, align="center")
        d.text(p, cx, 300, cw, cnt, size=88, weight=800, color=BRIGHT, align="center", lh="100%")
        d.text(p, cx, 386, cw, "次提交", size=16, weight=400, color=DIM, align="center", ls="4%")
        d.text(p, cx, 416, cw, name, size=29, weight=600, color=ON, align="center")
    # timeline line + dots
    d.rect(p, 120, 490, 1680, 3, fill=OV)
    for i in range(6):
        cx = x0 + cw * i + cw // 2
        d.ellipse(p, cx - 8, 482, 18, 18, fill=PRIMARY)
        d.text(p, x0 + cw * i, 510, cw, phases[i][3], size=18, weight=400, color=DIM, align="center")

    # bottom statistics
    stats = [("108", "次提交"), ("13", "个活跃日"), ("31", "天跨度"), ("27", "单日峰值 · 12-21")]
    for i, (num, lab) in enumerate(stats):
        x = 120 + i * 420
        d.text(p, x, 690, 180, num, size=88, weight=800, color=ON, lh="100%")
        d.text(p, x + 190, 728, 230, lab, size=22, weight=400, color=VAR)
    d.text(p, 120, 830, 1680, "按 git log 全量 108 条统计  ·  13 个活跃日  ·  单日峰值 27 次（12-21）  ·  d36499b → faaf5ce", size=20, weight=400, color=DIM, ls="1%")


def s10(d):
    p = d.frame(10, "10 开发历程 · 四个转折")
    chrome(d, p, 10, "09 / 开发历程 · 关键转折")
    title(d, p, 120, 168, "四个转折，从能跑走到能扛", 76)

    cards = [
        ("01", "12-01", "性 能", "105 秒 → 18.9 秒", "冷启从 105 秒压到 18.9 秒。", "−82% 算术 · 缓存命中 1.5s"),
        ("02", "12-16 → 12-21", "观 感", "3D 功放 → 烘焙镜头", "从首版 3D 到 Blender 烘焙镜头。", "滚动即镜头 · 1 个 GLB"),
        ("03", "12-22 → 12-28", "弱 网", "webp −68% →\nLOD −37%", "烘焙贴图压缩，再加一层低清 LOD。", "1.2Mbps ready −37.2%"),
        ("04", "12-26", "入 口", "Basic Pitch 哼唱", "从三种输入到四种输入。", "230KB ONNX · 首转写约 2s"),
    ]
    for i, (num, date, name, big, desc, meta) in enumerate(cards):
        x = 120 + i * 426
        d.rect(p, x, 300, 402, 560, fill=LOW, rad=24, stroke=HIGHEST, sw=1)
        d.text(p, x + 26, 324, 120, num, size=24, weight=600, color=PRIMARY)
        d.text(p, x + 250, 326, 126, date, size=18, weight=400, color=DIM, align="right")
        d.rule(p, x + 26, 382, 350, HIGHEST)
        d.text(p, x + 26, 412, 350, name, size=42, weight=600, color=ON)
        d.text(p, x + 26, 500, 350, big, size=32, weight=800, color=BRIGHT, lh="115%")
        d.text(p, x + 26, 620, 350, desc, size=22, weight=400, color=VAR, lh="140%")
        d.text(p, x + 26, 790, 350, meta, size=18, weight=500, color=DIM)

    d.text(p, 120, 900, 1680, "如果只记四个转折 —— 性能、观感、弱网、入口。", size=22, weight=400, color=DIM)


def s11(d):
    p = d.frame(11, "11 工程纵深 · 性能")
    chrome(d, p, 11, "10 / 工程纵深 · 性能")
    title(d, p, 120, 168, "105 秒到 18.9 秒：把等待压下去", 76)

    # hero numbers
    d.text(p, 120, 292, 660, "105s", size=230, weight=800, color=OUTLINE, lh="100%")
    d.text(p, 690, 360, 200, "→", size=110, weight=500, color=PRIMARY)
    d.text(p, 790, 292, 800, "18.9s", size=230, weight=800, color=BRIGHT, lh="100%")
    d.text(p, 120, 555, 400, "改前 · 冷启约 105 秒", size=20, weight=400, color=DIM)
    d.text(p, 760, 555, 500, "改后 · 冷启 18.9 秒  ·  −82%", size=20, weight=500, color=DIM)

    # bars
    d.text(p, 120, 612, 160, "改前", size=22, weight=500, color=VAR)
    d.rect(p, 250, 606, 1100, 28, fill=HIGHEST)
    d.text(p, 1365, 608, 200, "105s", size=24, weight=600, color=VAR)
    d.text(p, 120, 660, 160, "改后", size=22, weight=500, color=BRIGHT)
    d.rect(p, 250, 654, 198, 28, fill=PRIMARY)
    d.text(p, 465, 656, 200, "18.9s", size=24, weight=600, color=BRIGHT)

    # bottom stats
    stats = [("1.5s", "缓存命中"), ("75.8 → 1.8s", "重启 · stem 缓存"), ("6 → 4", "次采样 · 段落复用"), ("1.03ms", "换版 · 无塌陷")]
    for i, (num, lab) in enumerate(stats):
        x = 120 + i * 420
        d.rect(p, x, 760, 405, 150, fill=LOW, rad=16, stroke=HIGHEST, sw=1)
        d.text(p, x + 24, 772, 360, num, size=52, weight=700, color=ON)
        d.text(p, x + 24, 850, 360, lab, size=20, weight=400, color=VAR)

    d.text(p, 120, 940, 1680, "P1 stem 缓存 → P1-2 段落复用 → P2 CUDA + batch　｜　72 小节整曲 90.0s　｜　换版交叉 5ms", size=19, weight=400, color=DIM)


def s12(d):
    p = d.frame(12, "12 工程纵深 · LOD")
    chrome(d, p, 12, "11 / 工程纵深 · LOD")
    title(d, p, 120, 168, "1.2Mbps 下，首屏快 37%", 76)

    cards = [
        ("26.0s → 16.3s", "ready · −37.2%"),
        ("48.1s → 19.6s", "d,e ready · −59.4%"),
        ("1.87MB → 863KB", "amp_anim_lod.glb · −53.9%"),
    ]
    for i, (big, lab) in enumerate(cards):
        x = 120 + i * 568
        d.rect(p, x, 280, 544, 190, fill=LOW, rad=20, stroke=HIGHEST, sw=1)
        d.text(p, x + 28, 302, 490, big, size=52, weight=700, color=BRIGHT)
        d.text(p, x + 28, 390, 490, lab, size=22, weight=500, color=VAR)

    bullets = [
        "LOD-first：先铺 162KB 低清，再升 HD",
        "bake_lod：210 张 · 1/4 尺寸 · 162KB",
        "0.000 像素差：终态 HD 与改前逐像素一致",
        "400kbps：改前超时失败 → 改后 46.4s ready",
        "整页 1.2Mbps：ready 32.2 → 22.8s（−29%） · 门禁 47.1 → 26.5s（−43.8%）",
    ]
    yy = 520
    for i, b in enumerate(bullets):
        d.text(p, 120, yy, 44, "–", size=26, weight=600, color=PRIMARY)
        d.text(p, 170, yy, 1050, b, size=26, weight=400, color=ON)
        yy += 58

    # right: LOD vs HD images
    fr = sub(d, p, "s12a", 1150, 520, 310, 194, fill=LOW, rad=12)
    d.image(fr, M / "lod-after-1200-lodshot-lod-f1.png", 0, 0, 310, 194, "LOD f1")
    d.text(p, 1150, 720, 310, "LOD 态 · PSNR 45.1 dB", size=18, weight=400, color=DIM)
    fr2 = sub(d, p, "s12b", 1480, 520, 310, 194, fill=LOW, rad=12)
    d.image(fr2, M / "lod-after-fast-shot-f1.png", 0, 0, 310, 194, "HD f1")
    d.text(p, 1480, 720, 310, "HD 终态 · PSNR 43.5 dB", size=18, weight=400, color=DIM)

    d.text(p, 120, 940, 1680, "bake webp：210 张 6.26MB → 1.98MB，−68.4%　｜　LOD 贴图 210 张 162KB　｜　GLB 18 张内嵌 PNG 剥掉 −53.9%", size=19, weight=400, color=DIM)


def s13(d):
    p = d.frame(13, "13 验收与证据 · 三道 Gate")
    chrome(d, p, 13, "12 / 验收与证据")
    title(d, p, 120, 168, "三道 Gate，每条都能复跑", 76)

    gates = [
        ("GATE 1 · 音频连续性", "3/3", ["尾部静音 12.9 / 22.9 / 15.5 ms（阈 <100ms）", "切换误差 0.000 / 0.000 / 0.008 ms（阈 <10ms）", "SteelSeries Sonar - Media 锁定 PASS"]),
        ("GATE 2 · 节奏独立", "42/42", ["airiness 0.60 → 最小休止 59.1%（阈 ≥35%）", "双风格与情绪可测 PASS", "节奏底座独立（关 Lead 仍推进）"]),
        ("GATE 3 · 全链路", "36/36", ["page 3/3 · env 4/4 · longrun 60/60", "117 次切换 · 0 错误", "无空壳控件 · 环境联动 · 持久化"]),
    ]
    for i, (name, score, lines) in enumerate(gates):
        x = 120 + i * 568
        d.rect(p, x, 280, 544, 470, fill=LOW, rad=24, stroke=HIGHEST, sw=1)
        d.text(p, x + 28, 302, 490, name, size=22, weight=600, color=PRIMARY, ls="4%")
        d.text(p, x + 28, 342, 400, score, size=110, weight=800, color=BRIGHT, lh="100%")
        d.text(p, x + 410, 400, 120, "PASS", size=26, weight=600, color=PRIMARY)
        yy = 500
        for ln in lines:
            d.text(p, x + 28, yy, 490, ln, size=20, weight=400, color=VAR, lh="135%")
            yy += 55

    d.rect(p, 120, 786, 1680, 90, fill=PC, rad=16)
    d.text(p, 150, 804, 1600, "30 分钟长跑：60 次采样 · 0 错误 · 117 次切换　｜　UI 审计 98.8 / 100　｜　色板 16/16 PASS", size=28, weight=500, color=OPC)
    d.text(p, 120, 900, 1680, "可复跑：python scripts/verify_gate1.py / verify_gate2.py / verify_gate3.py / long_run.py", size=21, weight=500, color=DIM, ls="1%")
    d.text(p, 120, 944, 1680, "所有数字来自 data/_p3_after/gate1-3.log 与 data/segments/longrun.json", size=18, weight=400, color=OUTLINE)


def s14(d):
    p = d.frame(14, "14 反思与下一步 · 致谢 Q&A")
    chrome(d, p, 14, "13 / 反思与下一步 · Q&A")
    d.text(p, 120, 168, 1500, "下一步，把会即兴的家具做出来", size=76, weight=800, color=ON)

    lines = [
        ("01", "已做到", "v7.1 软件闭环，Gate 1–3 全 PASS"),
        ("02", "仍是构想", "专用硬件 · 毫米波 · 动作识别 · 多房间"),
        ("03", "最痛", "整曲重建 15–60 秒 → 目标 <20 秒"),
        ("04", "听感", "用户旋律优先时，Lead 走 RAG"),
        ("05", "下一步", "RK3566 NPU → 边生成边播 → LoRA"),
    ]
    yy = 292
    for num, k, v in lines:
        d.text(p, 120, yy + 4, 40, num, size=18, weight=600, color=PRIMARY)
        d.text(p, 175, yy, 160, k, size=23, weight=600, color=BRIGHT)
        d.text(p, 360, yy, 900, v, size=27, weight=400, color=ON)
        yy += 62

    d.text(p, 120, 700, 1300, "我们不是在做一个播放器，是在做一台「会即兴的家具」。", size=40, weight=600, color=ON)
    d.text(p, 120, 790, 1200, "谢谢 · 欢迎提问", size=110, weight=800, color=ON)
    d.text(p, 120, 925, 1200, "JazzAmbient v3 · 2026.12 · 课程汇报", size=20, weight=400, color=DIM, ls="4%")
    d.text(p, 1250, 620, 470, "12-23 启动屏 · 正在创建氛围爵士体验", size=18, weight=400, color=DIM)
    fr = sub(d, p, "s14img", 1250, 660, 470, 294, fill=LOW, rad=16)
    d.image(fr, M / "bootv2-1440-final.png", 0, 0, 470, 294, "boot v2")


# =====================================================================
def main():
    d = Deck()
    d.add("page.rename", {"name": "JazzAmbient v3 · 课程汇报 · 14 页"})
    for fn in (s01, s02, s03, s04, s05, s06, s07, s08, s09, s10, s11, s12, s13, s14):
        fn(d)
    out = P / "deck_build_script.json"
    out.write_text(json.dumps(d.steps, ensure_ascii=False), encoding="utf-8")
    print("steps:", len(d.steps), "->", out)


if __name__ == "__main__":
    main()
