# -*- coding: utf-8 -*-
"""高留白主奏旋律层（Lead & Motif Bus）—— v4.2 「向 Transformer 真实旋律靠拢」版

v4.1 的 lead 听感「太规则化 / 散点」：短动机 2~3 音成一组、句间空隙大（平均间隔 0.82 拍）、
长休止占比高（~36%），音域只跨 12 个半音、几乎全是二度级进，起音还被随机微时序打散。
把本地 Transformer 真实输出（generate() 抽出的 lead 事件流）当 ground truth 反推后，
它的旋律特征恰恰相反：乐句长而连贯（句长 ~10 音、间隔 ~0.16 拍、长休止 ~10%）、
音域更宽（跨 ~20 半音）、节奏以八分/十六分推动、起音在网格上（正拍+反拍+2/3 摇摆）、
强拍有和弦咬合。

据此 v4.2 重写 RAG 生成核心（只改本文件，契约签名不变）：

1. **长连贯乐句（治「散点」）**
   动机库换成 5 音级进/三度混合的「乐句动机」，节奏型用显式 cell（4~6 音，成组内不留缝），
   一句就是 4~6 个**相连**的音，句尾才呼吸。平均句长从 ~2.5 提到 ~5。

2. **轮廓弧线（治「规则化」）**
   每个乐句套 arch / asc / desc / wave 四种包络，让音高沿弧线走，而不是原地打转。

3. **更宽音域 + 更丰富音程**
   动机含二度/三度/四度/五度与「跳进后级进回收」，段落音区重心轮换，音域跨度拉开。

4. **节奏型库 + 去微时序**
   去掉随机 micro（那才是「散点」感来源），起音落在网格；jp 用十六分切分，
   us 用三连音摇摆（2/3 落点）。时值分布以 0.25/0.5/0.75 为主。

5. **落音咬和弦**
   句尾强落点吸附当前小节和弦的 3/7/9/13 音，强拍保持和弦契合度。

两条旧护栏条线保留并复用：软边界八度折叠、大跳后反向级进、反 A-B-A-B、音高丰富度。

v4.3（P4）**动机种子接入真实乐句检索**：
B 段的 ``theme_b`` 优先取 ``data/midi_library/bar_index.npz``（1454 小节 / 44 维）里
检索到的真实小节，用它的音程轮廓当动机；``theme_a``（用户动机 / 模板主题）一字不动。
三层降级（索引缺失 / 检索空 / 异常）都退回模板库，且与接入前**逐音一致**：
检索走独立派生 rng（``random.Random(f"bar_index|{seed}")``），不消耗主随机流；
只替换音程、不回填 rhythm，所以音符数与密度契约不变。
索引路径可用 ``JAZZAMB_BAR_INDEX`` 覆盖；``bar_index_cache_clear()`` 清进程内缓存。

契约函数签名保持 `generate_lead(params, bars, seed=None)` 兼容（spotlight_bias 仍为可选参数）。

v8.0（RAG_STYLE_PACK）新增 6 风格：STYLE_PROFILE / THEME_LIBRARY / 六套专属 cell，
`_bar_index_theme` 走 BAR_INDEX_STYLE_ALIAS 桶，strict_resolution 改按 params.swing 判定。

v9.0（去机械重复感）：① 短语计划 4 套周期轮换（不再固定 A/A'/B/A'' 每 4 单元死循环）；
② 主题按 cycle 做倒序 / 镜像 / 倒序镜像变奏；③ _polish_melody 尾部加块级重复断路器
（2 小节起音型去重 + 4 音 n-gram 去重 + 强拍和弦契合度兜底）。
全 airiness 范围启用（v9.0 起）；VARIETY_AIRINESS_MAX 留作调试阈值。
"""
from __future__ import annotations

import dataclasses
import math
import os
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from jazzamb.contracts import MusicalParams, NoteEvent
from jazzamb.engine.harmony import (
    Chord,
    chord_tone_pitches,
    progression_for,
    scale_pitches,
)

LEAD_UNIT = 8.0  # 2 小节一个呼吸单元（拍）

# ---- 规范 2.6：软边界 ----
LEAD_SOFT_LOW = 52       # E3
LEAD_SOFT_HIGH = 88      # E6
LEAD_SPOTLIGHT_HIGH = 91  # G6，仅高光窗口
LEAP_MIN = 5             # 五度及以上视为大跳（半音数）
ABAB_TRANSITIONS = 3     # 三次同两音交替（4 个音、3 次进行）即触发
MIN_DISTINCT_PITCHES = 4

# 段落级音区轮廓：每 2 小节换一个重心，跨度拉开，避免整首挤在 10 个半音里。
REGISTER_CONTOUR = (
    60, 67, 74, 62, 78, 65, 71, 59,
    76, 64, 72, 60, 79, 66, 70, 62,
)

# ---- v9.0 去机械重复：短语计划多循环 ----
# 旧版固定 ("A","A'","B","A''") 每 4 个单元（8 小节）原地循环 → 32 小节就是同一个
# 4 单元序列原样 4 遍。下面 4 个 cycle 都是同一套 A/A'/B/A'' 语义的排列（每种
# phrase 的生成分支不变），只是次序不同 → 相邻 cycle 的 A/B 次序都不一样；
# 16 小节 = 前 2 个 cycle 就已经能听出变化，32 小节 4 个 cycle 全不重样。
LEAD_PLAN_CYCLES = (
    ("A", "A'", "B", "A''"),     # cycle 0：原顺序（主题呈示）
    ("A", "B", "A''", "A'"),     # cycle 1：B 提前，A' 后置
    ("A'", "A", "B", "A''"),     # cycle 2：变奏先行
    ("A''", "A", "B", "A'"),     # cycle 3：尾句式开头，B 居中
)


def _plan_name(unit_idx: int) -> str:
    """按 cycle 取 phrase 名：4 套不同次序的 4 单元循环（周期 16 单元）。"""
    cycle = LEAD_PLAN_CYCLES[(unit_idx // 4) % len(LEAD_PLAN_CYCLES)]
    return cycle[unit_idx % 4]


# v9.0 去机械重复只在「中低留白」的密集乐句段启用：airiness > 0.45 时句间留白大、
# 句子少，重复不构成听感问题，且保持原来的句子布局更稳（旧行为兼容）。
VARIETY_AIRINESS_MAX = 1.0


def _variety_on(params: MusicalParams) -> bool:
    return _clamp(params.airiness) <= VARIETY_AIRINESS_MAX + 1e-9


def _flip_contour(contour: str) -> str:
    """倒序 / 镜像后的轮廓包络方向对调（arch / wave 对称，保持原样）。"""
    if contour == "asc":
        return "desc"
    if contour == "desc":
        return "asc"
    return contour


def _cycle_theme(theme: MotifTheme, cycle_idx: int) -> MotifTheme:
    """主题的循环变奏：cycle0 原形 → 倒序 → 音程镜像 → 倒序镜像（周期 4）。

    只换 interval 次序/方向（以及对应的轮廓包络方向），不消耗随机数、
    不改 theme.rhythm → 音符数 / 密度契约不变。
    """
    phase = cycle_idx % 4
    if phase == 0:
        return theme
    iv = tuple(int(x) for x in theme.intervals)
    if phase == 1:
        return dataclasses.replace(theme, intervals=iv[::-1],
                                   name=f"{theme.name}·倒序",
                                   contour=_flip_contour(theme.contour))
    if phase == 2:
        return dataclasses.replace(theme, intervals=tuple(-x for x in iv),
                                   name=f"{theme.name}·镜像",
                                   contour=_flip_contour(theme.contour))
    return dataclasses.replace(theme, intervals=tuple(-x for x in reversed(iv)),
                               name=f"{theme.name}·倒序镜像",
                               contour=theme.contour)

# ---- 风格演奏档案（micro=0：去掉随机微时序，起音落在网格上）----
STYLE_PROFILE = {
    "jp_club_jazz": dict(vel=(54, 96), land_pref=(0, 3, 7, 10), micro=0.0, contour_amp=7.0),
    "us_swing": dict(vel=(60, 106), land_pref=(0, 3, 4, 7, 10, 11), micro=0.0, contour_amp=8.5),
    # v8.0 六新风格：vel 区间按「轻—响」分档（modal 最轻、latin 最亮），
    # land_pref 给该风格和弦的落点音级（3/7/9/13 的和弦内色彩）。
    "bossa_lounge": dict(vel=(52, 96), land_pref=(0, 4, 7, 11, 2), micro=0.0, contour_amp=6.0),
    "modal_nocturne": dict(vel=(42, 82), land_pref=(0, 3, 7, 10, 2, 5), micro=0.0, contour_amp=4.0),
    "blues_shuffle": dict(vel=(58, 104), land_pref=(0, 3, 4, 7, 10), micro=0.0, contour_amp=8.0),
    "lofi_chill": dict(vel=(46, 90), land_pref=(0, 3, 7, 10, 2, 4), micro=0.0, contour_amp=5.0),
    "latin_jazz": dict(vel=(60, 108), land_pref=(0, 4, 7, 10, 2), micro=0.0, contour_amp=8.5),
    "soul_jazz": dict(vel=(56, 104), land_pref=(0, 3, 4, 7, 10, 2), micro=0.0, contour_amp=7.0),
}


@dataclass(frozen=True)
class MotifTheme:
    """可记忆的音程轮廓 + 轮廓类型（拱形/上行/下行/波浪）。"""
    intervals: Tuple[int, ...]
    name: str = ""
    contour: str = "arch"       # arch | asc | desc | wave
    rhythm: Tuple[float, ...] = ()


# 主题库：每种风格 11 个「有记忆点、含三度/四度」的 5 音动机。
# 新增 3 条/风格依据 REPORT.md 的样本统计：
#   - jp 近邻样本平均 |音程| 5.56，三度占 33.8%，大跳占比 45.7%；
#   - us 样本平均 |音程| 5.60，三度占 21.1%，级进占 46.7%。
# ref: jp_modal_BlueInGreen.mid
# ref: bossa_GirlFromIpanema.mid
# ref: us_swing_AutumnLeaves.mid
# ref: us_charlie_drop2_C_iiV7I.mid
THEME_LIBRARY = {
    "jp_club_jazz": [
        MotifTheme((2, -1, 3, -2), "拱形色彩", "arch"),
        MotifTheme((3, -2, 2, 1), "推进回落", "asc"),
        MotifTheme((-2, 3, -1, 2), "低起高走", "arch"),
        MotifTheme((2, 2, -3, 2), "级进跳落", "wave"),
        MotifTheme((4, -2, -1, 2), "三度起句", "desc"),
        MotifTheme((-3, 4, -2, 1), "回转上行", "asc"),
        MotifTheme((2, 3, -2, -2), "上行收束", "wave"),
        MotifTheme((5, -2, -1, 2), "跳进回收", "arch"),
        # 样本里三度/四度摆动比纯级进更常见；这三条只改变轮廓，不改变音域。
        MotifTheme((3, -3, 2, -1), "三度回摆", "wave"),       # ref: jp_modal_SoWhat.mid
        MotifTheme((4, -1, -2, 3), "四度挂留", "arch"),       # ref: bossa_OneSummerNightInBrasil.mid
        MotifTheme((-2, 3, 2, -4), "低音区三度爬升", "asc"),  # ref: jp_modal_BlueInGreen.mid
    ],
    "us_swing": [
        MotifTheme((3, -2, 4, -3), "bebop 跳进", "arch"),
        MotifTheme((5, -3, -1, 2), "大跳下行", "desc"),
        MotifTheme((-4, 2, 1, -2), "反向轮廓", "wave"),
        MotifTheme((2, -1, 3, -2), "摇摆拱形", "arch"),
        MotifTheme((4, -3, 2, -2), "三度摇摆", "asc"),
        MotifTheme((-2, 4, -1, 3), "上行切分", "asc"),
        MotifTheme((2, 3, -5, 2), "跳进回转", "wave"),
        MotifTheme((7, -3, -2, 1), "五度起句", "arch"),
        # 样本的级进 46.7% + 三度 21.1%：补三条「先级进后三度」的
        # bebop 语汇，避免所有动机都以大跳起句。
        MotifTheme((2, 3, -2, -1), "级进接三度", "asc"),      # ref: us_swing_Misty.mid
        MotifTheme((3, -1, 2, -3), "bebop 环绕", "wave"),     # ref: us_swing_SatinDoll.mid
        MotifTheme((1, 2, -3, 2), "窄幅推进", "arch"),        # ref: us_charlie_drop3_F_iiV7I.mid
    ],
    # ---- v8.0 六新风格：每风格 11 条 4 音程动机（音程都落 ±1..7）----
    "bossa_lounge": [
        MotifTheme((2, 2, -1, -3), "波萨级进拱", "arch"),
        MotifTheme((3, -1, 2, -2), "柔三度回摆", "wave"),
        MotifTheme((-2, 3, -1, 4), "上行小弧", "asc"),
        MotifTheme((4, -2, -1, 2), "四度起句", "desc"),
        MotifTheme((1, 3, -2, -1), "窄幅摇摆", "wave"),
        MotifTheme((2, -3, 4, -1), "波浪下行", "desc"),
        MotifTheme((-1, 2, 3, -4), "回转小调", "arch"),
        MotifTheme((5, -2, -1, -1), "五度跳进回收", "arch"),
        MotifTheme((3, 3, -2, -3), "双三度", "asc"),
        MotifTheme((-3, 2, 1, -2), "反向轮廓", "wave"),
        MotifTheme((4, -1, 2, -4), "下行琶音", "desc"),
    ],
    "modal_nocturne": [
        MotifTheme((2, 4, -3, -2), "多利亚级进", "arch"),
        MotifTheme((5, -2, -1, 1), "五度悬停", "desc"),
        MotifTheme((-4, 2, 4, -1), "低起跳进", "asc"),
        MotifTheme((3, 2, -4, 1), "缓升缓落", "wave"),
        MotifTheme((7, -3, -2, 1), "七度长跳", "arch"),
        MotifTheme((-2, 5, -1, -2), "空灵五度", "wave"),
        MotifTheme((2, -2, 4, -3), "呼吸弧", "arch"),
        MotifTheme((1, 4, -1, -3), "窄幅上行", "asc"),
        MotifTheme((-5, 2, 3, 1), "反向五度", "desc"),
        MotifTheme((3, -4, 2, 1), "下跳回收", "desc"),
        MotifTheme((-1, 3, 4, -5), "转调上摆", "wave"),
    ],
    "blues_shuffle": [
        MotifTheme((-3, 4, -2, 1), "蓝调小三大三度", "arch"),
        MotifTheme((3, -1, -2, 4), "蓝调回转", "wave"),
        MotifTheme((2, 1, -3, 2), "五声音阶推进", "asc"),
        MotifTheme((5, -3, -1, 2), "大跳蓝调", "desc"),
        MotifTheme((-2, 3, -1, -3), "下行蓝调", "desc"),
        MotifTheme((4, -2, 2, -3), "三度摇摆", "wave"),
        MotifTheme((-1, -2, 4, -1), "低音区爬升", "asc"),
        MotifTheme((2, 3, 2, -5), "上行收束", "arch"),
        MotifTheme((7, -4, -1, 2), "五度起句", "arch"),
        MotifTheme((-3, 2, 4, -2), "反向蓝调", "wave"),
        MotifTheme((1, -1, 3, -2), "窄幅蓝调", "arch"),
    ],
    "lofi_chill": [
        MotifTheme((2, -2, 1, 3), "慵懒小弧", "arch"),
        MotifTheme((3, 1, -2, -1), "软三度", "wave"),
        MotifTheme((-1, 2, 1, -3), "低回小摆", "wave"),
        MotifTheme((4, -1, -2, 1), "四度滑落", "desc"),
        MotifTheme((1, 2, 3, -2), "爬升短句", "asc"),
        MotifTheme((-2, 1, 4, -1), "慢起回转", "arch"),
        MotifTheme((2, -1, -1, 2), "呼吸重复", "wave"),
        MotifTheme((3, -3, 1, 2), "三度回摆", "arch"),
        MotifTheme((5, -2, 1, -2), "轻跳回收", "desc"),
        MotifTheme((-3, 2, -1, 1), "低音游走", "asc"),
        MotifTheme((2, 2, -3, 1), "级进收束", "asc"),
    ],
    "latin_jazz": [
        MotifTheme((1, 4, -2, -1), "拉丁级进", "asc"),
        MotifTheme((4, -2, 2, -3), "小琶音", "arch"),
        MotifTheme((-2, 4, 1, -2), "反向四度", "wave"),
        MotifTheme((5, -1, -2, 3), "五度起句", "desc"),
        MotifTheme((2, -3, 4, 1), "切分弧", "wave"),
        MotifTheme((3, 2, -1, -4), "上冲回落", "arch"),
        MotifTheme((-4, 3, 2, 1), "低起三度", "asc"),
        MotifTheme((2, 4, -5, 2), "大跳回转", "wave"),
        MotifTheme((1, 3, 2, -3), "碎步上行", "asc"),
        MotifTheme((4, -3, 3, -2), "三度摆动", "arch"),
        MotifTheme((-1, 2, -2, 4), "拉丁回旋", "wave"),
    ],
    "soul_jazz": [
        MotifTheme((3, -1, 3, -2), "灵魂三度", "arch"),
        MotifTheme((-2, 3, 2, -1), "呼应低起", "asc"),
        MotifTheme((4, -2, 1, -1), "四度滑入", "wave"),
        MotifTheme((2, 3, -1, -3), "短句上扬", "asc"),
        MotifTheme((-3, 4, 1, -2), "灵魂跳进", "desc"),
        MotifTheme((1, 2, -1, 3), "窄幅呼应", "wave"),
        MotifTheme((5, -1, -2, 1), "五度宣告", "arch"),
        MotifTheme((3, -2, 2, 1), "回音上行", "asc"),
        MotifTheme((-1, -3, 4, 2), "低音回转", "wave"),
        MotifTheme((2, -1, 4, -3), "呼喊应答", "arch"),
        MotifTheme((4, 1, -3, -1), "上扬收束", "desc"),
    ],
}

# 节奏型库：显式起音偏移（拍，相对乐句起点）。成组内连贯（不留缝），句尾才呼吸。
# jp 新增 cell 依据 bossa 样本 86.6% 落在 16 分网格、半拍反拍 16.4%；
# us 新增 cell 依据 2/3 反拍 21.3%、三连音网格拟合 59.7%。
JP_CELLS = (
    (0.0, 0.5, 1.0, 1.75, 2.5),
    (0.0, 0.75, 1.5, 2.0, 2.75),
    (0.0, 0.25, 0.75, 1.5, 2.5),
    (0.0, 0.5, 1.0, 1.5, 2.0, 3.0),
    (0.0, 0.5, 1.5, 2.0),
    (0.0, 1.0, 1.5, 2.0, 2.75),
    # ref: bossa_GirlFromIpanema.mid（16 分切分 + 1.5 拍提前音）
    (0.0, 0.25, 0.75, 1.5, 2.0, 2.75),
    # ref: bossa_OneSummerNightInBrasil.mid（连续 16 分推动后留出 0.75 拍尾音）
    (0.0, 0.5, 1.0, 1.25, 2.0, 3.0),
    # ref: jp_modal_SoWhat.mid（稀疏长句，落点 1.75/2.5）
    (0.0, 0.25, 1.0, 1.75, 2.5),
)
US_CELLS = (
    (0.0, 2.0 / 3.0, 1.0, 1.0 + 2.0 / 3.0, 2.5),
    (0.0, 2.0 / 3.0, 1.5, 2.0 + 2.0 / 3.0, 3.0),
    (0.0, 1.0, 1.0 + 2.0 / 3.0, 2.0, 2.0 + 2.0 / 3.0, 3.5),
    (0.0, 2.0 / 3.0, 1.0, 2.0),
    (0.0, 0.5, 1.0 + 2.0 / 3.0, 2.5, 3.0),
    (0.0, 2.0 / 3.0, 1.0 + 2.0 / 3.0, 2.0, 2.0 + 2.0 / 3.0, 3.0),
    # ref: us_swing_AutumnLeaves.mid（弱起三连音 + 2.5 拍长音）
    (0.0, 2.0 / 3.0, 1.0, 1.0 + 2.0 / 3.0, 2.5, 3.0 + 2.0 / 3.0),
    # ref: us_swing_Misty.mid（1.0+2/3 处的切分，句尾落在 3.0）
    (0.0, 2.0 / 3.0, 1.0, 1.5, 2.0 + 2.0 / 3.0, 3.0),
    # ref: us_charlie_drop2_G_iiV7I.mid（两拍一组、留出换和弦呼吸）
    (0.0, 2.0 / 3.0, 1.0, 2.0, 2.0 + 2.0 / 3.0),
)

# ---- v8.0 六新风格专属节奏 cell（每条 4~6 个起音，拍偏移从 0.0 起）----
# bossa_lounge：16 分切分（0.25 / 0.75 / 1.5）——波萨吉他右手的切分网格
BOSSA_CELLS = (
    (0.0, 0.25, 0.75, 1.5, 2.0, 3.0),
    (0.0, 0.5, 0.75, 1.5, 2.25, 3.0),
    (0.0, 0.25, 1.0, 1.5, 2.5),
    (0.0, 0.75, 1.5, 2.0, 2.75),
    (0.0, 0.5, 1.5, 1.75, 2.75),
    (0.0, 0.25, 0.75, 1.5, 2.0, 2.75),
    (0.0, 0.25, 0.5, 1.5, 2.0, 3.0),
    (0.0, 0.75, 1.25, 1.5, 2.5),
    (0.0, 0.25, 0.75, 1.0, 1.5, 2.0),
)
# modal_nocturne：稀疏长句——间隔大（1.25~2.0 拍一音），留白多
MODAL_CELLS = (
    (0.0, 1.5, 3.0, 4.5),
    (0.0, 2.0, 4.0, 6.0),
    (0.0, 1.0, 2.5, 4.0, 5.5),
    (0.0, 1.5, 2.5, 4.0),
    (0.0, 2.0, 3.0, 5.0, 6.5),
    (0.0, 1.0, 3.0, 4.5, 6.0),
    (0.0, 1.25, 2.5, 4.0, 5.0),
    (0.0, 2.5, 4.0, 5.5),
    (0.0, 1.0, 2.0, 4.0, 5.0, 6.0),
)
# blues_shuffle：2/3 拍三连音摇摆网格（沿用 US_CELLS 的 2.0 / 3.0 写法）
BLUES_CELLS = (
    (0.0, 2.0 / 3.0, 4.0 / 3.0, 2.0, 8.0 / 3.0),
    (0.0, 1.0, 4.0 / 3.0, 5.0 / 3.0, 8.0 / 3.0),
    (0.0, 2.0 / 3.0, 1.0, 5.0 / 3.0, 2.0, 8.0 / 3.0),
    (0.0, 4.0 / 3.0, 5.0 / 3.0, 2.0, 8.0 / 3.0, 3.0),
    (0.0, 2.0 / 3.0, 4.0 / 3.0, 2.0, 2.0 + 2.0 / 3.0, 3.0),
    (0.0, 1.0, 1.0 + 2.0 / 3.0, 2.0, 2.0 + 2.0 / 3.0),
    (0.0, 2.0 / 3.0, 1.0, 1.0 + 2.0 / 3.0, 2.0),
    (0.0, 2.0 / 3.0, 5.0 / 3.0, 2.0, 8.0 / 3.0, 3.0),
    (0.0, 1.0, 4.0 / 3.0, 2.0, 2.0 + 2.0 / 3.0, 3.0),
)
# lofi_chill：慵懒但不散的 16 分（0、0.75、1.5 起）
LOFI_CELLS = (
    (0.0, 0.75, 1.5, 2.25, 3.0),
    (0.0, 0.5, 0.75, 1.5, 2.0, 2.75),
    (0.0, 0.75, 1.5, 2.0, 2.75, 3.5),
    (0.0, 0.25, 0.75, 1.5, 2.0, 2.75),
    (0.0, 0.5, 1.25, 1.5, 2.5),
    (0.0, 0.75, 1.0, 1.5, 2.25),
    (0.0, 0.25, 1.0, 1.5, 2.0, 3.0),
    (0.0, 0.5, 0.75, 1.5, 2.5, 3.0),
    (0.0, 0.75, 1.25, 2.0, 2.75),
)
# latin_jazz：16 分切分（0.25 / 0.75 / 1.5）——clave 的切分感
LATIN_CELLS = (
    (0.0, 0.25, 0.75, 1.5, 1.75, 2.5),
    (0.0, 0.5, 0.75, 1.5, 2.0, 2.75),
    (0.0, 0.25, 0.5, 1.0, 1.5, 2.0),
    (0.0, 0.75, 1.5, 2.0, 2.5),
    (0.0, 0.25, 0.75, 1.0, 1.5, 2.5),
    (0.0, 0.5, 1.0, 1.5, 1.75, 2.5),
    (0.0, 0.25, 0.75, 1.5, 2.0, 3.0),
    (0.0, 0.25, 0.5, 0.75, 1.5, 2.0),
    (0.0, 0.75, 1.25, 1.5, 2.0, 2.75),
)
# soul_jazz：8 分切分为主（0.5 / 1.5），夹一点 16 分
SOUL_CELLS = (
    (0.0, 0.5, 1.0, 1.5, 2.0, 2.5),
    (0.0, 0.5, 1.5, 2.0, 2.5, 3.0),
    (0.0, 1.0, 1.5, 2.5, 3.0),
    (0.0, 0.75, 1.5, 2.0, 2.5),
    (0.0, 0.5, 1.0, 2.0, 2.5),
    (0.0, 0.25, 0.75, 1.5, 2.0),
    (0.0, 0.5, 1.5, 1.75, 2.5, 3.0),
    (0.0, 0.5, 1.0, 1.5, 2.25, 3.0),
    (0.0, 1.0, 1.5, 2.0, 2.5),
)

_STYLE_CELLS = {
    "jp_club_jazz": JP_CELLS,
    "us_swing": US_CELLS,
    "bossa_lounge": BOSSA_CELLS,
    "modal_nocturne": MODAL_CELLS,
    "blues_shuffle": BLUES_CELLS,
    "lofi_chill": LOFI_CELLS,
    "latin_jazz": LATIN_CELLS,
    "soul_jazz": SOUL_CELLS,
}


def _cells_for(style: str):
    return _STYLE_CELLS.get(style, JP_CELLS)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _nearest_pitch(values: Sequence[int], target: int) -> int:
    return min(values, key=lambda p: (abs(p - target), p))


# --------------------------------------------------------------------------- #
# 真实乐句检索种子（P4 bar_index 接入）
#
# 动机种子优先来自 data/midi_library/bar_index.npz 里的 1454 个真实小节：
# 用「密度 + 音区」做余弦检索、再用「风格 + 当前和弦 pitch class + 可唱性（音程 ≤ 七度）」
# 硬过滤，取一小节的音程轮廓（移调到当前和弦根音）当 MotifTheme.intervals。
#
# 三层降级都必须退回 v4.2 模板库的**逐音一致**行为，靠两条保证：
#   a) 检索全程包在 try 里，且返回 None 的分支之前**不碰 rng**（不改随机流）；
#   b) 只替换 theme_b 的**音程**，不回填 rhythm —— 节奏 cell 仍由风格库给，
#      所以音符数 / 密度契约（Gate2 的 lead 密度与 airiness 响应）完全不变。
# --------------------------------------------------------------------------- #
BAR_INDEX_ENV = "JAZZAMB_BAR_INDEX"
BAR_INDEX_DEFAULT_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "midi_library" / "bar_index.npz"
)
BAR_SEED_K = 8                    # 检索返回的候选数（再随机取一条，保证同 seed 可复现）
BAR_SEED_MIN_PC_OVERLAP = 0.34   # 与和弦的 pitch class 重叠下限（与 bar_index 默认一致）
BAR_SEED_MAX_LEAP = 7            # 只取「小节内最大音程 ≤ 纯五度」的可唱乐句
BAR_SEED_NOTES = 5               # 5 音动机 = 4 个音程，与 THEME_LIBRARY 同构
BAR_SEED_DENSITY_LO = 0.75       # 索引密度分位：p10 = 0.75
BAR_SEED_DENSITY_SPAN = 2.25     # → 密度 0.15..0.90 映射到 1.09..2.78（p25..p75）
BAR_SEED_REGISTER_LO = 55.0      # 索引音区分位：p10 = 55
BAR_SEED_REGISTER_SPAN = 14.0    # → 留白 0..1 映射到音区 55..69（p10..p75）

# v8.0：bar_index 只有 jp_club_jazz / us_swing / bossa / blues 四个桶。
# 新风格走最近的桶（只换 nearest 的 style 参数，其余检索参数不变）。
BAR_INDEX_STYLE_ALIAS = {
    "bossa_lounge": "bossa",
    "blues_shuffle": "blues",
    "latin_jazz": "bossa",
    "modal_nocturne": "jp_club_jazz",
    "lofi_chill": "jp_club_jazz",
    "soul_jazz": "us_swing",
}

# 进程内缓存：path 变化（或验收脚本清空）时重新加载。index=None 表示该路径无可用索引。
_BAR_INDEX_CACHE: Dict[str, Any] = {"path": None, "index": None}


def bar_index_cache_clear() -> None:
    """清空索引缓存（切换 ``JAZZAMB_BAR_INDEX`` 或做降级验收时用）。"""
    _BAR_INDEX_CACHE["path"] = None
    _BAR_INDEX_CACHE["index"] = None


def _bar_index_path() -> str:
    """索引路径：``JAZZAMB_BAR_INDEX`` 环境变量优先，否则用项目默认路径。"""
    override = os.environ.get(BAR_INDEX_ENV)
    return str(override) if override else str(BAR_INDEX_DEFAULT_PATH)


def _bar_index() -> Any:
    """懒加载 ``BarIndex``（进程内缓存）。索引缺失 / 加载失败 / 依赖异常 → None。

    只加载 ``.npz``（numpy），不碰 Transformer；``bar_index.load`` 本身缺文件不抛，
    这里再兜一层 try，保证任何环境问题都只是「没有检索种子」。
    """
    path = _bar_index_path()
    if _BAR_INDEX_CACHE.get("path") == path:
        return _BAR_INDEX_CACHE.get("index")
    index: Any = None
    try:
        from jazzamb.engine.bar_index import BarIndex
        candidate = BarIndex()
        candidate.load(path)
        index = candidate if len(candidate) > 0 else None
    except Exception:
        index = None
    _BAR_INDEX_CACHE["path"] = path
    _BAR_INDEX_CACHE["index"] = index
    return index


def _sample_cell(sample: Any) -> Tuple[float, ...]:
    """样本自带的起音 cell（拍位置，归一到从 0 起）；没有 rhythm 时返回 ()。"""
    rhythm = tuple(float(x) for x in (getattr(sample, "rhythm", ()) or ()))
    if not rhythm:
        return ()
    base = min(rhythm)
    return tuple(round(x - base, 4) for x in rhythm)


def _contour_from_intervals(intervals: Sequence[int]) -> str:
    """按音程净走向给检索种子选轮廓包络（真实乐句的整体方向）。"""
    net = sum(int(i) for i in intervals)
    if net >= 4:
        return "asc"
    if net <= -4:
        return "desc"
    return "arch"


def _bar_index_theme(params: MusicalParams, chord: Optional[Chord],
                     rng: random.Random) -> Optional[MotifTheme]:
    """用 ``bar_index`` 检索出的真实小节造动机种子；任何一步失败都返回 None。

    降级顺序（全部回到 ``_pick_theme`` 的模板库行为）：
      索引缺失 → 直接 None（不消耗随机数）
      检索为空（风格未知 / 和弦重叠不足 / 没有可唱乐句）→ None（不消耗随机数）
      移调或构造成立后音程为空 → None
    """
    index = _bar_index()
    if index is None:
        return None
    try:
        key_pcs = tuple(int(pc) for pc in chord.pitch_classes()) if chord is not None else ()
        query = {
            "density": round(BAR_SEED_DENSITY_LO + BAR_SEED_DENSITY_SPAN * _clamp(params.density), 4),
            "register_center": round(
                BAR_SEED_REGISTER_LO + BAR_SEED_REGISTER_SPAN * _clamp(params.airiness), 3
            ),
            "voices": 1,
        }
        hits = index.nearest(
            query,
            k=BAR_SEED_K,
            style=BAR_INDEX_STYLE_ALIAS.get(params.style, params.style),
            key_pcs=key_pcs,
            min_pc_overlap=BAR_SEED_MIN_PC_OVERLAP,
            max_leap=BAR_SEED_MAX_LEAP,
        )
        if not hits:
            return None
        # 候选里随机取一条：同一个 seed → 同一条真实乐句（可复现）
        sample = rng.choice(hits)
        cell = _sample_cell(sample)
        # 真实乐句越密，当动机的音越多：cell 短（3 音）取 4 音，正常取 5 音
        want = max(4, min(BAR_SEED_NOTES, len(cell) + 1)) if cell else BAR_SEED_NOTES
        target_root = int(getattr(chord, "root", 0) or 0)
        intervals = tuple(int(iv) for iv in index.seed_intervals(
            sample, target_root_pc=target_root, max_notes=want
        ))
        if not intervals:
            return None
        return MotifTheme(
            intervals=intervals,
            name=f"检索·{sample.source}#{sample.bar_index}",
            contour=_contour_from_intervals(intervals),
        )
    except Exception:
        return None


def _pick_theme(style: str, rng: random.Random) -> MotifTheme:
    lib = THEME_LIBRARY.get(style, THEME_LIBRARY["jp_club_jazz"])
    return rng.choice(lib)


def _pick_cell(style: str, rng: random.Random, n_max: int = 6) -> Tuple[float, ...]:
    cells = [c for c in _cells_for(style) if len(c) <= n_max] or list(_cells_for(style))
    return rng.choice(cells)


def _theme_cell(theme: MotifTheme, n_max: int) -> Optional[Tuple[float, ...]]:
    """用户动机自带的节奏 cell（来自 motif_bank）；没有则返回 None。"""
    rhythm = getattr(theme, "rhythm", ()) or ()
    if len(rhythm) >= 3:
        return tuple(float(x) for x in rhythm[:max(3, int(n_max))])
    return None


def _with_pitch(note: NoteEvent, pitch: int) -> NoteEvent:
    return NoteEvent(
        beat=note.beat,
        pitch=int(pitch),
        duration=note.duration,
        velocity=note.velocity,
        bus=note.bus,
        voice=note.voice,
    )


def _contour_shape(kind: str, x: float) -> float:
    """返回 0..1 的轮廓包络（x 为 0..1 句内进度）。"""
    x = max(0.0, min(1.0, x))
    if kind == "asc":
        return x
    if kind == "desc":
        return 1.0 - x
    if kind == "wave":
        return 0.5 + 0.5 * math.sin(2.0 * math.pi * x - math.pi / 2.0)
    # arch：0→1→0
    return 1.0 - abs(2.0 * x - 1.0)


# --------------------------------------------------------------------------- #
# 软边界：完整八度折叠（绝不硬钳位到边界）
# --------------------------------------------------------------------------- #
def fold_pitch_to_range(pitch: int, high: int = LEAD_SOFT_HIGH) -> int:
    """把越界音按 ±12 完整八度折叠回 [LEAD_SOFT_LOW, high]。"""
    p = int(pitch)
    guard = 0
    while p < LEAD_SOFT_LOW and guard < 16:
        p += 12
        guard += 1
    while p > high and guard < 32:
        p -= 12
        guard += 1
    if p < LEAD_SOFT_LOW:
        p += 12
    if p > high:
        p -= 12
    return int(p)


def _bar_high(bar: int, windows: Sequence[Tuple[int, int]]) -> int:
    return LEAD_SPOTLIGHT_HIGH if _in_spotlight(bar, windows) else LEAD_SOFT_HIGH


def _fold_notes(notes: Sequence[NoteEvent],
                windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    out: List[NoteEvent] = []
    for note in notes:
        high = _bar_high(int(note.beat // 4), windows)
        out.append(_with_pitch(note, fold_pitch_to_range(note.pitch, high)))
    return out


# --------------------------------------------------------------------------- #
# 动机渲染：显式节奏 cell + 轮廓弧线 + 音程驱动（核心）
# --------------------------------------------------------------------------- #
def _render_cell(
    theme: MotifTheme,
    style: str,
    scale: Sequence[int],
    chord: Chord,
    start_beat: float,
    cell: Sequence[float],
    n_notes: int,
    rng: random.Random,
    prev_pitch: Optional[int],
    mode: str = "theme",     # theme | transpose | invert | rhythmic
    high: int = LEAD_SOFT_HIGH,
    register_hint: Optional[int] = None,
) -> List[NoteEvent]:
    """把一个节奏 cell 渲染成一句连贯旋律（n_notes 个音，落在 cell 的前 n_notes 个起音上）。"""
    prof = STYLE_PROFILE.get(style, STYLE_PROFILE["jp_club_jazz"])
    scale = [p for p in scale if LEAD_SOFT_LOW <= p <= high]
    if not scale:
        scale = scale_pitches(style, LEAD_SOFT_LOW, high)
    chord_tones = chord_tone_pitches(chord, LEAD_SOFT_LOW, high) or list(scale)
    pool = sorted(set(scale) | set(chord_tones))

    onsets = list(cell[:max(1, n_notes)])
    n = len(onsets)

    # ---- 定句首锚点：向段落重心靠，但每句最多移动 7 个半音，保证可唱 ----
    if register_hint is not None:
        target = int(register_hint)
        if prev_pitch is not None:
            target = prev_pitch + max(-7, min(7, target - prev_pitch))
        anchor = _nearest_pitch(chord_tones, target)
    elif prev_pitch is not None:
        anchor = _nearest_pitch(chord_tones, prev_pitch)
    else:
        mid = [p for p in chord_tones if 58 <= p <= 78] or chord_tones
        anchor = rng.choice(mid)
    anchor = fold_pitch_to_range(anchor, high)

    intervals = list(theme.intervals) or [2]
    if mode == "invert":
        intervals = [-i for i in intervals]
    if mode in ("transpose", "rhythmic"):
        anchor = fold_pitch_to_range(anchor + rng.choice([-2, 2, 3, 5]), high)

    # ---- 用音程累积出原始线条，再叠加轮廓包络 ----
    amp = float(prof["contour_amp"])
    raw = [anchor]
    for i in range(1, n):
        iv = intervals[(i - 1) % len(intervals)]
        if mode == "rhythmic" and rng.random() < 0.2:
            iv = int(round(iv * 0.5)) or (1 if iv > 0 else -1)
        raw.append(raw[-1] + iv)

    base_shape = _contour_shape(theme.contour, 0.0)
    pitches: List[int] = []
    for k in range(n):
        x = k / max(1, n - 1)
        bias = round(amp * (_contour_shape(theme.contour, x) - base_shape))
        target = fold_pitch_to_range(raw[k] + bias, high)
        cur = _nearest_pitch(pool, target)
        # 句首吸附和弦音；句尾（最后一个）吸附和弦音做落点
        if k == 0 or k == n - 1:
            cur = _nearest_pitch(chord_tones, cur)
        cur = fold_pitch_to_range(cur, high)
        # 避免与上一音同音堆叠（除刻意重复）：就近微调一个音阶音
        if pitches and cur == pitches[-1] and len(pool) > 2:
            alt = [p for p in pool if p != cur]
            if alt:
                cur = _nearest_pitch(alt, cur + (2 if x < 0.5 else -2))
                cur = fold_pitch_to_range(cur, high)
        pitches.append(cur)

    # ---- 时值：cell 相邻起音差，最后一音给句尾尾音 ----
    tail = rng.choice((0.5, 0.5, 0.75))
    notes: List[NoteEvent] = []
    for k in range(n):
        if k < n - 1:
            dur = max(0.25, round(onsets[k + 1] - onsets[k], 4))
        else:
            dur = tail
        phase = onsets[k] % 4.0
        accent = 8 if abs(phase) < 0.06 or abs(phase - 2.0) < 0.06 else 0
        peak = 5 if pitches[k] == max(pitches) else 0
        vel = int(_clamp(rng.randint(*prof["vel"]) + accent + peak, 40, 120))
        notes.append(NoteEvent(beat=round(start_beat + onsets[k], 4),
                               pitch=int(pitches[k]), duration=round(dur, 4),
                               velocity=vel, bus="lead", voice="lead"))
    return notes


def _make_landing_at(rng: random.Random, style: str, chord: Chord,
                     scale: Sequence[int], prev_pitch: int,
                     beat: float, max_dur: float,
                     high: int = LEAD_SOFT_HIGH) -> NoteEvent:
    prof = STYLE_PROFILE.get(style, STYLE_PROFILE["jp_club_jazz"])
    chord_tones = chord_tone_pitches(chord, LEAD_SOFT_LOW, high) or list(scale)
    prefs = [p for p in chord_tones if (p - chord.root) % 12 in prof["land_pref"]]
    pool = [p for p in (prefs or chord_tones) if LEAD_SOFT_LOW <= p <= 84] or (prefs or chord_tones)
    target = _nearest_pitch(pool, prev_pitch)
    target = fold_pitch_to_range(target, high)
    dur = max(0.5, min(max_dur, rng.uniform(0.5, 0.9)))
    return NoteEvent(beat=round(beat, 4), pitch=int(target), duration=round(dur, 4),
                     velocity=int(rng.randint(76, 100)), bus="lead", voice="lead")


# --------------------------------------------------------------------------- #
# 乐句
# --------------------------------------------------------------------------- #
def _make_breath_phrase(theme: MotifTheme, params: MusicalParams, chords: Sequence[Chord],
                        start_beat: float, unit_beats: float,
                        rng: random.Random, prev_pitch: Optional[int],
                        mode: str = "theme", drama: bool = False,
                        high: int = LEAD_SOFT_HIGH,
                        register_hint: Optional[int] = None) -> List[NoteEvent]:
    style = params.style
    airiness = _clamp(params.airiness)
    scale = scale_pitches(style, LEAD_SOFT_LOW, high)
    chord = chords[min(len(chords) - 1, int(start_beat // 4))]
    chord_next = chords[min(len(chords) - 1, int((start_beat + unit_beats * 0.5) // 4))]

    # 留白越高，句子越短（但仍是连贯的 4 音成组）
    if airiness >= 0.60:
        n_notes = 4
    elif airiness >= 0.45:
        n_notes = 5
    else:
        n_notes = 6
    cell = _theme_cell(theme, n_notes) or _pick_cell(style, rng, n_max=max(n_notes, 5))

    line = _render_cell(theme, style, scale, chord, start_beat, cell, n_notes,
                        rng, prev_pitch, mode=mode, high=high, register_hint=register_hint)
    notes = list(line)

    # 中低留白：紧接一个连续回应句，把乐句拉长、加密、缩小句内空隙
    # （高留白 air>=0.60 保持单句，守住 Gate2 密度上限）
    if airiness < 0.60 and line:
        resp_start = notes[-1].beat + notes[-1].duration
        resp = _render_cell(theme, style, scale, chord_next, resp_start,
                            _pick_cell(style, rng, n_max=4), 4, rng, notes[-1].pitch,
                            mode="transpose" if mode == "theme" else mode, high=high,
                            register_hint=(register_hint + 2) if register_hint is not None else None)
        if resp and resp[-1].beat + resp[-1].duration <= start_beat + unit_beats - 0.25:
            notes.extend(resp)

    # 句尾落点：高留白时把最后一音改写成强落点和弦音（不新增音符，控制密度）；
    # 低留白且成组音数 < 6 时，可追加一个独立落点音。
    if notes:
        if len(notes) <= 5 and airiness < 0.60:
            end_beat = notes[-1].beat + notes[-1].duration
            notes.append(_make_landing_at(rng, style, chord, scale, notes[-1].pitch,
                                          min(end_beat, start_beat + unit_beats - 0.25), 1.0, high=high))
        else:
            last = notes[-1]
            landing = _make_landing_at(rng, style, chord, scale, last.pitch,
                                       last.beat, last.duration, high=high)
            notes[-1] = NoteEvent(last.beat, landing.pitch, last.duration,
                                  max(last.velocity, landing.velocity), last.bus, last.voice)
    return notes


def _make_spotlight_phrase(theme: MotifTheme, params: MusicalParams, chords: Sequence[Chord],
                           start_beat: float, unit_beats: float,
                           rng: random.Random, prev_pitch: Optional[int],
                           register_hint: Optional[int] = None) -> List[NoteEvent]:
    """高光：一个长连贯乐句 + 变奏呼应 + 强落点；音域上限 91。"""
    style = params.style
    high = LEAD_SPOTLIGHT_HIGH
    scale = scale_pitches(style, LEAD_SOFT_LOW, high)
    chord = chords[min(len(chords) - 1, int(start_beat // 4))]

    cell = _theme_cell(theme, 5) or _pick_cell(style, rng, n_max=5)
    line = _render_cell(theme, style, scale, chord, start_beat, cell, 5,
                        rng, prev_pitch, mode="theme", high=high, register_hint=register_hint)
    notes = list(line)
    # 呼应变奏：紧接一个短句（音数控制，保持整体密度不过高）
    if line and params.airiness < 0.55:
        resp_start = notes[-1].beat + notes[-1].duration
        resp = _render_cell(theme, style, scale, chord, resp_start, _pick_cell(style, rng, 4), 4,
                            rng, notes[-1].pitch, mode="transpose", high=high,
                            register_hint=(register_hint + 3) if register_hint is not None else None)
        notes.extend(resp)
    if notes:
        notes.append(_make_landing_at(rng, style, chord, scale, notes[-1].pitch,
                                      notes[-1].beat + 0.5, unit_beats * 0.16, high=high))
    return notes


# --------------------------------------------------------------------------- #
# 高光窗口
# --------------------------------------------------------------------------- #
def plan_spotlights(bars: int, energy: float, tension: float,
                    rng: random.Random, forced: bool = False,
                    bias: float = 0.0) -> List[Tuple[int, int]]:
    prob = min(0.95, 0.30 + 0.50 * _clamp(energy) + 0.35 * _clamp(tension) + float(bias))
    windows: List[Tuple[int, int]] = []
    bar = rng.randint(0, 3)
    while bar < bars:
        gap = rng.randint(8, 16)
        if (forced or rng.random() < prob) and bar + 2 <= bars:
            dur = rng.randint(2, 4)
            windows.append((bar, min(bars, bar + dur)))
            bar += dur + gap
        else:
            bar += gap
    return windows


def _in_spotlight(bar: int, windows: Sequence[Tuple[int, int]]) -> bool:
    return any(s <= bar < e for s, e in windows)


def spotlight_windows(bars: int, params: MusicalParams, seed: Optional[int] = None,
                      bias: float = 0.0) -> List[Tuple[int, int]]:
    rng = random.Random(seed) if seed is not None else random.Random()
    energy = _clamp((float(params.density) - 0.20) / 0.60)
    return plan_spotlights(bars, energy, params.tension, rng, bias=bias)


# --------------------------------------------------------------------------- #
# 旋律艺术化护栏（规范 2.6）
# --------------------------------------------------------------------------- #
def _pool_for_bar(style: str, chord: Chord, high: int) -> List[int]:
    return sorted(set(scale_pitches(style, LEAD_SOFT_LOW, high))
                  | set(chord_tone_pitches(chord, LEAD_SOFT_LOW, high)))


def _snap_to_pool(target: int, pool: Sequence[int], high: int,
                  avoid: Optional[Sequence[int]] = None) -> int:
    avoid_set = set(int(x) for x in (avoid or ()))
    target = fold_pitch_to_range(target, high)
    for p in sorted(pool, key=lambda x: (abs(x - target), x)):
        if p not in avoid_set:
            return int(p)
    return int(target)


def _shape_leaps(notes: Sequence[NoteEvent], params: MusicalParams,
                 chords: Sequence[Chord],
                 windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """大跳后反向级进解决；仅抑制连续两次同向极端大跳。"""
    if len(notes) < 2:
        return list(notes)
    out = list(notes)
    # v8.0: 摆动看 params.swing 本身（<0.5 视为直，沿用旧 jp 的严格解决；
    # us_swing 的 0.66 仍是非 strict —— 与原 style != "us_swing" 等价）。
    strict_resolution = float(params.swing) < 0.5
    prev = out[0].pitch
    prev_leap = 0
    for i in range(1, len(out)):
        note = out[i]
        cur = note.pitch
        leap = cur - prev
        high = _bar_high(int(note.beat // 4), windows)
        chord = chords[min(len(chords) - 1, int(note.beat // 4))]
        pool = _pool_for_bar(params.style, chord, high)
        target = cur

        if abs(leap) > 12:
            target = prev + (12 if leap > 0 else -12)
        elif abs(prev_leap) >= LEAP_MIN:
            same_dir = (leap * prev_leap) > 0
            if same_dir and abs(leap) >= LEAP_MIN:
                target = prev - (2 if prev_leap > 0 else -2)
            elif strict_resolution and not (leap * prev_leap < 0 and 1 <= abs(leap) <= 2):
                target = prev - (2 if prev_leap > 0 else -2)

        if target != cur:
            cand = _snap_to_pool(target, pool, high, avoid=(prev,))
            # 硬约束：相邻音程绝不超过一个八度（±12），越界时在同 prev±12 的池音里就近选。
            if abs(cand - prev) > 12:
                within = [p for p in pool if p != prev and abs(p - prev) <= 12]
                fallback = prev + (12 if cand > prev else -12)
                cand = _nearest_pitch(within, target) if within else fold_pitch_to_range(fallback, high)
                cand = fold_pitch_to_range(cand, high)
            out[i] = _with_pitch(note, cand)
            cur = cand

        prev_leap = cur - prev
        prev = cur
    return out


def _break_pingpong(notes: Sequence[NoteEvent], params: MusicalParams,
                    chords: Sequence[Chord], windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """检测并打断 A-B-A-B 两音循环：级进延伸 / 三度跳进 / 短休止。"""
    out = list(notes)
    for _ in range(64):
        changed = False
        for i in range(3, len(out)):
            a, b, c, d = out[i - 3].pitch, out[i - 2].pitch, out[i - 1].pitch, out[i].pitch
            if not (d == b and c == a and d != c):
                continue
            note = out[i]
            high = _bar_high(int(note.beat // 4), windows)
            chord = chords[min(len(chords) - 1, int(note.beat // 4))]
            pool = _pool_for_bar(params.style, chord, high)
            replaced = False
            for offset in (2, -2, 3, -3, 4, -4, 1, -1, 5, -5):
                target = _snap_to_pool(c + offset, pool, high, avoid=(c, d))
                if target != c and target != d:
                    out[i] = _with_pitch(note, target)
                    replaced = True
                    break
            if not replaced:
                del out[i]
            changed = True
            break
        if not changed:
            break
    return out


def _diversity_target(block_notes: Sequence[NoteEvent], style: str,
                      chords: Sequence[Chord], start_bar: int, end_bar: int,
                      anchor: int, used: set) -> Optional[int]:
    high = LEAD_SPOTLIGHT_HIGH if any(n.pitch > LEAD_SOFT_HIGH for n in block_notes) else LEAD_SOFT_HIGH
    pool: set = set()
    for bar in range(start_bar, min(end_bar, len(chords))):
        pool |= set(chord_tone_pitches(chords[bar], LEAD_SOFT_LOW, high))
    pool |= set(scale_pitches(style, LEAD_SOFT_LOW, high))
    candidates = [p for p in pool if p not in used]
    if not candidates:
        return None
    return int(min(candidates, key=lambda p: (abs(p - anchor), p)))


def _is_free(beat: float, notes: Sequence[NoteEvent]) -> bool:
    for note in notes:
        if note.beat - 0.01 <= beat < note.beat + note.duration - 0.01:
            return False
        if abs(note.beat - beat) < 0.12:
            return False
    return True


def _find_free_slot(block_notes: Sequence[NoteEvent], start: float, end: float) -> Optional[float]:
    ordered = sorted(block_notes, key=lambda n: (n.beat, n.pitch))
    for note in ordered:
        candidate = note.beat + note.duration + 0.25
        if candidate + 0.12 <= end and _is_free(candidate, block_notes):
            return round(candidate, 4)
    step = 0.25
    pos = start + step
    while pos + 0.12 <= end:
        if _is_free(pos, block_notes):
            return round(pos, 4)
        pos += step
    return None


def _ensure_diversity(notes: Sequence[NoteEvent], bars: int, params: MusicalParams,
                      chords: Sequence[Chord],
                      windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """每 2 小节（滑动窗口，非纯留白段）至少 4 个不同音高。"""
    result = sorted(notes, key=lambda n: (n.beat, n.pitch))
    for _ in range(max(8, bars * 2)):
        changed = False
        for bar in range(max(0, bars - 1)):
            start = bar * 4.0
            end = min(bars * 4.0, start + 8.0)
            block_notes = [n for n in result if start <= n.beat < end]
            if not block_notes:
                continue
            used = {n.pitch for n in block_notes}
            if len(used) >= MIN_DISTINCT_PITCHES:
                continue

            freq = Counter(n.pitch for n in block_notes)
            duplicate_pitches = [p for p, c in freq.items() if c > 1]
            replaced = False
            if duplicate_pitches:
                duplicate_pitches.sort(key=lambda p: (-freq[p], p))
                for pitch in duplicate_pitches:
                    indexes = [i for i, n in enumerate(result)
                               if start <= n.beat < end and n.pitch == pitch]
                    for idx in reversed(indexes[1:]):
                        anchor = result[idx].pitch
                        target = _diversity_target(block_notes, params.style, chords,
                                                   int(start // 4), int(end // 4),
                                                   anchor, used)
                        if target is None:
                            continue
                        result[idx] = _with_pitch(result[idx], target)
                        replaced = True
                        changed = True
                        break
                    if replaced:
                        break
            if replaced:
                result.sort(key=lambda n: (n.beat, n.pitch))
                continue

            if len(block_notes) >= MIN_DISTINCT_PITCHES:
                continue
            anchor = int(sum(n.pitch for n in block_notes) / len(block_notes))
            target = _diversity_target(block_notes, params.style, chords,
                                       int(start // 4), int(end // 4), anchor, used)
            slot = _find_free_slot(block_notes, start, end)
            if target is None or slot is None:
                continue
            high = _bar_high(int(slot // 4), windows)
            result.append(NoteEvent(beat=slot, pitch=fold_pitch_to_range(target, high),
                                    duration=0.25, velocity=62, bus="lead", voice="lead"))
            result.sort(key=lambda n: (n.beat, n.pitch))
            changed = True
        if not changed:
            break
    return result


def _abab_count(notes: Sequence[NoteEvent]) -> int:
    pitches = [n.pitch for n in sorted(notes, key=lambda x: (x.beat, x.pitch))]
    count = 0
    for i in range(len(pitches) - 3):
        a, b, c, d = pitches[i:i + 4]
        if a == c and b == d and a != b:
            count += 1
    return count


def _diversity_counts(notes: Sequence[NoteEvent], bars: int) -> List[Tuple[int, int, int]]:
    rows: List[Tuple[int, int, int]] = []
    for block in range((bars + 1) // 2):
        start = block * 8.0
        end = min(bars * 4.0, start + 8.0)
        seg = [n for n in notes if start <= n.beat < end]
        rows.append((block * 2 + 1, len(seg), len({n.pitch for n in seg})))
    return rows


def _constraints_ok(notes: Sequence[NoteEvent], bars: int,
                    windows: Sequence[Tuple[int, int]]) -> bool:
    if not notes:
        return True
    for note in notes:
        high = _bar_high(int(note.beat // 4), windows)
        if note.pitch < LEAD_SOFT_LOW or note.pitch > high:
            return False
    if _abab_count(notes) != 0:
        return False
    for _, count, distinct in _diversity_counts(notes, bars):
        if count > 0 and distinct < MIN_DISTINCT_PITCHES:
            return False
    pitches = [n.pitch for n in sorted(notes, key=lambda x: (x.beat, x.pitch))]
    if any(abs(pitches[i + 1] - pitches[i]) > 12 for i in range(len(pitches) - 1)):
        return False
    return True


def _dedupe_onsets(notes: Sequence[NoteEvent]) -> List[NoteEvent]:
    chosen: Dict[float, NoteEvent] = {}
    for note in sorted(notes, key=lambda n: (n.beat, -n.pitch)):
        key = round(note.beat, 4)
        if key not in chosen:
            chosen[key] = note
    return sorted(chosen.values(), key=lambda n: (n.beat, n.pitch))


def _enforce_max_interval(notes: Sequence[NoteEvent], params: MusicalParams,
                          chords: Sequence[Chord],
                          windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """最终保险：把任何 >12 半音的相邻音程压回一个八度以内。"""
    out = sorted(notes, key=lambda n: (n.beat, n.pitch))
    if len(out) < 2:
        return out
    prev = out[0].pitch
    for i in range(1, len(out)):
        note = out[i]
        cur = note.pitch
        leap = cur - prev
        if abs(leap) > 12:
            high = _bar_high(int(note.beat // 4), windows)
            chord = chords[min(len(chords) - 1, int(note.beat // 4))]
            pool = _pool_for_bar(params.style, chord, high)
            within = [p for p in pool if p != prev and abs(p - prev) <= 12]
            target = prev + (12 if leap > 0 else -12)
            newp = _nearest_pitch(within, target) if within else fold_pitch_to_range(target, high)
            out[i] = _with_pitch(note, newp)
            cur = newp
        prev = cur
    return out


def _block_onset_sig(block_notes: Sequence[NoteEvent], block_start: float) -> Tuple[float, ...]:
    """2 小节块起音型指纹（相对块起点，与 _measure_repetition2 同口径）。"""
    return tuple(round(float(n.beat) - block_start, 2)
                 for n in sorted(block_notes, key=lambda n: (n.beat, n.pitch)))


def _pitch_ngram_dup_count(notes: Sequence[NoteEvent], n: int = 4) -> int:
    """4 音 pitch n-gram 的重复次数（sum(v-1)，与验收同口径）。"""
    pitches = [int(x.pitch) for x in notes]
    if len(pitches) < n:
        return 0
    counts = Counter(tuple(pitches[i:i + n]) for i in range(len(pitches) - n + 1))
    return sum(v - 1 for v in counts.values() if v > 1)


def _break_block_repetition(notes: Sequence[NoteEvent], bars: int, params: MusicalParams,
                            chords: Sequence[Chord],
                            windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """v9.0 块级重复断路器：拆掉相邻 2 小节块的「起音型完全相同」和 4 音 n-gram 重复。

    只对**后出现**的块动手，且每次候选改动都过一遍 ``_constraints_ok``
    （ABAB==0 / 2 小节 distinct>=4 / 软边界 / 相邻音程<=12）→ 约束不因拆重复而破。

    ① 起音型重复：把块内某个音的起音 ±0.25/0.5/0.75 拍挪到 ``_is_free`` 的空位
       （同块内、同音高、时值不变）。
    ② 4 音 n-gram 重复：把后一次出现的那个音换成同和弦/同 scale 的邻近音
       （仍在 soft range 的池内，就近优先）。
    """
    current = sorted(notes, key=lambda n: (n.beat, n.pitch))
    n_blocks = max(0, (bars + 1) // 2)
    if not current or n_blocks <= 1:
        return current

    # ---- ① 2 小节块起音型：逐个块去重（seen 里放已经放行的起音型）----
    seen: set = set()
    for bi in range(n_blocks):
        start = bi * 8.0
        end = start + 8.0
        for _ in range(80):
            block = [n for n in current if start <= n.beat < end]
            if _block_onset_sig(block, start) not in seen:
                break
            moved = False
            for note in sorted(block, key=lambda n: (n.beat, n.pitch)):
                for delta in (0.25, -0.25, 0.5, -0.5, 0.75, -0.75):
                    nb = round(float(note.beat) + delta, 4)
                    if nb < start or nb >= end:
                        continue
                    if not _is_free(nb, [x for x in current if x is not note]):
                        continue
                    candidate = NoteEvent(beat=nb, pitch=note.pitch, duration=note.duration,
                                          velocity=note.velocity, bus=note.bus, voice=note.voice)
                    trial = sorted([candidate if x is note else x for x in current],
                                   key=lambda n: (n.beat, n.pitch))
                    if not _constraints_ok(trial, bars, windows):
                        continue
                    if _block_onset_sig([x for x in trial if start <= x.beat < end], start) in seen:
                        continue
                    current = trial
                    moved = True
                    break
                if moved:
                    break
            if not moved:
                break
        seen.add(_block_onset_sig([n for n in current if start <= n.beat < end], start))

    # ---- ② 4 音 pitch n-gram 重复：对后一次出现改 1 个音的音高 ----
    for _ in range(256):
        total_dup = _pitch_ngram_dup_count(current)
        if total_dup == 0:
            break
        pitches = [int(x.pitch) for x in current]
        grams = [tuple(pitches[i:i + 4]) for i in range(len(pitches) - 3)]
        counts = Counter(grams)
        dup_grams = [g for g, c in counts.items() if c > 1]
        if not dup_grams:
            break
        gram = dup_grams[0]
        hits = [i for i, g in enumerate(grams) if g == gram]
        start_i = hits[-1]                       # 只改后出现的那一次
        changed = False
        for k in range(start_i, min(len(current), start_i + 4)):
            note = current[k]
            bar = min(len(chords) - 1, int(note.beat // 4))
            high = _bar_high(bar, windows)
            pool = _pool_for_bar(params.style, chords[bar], high)
            for q in sorted((p for p in pool if p != note.pitch),
                            key=lambda p: (abs(p - note.pitch), p)):
                trial = list(current)
                trial[k] = _with_pitch(note, q)
                trial.sort(key=lambda n: (n.beat, n.pitch))
                if not _constraints_ok(trial, bars, windows):
                    continue
                if _pitch_ngram_dup_count(trial) < total_dup:
                    current = trial
                    changed = True
                    break
            if changed:
                break
        if not changed:
            break

    # ---- ③ 强拍和弦契合度兜底：把强拍上的非和弦音吸到最近的同和弦音 ----
    # ①② 的改动（尤其改音高）可能碰掉原有的强拍咬合；这里只对「强拍且非和弦音」
    # 做吸附，每次候选仍须过 _constraints_ok 且不新增 4 音 n-gram 重复。
    for k in range(len(current)):
        note = current[k]
        if not (abs(note.beat % 4.0) < 0.25 or abs(note.beat % 4.0 - 2.0) < 0.25):
            continue
        bar = min(len(chords) - 1, int(note.beat // 4))
        if (note.pitch % 12) in chords[bar].pitch_classes():
            continue
        high = _bar_high(bar, windows)
        tones = chord_tone_pitches(chords[bar], LEAD_SOFT_LOW, high)
        for q in sorted(tones, key=lambda x: (abs(x - note.pitch), x)):
            trial = list(current)
            trial[k] = _with_pitch(note, q)
            trial.sort(key=lambda n: (n.beat, n.pitch))
            if not _constraints_ok(trial, bars, windows):
                continue
            if _pitch_ngram_dup_count(trial) != 0:
                continue
            current = trial
            break

    return current


def _polish_melody(notes: Sequence[NoteEvent], bars: int, params: MusicalParams,
                   chords: Sequence[Chord],
                   windows: Sequence[Tuple[int, int]]) -> List[NoteEvent]:
    """主奏后处理：软边界 -> 大跳解决 -> 反 Ping-Pong -> 音高丰富度 -> 块级重复断路器。"""
    current = _dedupe_onsets(notes)
    for _ in range(6):
        current = _fold_notes(current, windows)
        current = _shape_leaps(current, params, chords, windows)
        current = _break_pingpong(current, params, chords, windows)
        current = _ensure_diversity(current, bars, params, chords, windows)
        current = _fold_notes(current, windows)
        current.sort(key=lambda n: (n.beat, n.pitch))
        if _constraints_ok(current, bars, windows):
            break
    current = _break_pingpong(current, params, chords, windows)
    current = _ensure_diversity(current, bars, params, chords, windows)
    current = _break_pingpong(current, params, chords, windows)
    current = _enforce_max_interval(current, params, chords, windows)
    current = _fold_notes(current, windows)
    current.sort(key=lambda n: (n.beat, n.pitch))
    if _variety_on(params):
        current = _break_block_repetition(current, bars, params, chords, windows)
    current.sort(key=lambda n: (n.beat, n.pitch))
    return current


def _apply_motion_shape(notes: Sequence[NoteEvent], motion: dict) -> List[NoteEvent]:
    """用运动特征调整 lead 的断奏/连奏与音域宽度。"""
    if not isinstance(motion, dict) or not motion:
        return list(notes)
    params = motion.get("params") if isinstance(motion.get("params"), dict) else {}
    articulation = str(motion.get("articulation") or params.get("articulation") or "")
    try:
        span = _clamp(float(params.get(
            "register_span", motion.get("register_span", motion.get("coverage", 1.0))
        )))
    except (TypeError, ValueError):
        span = 1.0
    duration_scale = 0.55 if articulation == "short" else (1.22 if articulation == "long" else 1.0)
    width_scale = 0.60 + 0.40 * span
    center = 70.0
    shaped: List[NoteEvent] = []
    for note in notes:
        pitch = int(round(center + (float(note.pitch) - center) * width_scale))
        pitch = fold_pitch_to_range(pitch)
        duration = max(0.05, min(8.0, float(note.duration) * duration_scale))
        shaped.append(NoteEvent(
            beat=note.beat,
            pitch=pitch,
            duration=round(duration, 4),
            velocity=note.velocity,
            bus=note.bus,
            voice=note.voice,
        ))
    return shaped


# --------------------------------------------------------------------------- #
# 契约函数
# --------------------------------------------------------------------------- #
def generate_lead(params: MusicalParams, bars: int, seed: Optional[int] = None,
                  spotlight_bias: float = 0.0) -> List[NoteEvent]:
    """生成带长连贯动机、轮廓弧线、高光窗口与艺术化护栏的 lead 事件流。"""
    # 运动特征优先：用户动作轨迹 → 旋律密度/张力；没有 motion 时才回退旧 sensor。
    _motion: dict = {}
    try:
        from jazzamb.engine.motif_bank import get_motion_features
        _motion = get_motion_features() or {}
    except Exception:
        _motion = {}
    _mparams = _motion.get("params") if isinstance(_motion.get("params"), dict) else {}
    if _mparams:
        import dataclasses as _dc
        if _mparams.get("density") is not None:
            params = _dc.replace(params, density=max(0.15, min(0.9, float(_mparams["density"]))))
        if _mparams.get("tension") is not None:
            params = _dc.replace(params, tension=max(0.1, min(0.9, float(_mparams["tension"]))))
    else:
        try:
            from jazzamb.engine.motif_bank import get_sensor_modulation
            _mod = get_sensor_modulation() or {}
        except Exception:
            _mod = {}
        if _mod:
            import dataclasses as _dc
            _d = float(_mod.get("density", 0.5))
            _t = float(_mod.get("tension", 0.3))
            params = _dc.replace(params, density=max(0.15, min(0.9, 0.25 + 0.6 * _d)),
                                 tension=max(0.1, min(0.9, 0.2 + 0.6 * _t)))
    if bars <= 0:
        return []

    total_beats = bars * 4.0
    rng = random.Random(seed) if seed is not None else random.Random()
    # 和声方向：按 params.progression_id 选池（缺省 core，旧行为不变）
    chords = progression_for(params.style, bars, getattr(params, "progression_id", "core") or "core")
    energy = _clamp((float(params.density) - 0.20) / 0.60)

    windows = plan_spotlights(bars, energy, params.tension, rng, bias=spotlight_bias)

    eff_airiness = params.airiness
    try:
        from jazzamb.mood.events import current_event_offsets
        off = current_event_offsets()
        eff_airiness = _clamp(params.airiness + off.get("airiness", 0.0))
        if off.get("spotlight", 0.0) > 0.30 and bars >= 2:
            windows.append((0, min(bars, rng.randint(2, 4))))
    except Exception:
        pass
    p_eff = dataclasses.replace(params, airiness=eff_airiness) if abs(eff_airiness - params.airiness) > 1e-9 else params

    theme_a = _pick_theme(params.style, rng)
    # 用户通过手机演奏的旋律动机优先作为主题 A；没有则保持原主题库行为。
    try:
        from jazzamb.engine.motif_bank import get_motif_theme
        _user_theme = get_motif_theme(style=params.style)
        if _user_theme is not None:
            theme_a = _user_theme
    except Exception:
        pass
    theme_b = _pick_theme(params.style, rng)
    # B 段优先用「真实乐句检索种子」：用户动机优先，检索只改 theme_b，绝不动 theme_a。
    # 检索用一个**派生 rng**（同 seed 可复现，跨进程稳定），不消耗主随机流 →
    # A 段（含第 1 小节用户动机）与接入前逐音一致；索引缺失 / 检索空 / 异常时返回
    # None，theme_b 保持上面 _pick_theme 的取值，行为完全退回模板库。
    _retrieved = _bar_index_theme(p_eff, chords[0] if chords else None,
                                  random.Random(f"bar_index|{seed}"))
    if _retrieved is not None:
        theme_b = _retrieved

    notes: List[NoteEvent] = []
    start = 0.0
    prev_pitch: Optional[int] = None
    unit_idx = 0
    variety_on = _variety_on(p_eff)
    while start < total_beats - 1e-9:
        unit = min(LEAD_UNIT, total_beats - start)
        bar = int(start // 4)
        pname = _plan_name(unit_idx) if variety_on else ("A", "A'", "B", "A''")[unit_idx % 4]
        cycle_idx = unit_idx // 4

        rest_unit = False
        if p_eff.airiness >= 0.70:
            rest_unit = (unit_idx % 2 == 1)
        elif p_eff.airiness >= 0.62:
            rest_unit = (unit_idx % 3 == 2)
        if rest_unit:
            start += LEAD_UNIT
            unit_idx += 1
            continue

        high = _bar_high(bar, windows)
        register_hint = REGISTER_CONTOUR[unit_idx % len(REGISTER_CONTOUR)]
        cyc_theme_a = _cycle_theme(theme_a, cycle_idx) if variety_on else theme_a
        cyc_theme_b = _cycle_theme(theme_b, cycle_idx) if variety_on else theme_b
        if _in_spotlight(bar, windows):
            phr = _make_spotlight_phrase(cyc_theme_a, p_eff, chords, start, unit, rng, prev_pitch,
                                         register_hint=register_hint)
        elif pname == "A":
            phr = _make_breath_phrase(cyc_theme_a, p_eff, chords, start, unit, rng, prev_pitch,
                                      mode="theme", drama=True, high=high,
                                      register_hint=register_hint)
        elif pname == "A'":
            phr = _make_breath_phrase(cyc_theme_a, p_eff, chords, start, unit, rng, prev_pitch,
                                      mode="invert",
                                      drama=False, high=high, register_hint=register_hint)
        elif pname == "B":
            phr = _make_breath_phrase(cyc_theme_b, p_eff, chords, start, unit, rng, prev_pitch,
                                      mode="theme", drama=True, high=high,
                                      register_hint=register_hint)
        else:  # A''
            phr = _make_breath_phrase(cyc_theme_a, p_eff, chords, start, unit, rng, prev_pitch,
                                      mode="rhythmic", drama=False, high=high,
                                      register_hint=register_hint)

        if phr:
            notes.extend(phr)
            prev_pitch = phr[-1].pitch
        start += LEAD_UNIT
        unit_idx += 1

    notes = _polish_melody(notes, bars, p_eff, chords, windows)
    notes = _apply_motion_shape(notes, _motion)
    notes.sort(key=lambda n: (n.beat, n.pitch))
    return notes


def lead_density(notes: Sequence[NoteEvent], bars: int) -> float:
    if bars <= 0:
        return 0.0
    return len(notes) / (bars * 4.0)


def coverage_ratio(notes: Sequence[NoteEvent], bars: int) -> float:
    """lead 音符时值并集覆盖的拍数 / 总拍数。"""
    total = bars * 4.0
    if total <= 0:
        return 0.0
    intervals = sorted((n.beat, n.beat + n.duration) for n in notes)
    covered = 0.0
    cur_start = cur_end = None
    for s, e in intervals:
        if e <= s:
            continue
        if cur_start is None:
            cur_start, cur_end = s, e
        elif s <= cur_end + 1e-9:
            cur_end = max(cur_end, e)
        else:
            covered += cur_end - cur_start
            cur_start, cur_end = s, e
    if cur_start is not None:
        covered += cur_end - cur_start
    return covered / total
