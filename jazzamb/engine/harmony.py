# -*- coding: utf-8 -*-
"""和声语汇层（v8.0 多风格扩展版）。

提供互相独立的爵士和声进行：
  - jp_club_jazz：A 小调 / C 大调关系网内的 16 小节循环，包含
    iv-V-i 骨架、丸サ進行、半音下行七和弦链、平行小调借用 bVI/bVII；
  - us_swing  ：F 大调经典 ii-V-I；
  - v8.0 新增：bossa_lounge / modal_nocturne / blues_shuffle /
    lofi_chill / latin_jazz / soul_jazz（各有 core + alt 两个 16 小节池）。

本模块只负责「和弦是什么、怎么排列成可演奏的音高」，不产生节奏，
所有节奏型由 rhythm.py 消费。输出音高均为 MIDI note number。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple


# --------------------------------------------------------------------------- #
# 和弦定义
# --------------------------------------------------------------------------- #
# v6.1 新增两个可选进行池（不改变默认 16/4 小节循环）：
#   - jp_club_jazz / modal_bossa：Dm9-G13-Cmaj9-Fmaj9-Bbmaj9-E7(b9)-Am9-E7(b13)
#   - us_swing / ii_v_i_chain：4 组 ii-V-I + C7(b13) 回卷
# 依据见 data/midi_library/REPORT.md 与 features.json。
@dataclass(frozen=True)
class Chord:
    """一个和弦的抽象描述（根音用 pitch class 表示，0=C）。"""

    name: str
    root: int                    # pitch class，0..11
    intervals: Tuple[int, ...]   # 相对根音的半音音程，包含 0
    degree: str                  # 调内级数标记：iv / V / i / ii / I

    def pitch_classes(self) -> Tuple[int, ...]:
        """返回和弦包含的全部 pitch class（去重、升序）。"""
        return tuple(sorted({(self.root + iv) % 12 for iv in self.intervals}))

    def extension_intervals(self) -> Tuple[int, ...]:
        """返回 9/11/13 等延伸音的半音音程（>=12）。"""
        return tuple(iv for iv in self.intervals if iv >= 12)


# --------------------------------------------------------------------------- #
# jp_club_jazz：16 小节和声循环
# --------------------------------------------------------------------------- #
# 旧版只有 8 小节 iv-V-i 色彩转换。v4.1 把它扩成 16 小节五段式：
#   1) 0~2   ：A 小调 iv-V-i 骨架，保留原有功能解决；
#   2) 3~7   ：丸サ進行 IVmaj7 -> III7 -> vim7 -> vm7 -> I7（C 大调关系）；
#   3) 8~11  ：平行小调借用 bVImaj7 / bVII7，再回到 V-i；
#   4) 12~14 ：C#m7 -> Cm7 -> Bm7 半音下行七和弦链；
#   5) 15    ：E13(b9) 属功能回卷，循环回 Dm11。
# 这样 8 小节短片段拿到的是「iv-V-i + 完整丸サ」，16 小节长循环才展开
# 借用与半音链；9/11/13 延伸音写入和弦定义本身，comp_voicing 再以 Rootless
# 方式取 3/7/9/13。
JP_CORE_PROGRESSION: Tuple[Chord, ...] = (
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "iv"),          # D F A C E G
    Chord("E13(b9)", 4, (0, 4, 7, 10, 13, 21), "V"),        # E G# B D F C#
    Chord("Am9(13)", 9, (0, 3, 7, 10, 14, 21), "i"),        # A C E G B F#
)

# 平行小调借用：A 小调的同主音大调色彩。Fmaj7 同时是 C 大调的 IV，
# G7(b13) 作为 bVII7 带回 E7(b13) 的属功能，形成「借用 -> 解决」。
JP_PARALLEL_BORROW: Tuple[Chord, ...] = (
    Chord("bVImaj7(9,13)", 5, (0, 4, 7, 11, 14, 21), "bVI"),  # F A C E G D
    Chord("bVII7(b13)", 7, (0, 4, 7, 10, 14, 20), "bVII7"),   # G B D F A Eb
    Chord("E7(b13)", 4, (0, 4, 7, 10, 14, 20), "V"),          # E G# B D F# C
    Chord("Am9", 9, (0, 3, 7, 10, 14), "i"),                  # A C E G B
)

# 丸サ進行（C 大调关系，正好落在 A 小调的关系大调上）：
# IVmaj7 -> III7 -> vim7 -> vm7 -> I7。
MARUSA_PROGRESSION: Tuple[Chord, ...] = (
    Chord("IVmaj7(9,13)", 5, (0, 4, 7, 11, 14, 21), "IVmaj7"),  # F A C E G D
    Chord("III7(9,13)", 4, (0, 4, 7, 10, 14, 21), "III7"),       # E G# B D F# C#
    Chord("vim7(9,13)", 9, (0, 3, 7, 10, 14, 21), "vi7"),        # A C E G B F#
    Chord("vm7(9,13)", 7, (0, 3, 7, 10, 14, 21), "vm7"),         # G Bb D F A E
    Chord("I7(9,13)", 0, (0, 4, 7, 10, 14, 21), "I7"),           # C E G Bb D A
)

# 半音下行七和弦链：C#m7 -> Cm7 -> Bm7。每小节一个和弦，
# 用七和弦的 3/7 音保持声部密度，同时低音半音级进制造都市夜色的下滑感。
CHROMATIC_DESCENDING: Tuple[Chord, ...] = (
    Chord("C#m7(9,13)", 1, (0, 3, 7, 10, 14, 21), "chromatic"),  # C# E G# B D# A#
    Chord("Cm7(9,13)", 0, (0, 3, 7, 10, 14, 21), "chromatic"),   # C Eb G Bb D A
    Chord("Bm7(9,13)", 11, (0, 3, 7, 10, 14, 21), "chromatic"),  # B D F# A C# G#
)

JP_PROGRESSION: Tuple[Chord, ...] = (
    JP_CORE_PROGRESSION
    + MARUSA_PROGRESSION
    + JP_PARALLEL_BORROW
    + CHROMATIC_DESCENDING
    + (Chord("E13(b9)", 4, (0, 4, 7, 10, 13, 21), "V"),)  # 16 小节回卷属和弦
)

# us_swing：F 大调。ii-V-I 经典循环。
US_PROGRESSION: Tuple[Chord, ...] = (
    Chord("Gm7", 7, (0, 3, 7, 10), "ii"),                 # G Bb D F
    Chord("C7(b9)", 0, (0, 4, 7, 10, 13), "V"),           # C E G Bb Db
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),            # F A C E G
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),
)

# 8 小节 ii-V-I 链：Charlie 的 Drop2/Drop3 练习每个文件都是
# Dm7 / G7(b9) / Cmaj7（或其移调）两小节一组；把 4 组串成可循环的
# 8 小节版本，并在尾端加 C7(b13) 作为回卷属和弦。
# ref: us_charlie_drop2_C_iiV7I.mid
# ref: us_charlie_drop3_C_iiV7I.mid
US_II_V_I_CHAIN: Tuple[Chord, ...] = (
    Chord("Gm7", 7, (0, 3, 7, 10), "ii"),
    Chord("C7(b9)", 0, (0, 4, 7, 10, 13), "V"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),
    Chord("Dm7", 2, (0, 3, 7, 10), "vi"),
    Chord("Gm7", 7, (0, 3, 7, 10), "ii"),
    Chord("C7(b9)", 0, (0, 4, 7, 10, 13), "V"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),
    Chord("C7(b13)", 0, (0, 4, 7, 10, 14, 20), "V"),
)

# jp 的 modal/bossa 近邻进行：Dm9 - G13 - Cmaj9 - Fmaj9 - Bbmaj9 -
# E7(b9) - Am9 - E7(b13)。前四个和弦来自 BlueInGreen / bossa 样本里
# 反复出现的 m9→13→maj9 色彩链，后四个和弦保留 A 小调 V-i 回卷。
# ref: jp_modal_BlueInGreen.mid
# ref: bossa_GirlFromIpanema.mid
JP_MODAL_BOSSA: Tuple[Chord, ...] = (
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "iv"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "bVII13"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "bIIImaj9"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "bVImaj9"),
    Chord("Bbmaj9", 10, (0, 4, 7, 11, 14), "bIImaj9"),
    Chord("E7(b9)", 4, (0, 4, 7, 10, 13), "V"),
    Chord("Am9", 9, (0, 3, 7, 10, 14), "i"),
    Chord("E7(b13)", 4, (0, 4, 7, 10, 14, 20), "V"),
)

# =========================================================================== #
# v8.0 新增六风格和声语汇（RAG_STYLE_PACK）
# --------------------------------------------------------------------------- #
# 每个风格 2 个 16 小节进行池：core 是风格主词，alt 是供 RAG 轮换的近亲变体。
# Chord 的 intervals 里 14=9、17=11、18=#11、21=13、20=b13、13=b9 都写在 >=12。
# =========================================================================== #

# bossa_lounge：F 大调 bossa。core 是 I-ii-V-I 的软切分底盘：Fmaj9 → Gm9 →
# C13 → Fmaj9 起句；第 6/12 小节的 D9 是 Gm9 的副属（F# 色彩），第 10 小节
# Bm7b5 是 Bb → Am 的半音替代，末小节 C13 回卷。大九和弦的 9/13 延伸是
# bossa 的「阳光」听感。全池只落 F 大调 + #11(B) + F#（D9 三音）。
BOSSA_LOUNGE_CORE: Tuple[Chord, ...] = (
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),
    Chord("Gm9", 7, (0, 3, 7, 10, 14), "ii"),
    Chord("C13", 0, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),
    Chord("Am9", 9, (0, 3, 7, 10, 14), "iii"),
    Chord("D9", 2, (0, 4, 7, 10, 14), "VI9"),
    Chord("Gm9", 7, (0, 3, 7, 10, 14), "ii"),
    Chord("C13", 0, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Bbmaj9", 10, (0, 4, 7, 11, 14), "IV"),
    Chord("Bm7b5", 11, (0, 3, 6, 10), "iii7b5"),
    Chord("Am9", 9, (0, 3, 7, 10, 14), "iii"),
    Chord("D9", 2, (0, 4, 7, 10, 14), "VI9"),
    Chord("Gm9", 7, (0, 3, 7, 10, 14), "ii"),
    Chord("C13", 0, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),
    Chord("C13", 0, (0, 4, 7, 10, 14, 21), "V"),
)

# bossa_lounge 的 alt 池：Fmaj7#11 的 lydian 色彩 + Bbmaj9/Bm7b5 的大小调
# 借用，比 core 更「咖啡馆」；和弦骨架与 core 同调，可直接换池不出调。
BOSSA_LOUNGE_ALT: Tuple[Chord, ...] = (
    Chord("Fmaj7#11", 5, (0, 4, 7, 11, 18), "I#11"),
    Chord("Gm9", 7, (0, 3, 7, 10, 14), "ii"),
    Chord("C13", 0, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),
    Chord("Bbmaj9", 10, (0, 4, 7, 11, 14), "IV"),
    Chord("Bm7b5", 11, (0, 3, 6, 10), "iii7b5"),
    Chord("Am9", 9, (0, 3, 7, 10, 14), "iii"),
    Chord("D9", 2, (0, 4, 7, 10, 14), "VI9"),
    Chord("Gm9", 7, (0, 3, 7, 10, 14), "ii"),
    Chord("C13", 0, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "I"),
    Chord("D9", 2, (0, 4, 7, 10, 14), "VI9"),
    Chord("Gm9", 7, (0, 3, 7, 10, 14), "ii"),
    Chord("C13", 0, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Fmaj7#11", 5, (0, 4, 7, 11, 18), "I#11"),
    Chord("C13", 0, (0, 4, 7, 10, 14, 21), "V"),
)

# modal_nocturne：D dorian 的静态调式场。Dm11 连铺 4 小节（i），
# 再换 Ebmaj7#11 4 小节（bII 的 lydian 上主和弦）——只换色彩不换根音
# 重心，是 modal jazz「两个和弦撑 8 小节」的夜曲写法；9/11/#11 都在
# 和弦定义里。16 小节 = 上述 8 小节走两遍。
MODAL_NOCTURNE_CORE: Tuple[Chord, ...] = (
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
)

# modal_nocturne 的 alt 池：把 Dm11/Ebmaj7#11 的二元场打散，
# 插入 D dorian 里最亮的两个调式色彩和弦——G13（IV13）与
# Bbmaj7#11（bVImaj7#11）——更「夜曲转场」，全部仍属同一音阶集合。
MODAL_NOCTURNE_ALT: Tuple[Chord, ...] = (
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "IV13"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "IV13"),
    Chord("Bbmaj7#11", 10, (0, 4, 7, 11, 18), "bVImaj7#11"),
    Chord("Bbmaj7#11", 10, (0, 4, 7, 11, 18), "bVImaj7#11"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Ebmaj7#11", 3, (0, 4, 7, 11, 18), "bII"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
    Chord("Dm11", 2, (0, 3, 7, 10, 14, 17), "i"),
)

# blues_shuffle：F 12 小节 blues 的骨架——F7 x4 → Bb7 x2 → F7 x2 →
# C7 → Bb7 → F7 → C7（第 1~12 小节），再用 I-IV-I-V 的 4 小节回卷
# 补足 16 小节循环。属七链和 b7（Eb）是 shuffle 摇摆的根。
BLUES_SHUFFLE_CORE: Tuple[Chord, ...] = (
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("Bb7", 10, (0, 4, 7, 10), "IV7"),
    Chord("Bb7", 10, (0, 4, 7, 10), "IV7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("C7", 0, (0, 4, 7, 10), "V7"),
    Chord("Bb7", 10, (0, 4, 7, 10), "IV7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("C7", 0, (0, 4, 7, 10), "V7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("Bb7", 10, (0, 4, 7, 10), "IV7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("C7(b13)", 0, (0, 4, 7, 10, 14, 20), "V7(b13)"),
)

# blues_shuffle 的 alt 池：经典「quick change」——第 2 小节先升到 IV7，
# 第 8 小节 D7(b9) 接 G7 的次级属链，最后 4 小节回到 I-IV-I-V 收口。
BLUES_SHUFFLE_ALT: Tuple[Chord, ...] = (
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("Bb7", 10, (0, 4, 7, 10), "IV7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("Bb7", 10, (0, 4, 7, 10), "IV7"),
    Chord("Bb7", 10, (0, 4, 7, 10), "IV7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("D7(b9)", 2, (0, 4, 7, 10, 13), "VI7(b9)"),
    Chord("G7", 7, (0, 4, 7, 10), "II7"),
    Chord("C7", 0, (0, 4, 7, 10), "V7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("C7", 0, (0, 4, 7, 10), "V7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("Bb7", 10, (0, 4, 7, 10), "IV7"),
    Chord("F7", 5, (0, 4, 7, 10), "I7"),
    Chord("C7", 0, (0, 4, 7, 10), "V7"),
)

# lofi_chill：Dm9–G13–Cmaj9–A7(b13) 的 4 小节循环 x4。教科书级的
# ii-V-I-VI，A7(b13) 的 b13 给 C 大调添一口「没睡醒」的降色，Dm9 的
# 9 音和 G13 的 13 音把三和弦味盖掉，是 lo-fi 的软垫。
LOFI_CHILL_LOOP: Tuple[Chord, ...] = (
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b13)", 9, (0, 4, 7, 10, 14, 20), "VI7(b13)"),
)
LOFI_CHILL_CORE: Tuple[Chord, ...] = LOFI_CHILL_LOOP * 4

# lofi_chill 的 alt 池：后半段用 Bbmaj9 的 bVII 借用来回摆，音量不升、
# 色彩更糊；仍缠着 Dm9-G13-Cmaj9-A7(b13) 的 4 小节 loop 走。
LOFI_CHILL_ALT: Tuple[Chord, ...] = (
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b13)", 9, (0, 4, 7, 10, 14, 20), "VI7(b13)"),
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b13)", 9, (0, 4, 7, 10, 14, 20), "VI7(b13)"),
    Chord("Bbmaj9", 10, (0, 4, 7, 11, 14), "bVIImaj9"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V"),
    Chord("Bbmaj9", 10, (0, 4, 7, 11, 14), "bVIImaj9"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b13)", 9, (0, 4, 7, 10, 14, 20), "VI7(b13)"),
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
)

# latin_jazz：Dm7–G7(b13)–Cmaj9–A7(b9) 的 4 小节循环 x4，是 C 大调的
# ii-V-I-VI；G7(b13) 的 b13 与 A7(b9) 的 b9 是拉丁常备的 alter 音，
# 和声面比 bossa 更硬、更亮。clave / tumbao 的低音节奏由 rhythm 层负责。
LATIN_JAZZ_LOOP: Tuple[Chord, ...] = (
    Chord("Dm7", 2, (0, 3, 7, 10), "ii"),
    Chord("G7(b13)", 7, (0, 4, 7, 10, 14, 20), "V7(b13)"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b9)", 9, (0, 4, 7, 10, 13), "VI7(b9)"),
)
LATIN_JAZZ_CORE: Tuple[Chord, ...] = LATIN_JAZZ_LOOP * 4

# latin_jazz 的 alt 池：前 8 小节用 Dm9/G13 的软延伸，中途 Fmaj9-G13-
# Em7-A7(b9) 作中段桥，后半回主进行；同属 C 大调，铜管句有落点。
LATIN_JAZZ_ALT: Tuple[Chord, ...] = (
    Chord("Dm7", 2, (0, 3, 7, 10), "ii"),
    Chord("G7(b13)", 7, (0, 4, 7, 10, 14, 20), "V7(b13)"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b9)", 9, (0, 4, 7, 10, 13), "VI7(b9)"),
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V13"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b9)", 9, (0, 4, 7, 10, 13), "VI7(b9)"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "IVmaj9"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V13"),
    Chord("Em7", 4, (0, 3, 7, 10), "iii7"),
    Chord("A7(b9)", 9, (0, 4, 7, 10, 13), "VI7(b9)"),
    Chord("Dm7", 2, (0, 3, 7, 10), "ii"),
    Chord("G7(b13)", 7, (0, 4, 7, 10, 14, 20), "V7(b13)"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b9)", 9, (0, 4, 7, 10, 13), "VI7(b9)"),
)

# soul_jazz：C 大调 soul vamp：Cmaj9–Am9–Dm9–G13 的 4 小节转 x4，
# I-vi-ii-V 的经典 doo-wop 转圈；9/13 延伸与 G13 的 13 音是风琴
# 三重奏的肥厚底色。
SOUL_JAZZ_LOOP: Tuple[Chord, ...] = (
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("Am9", 9, (0, 3, 7, 10, 14), "vi"),
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V13"),
)
SOUL_JAZZ_CORE: Tuple[Chord, ...] = SOUL_JAZZ_LOOP * 4

# soul_jazz 的 alt 池：在 I-vi-ii-V 骨架上插入 Fmaj9（IV）与 Em7-A7(b9)
# 的教堂式转位（gospel turnaround），是灵魂爵士的「呼应句」和声版。
SOUL_JAZZ_ALT: Tuple[Chord, ...] = (
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("Am9", 9, (0, 3, 7, 10, 14), "vi"),
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V13"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("Am9", 9, (0, 3, 7, 10, 14), "vi"),
    Chord("Fmaj9", 5, (0, 4, 7, 11, 14), "IV"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V13"),
    Chord("Em7", 4, (0, 3, 7, 10), "iii7"),
    Chord("A7(b9)", 9, (0, 4, 7, 10, 13), "VI7(b9)"),
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V13"),
    Chord("Cmaj9", 0, (0, 4, 7, 11, 14), "I"),
    Chord("A7(b9)", 9, (0, 4, 7, 10, 13), "VI7(b9)"),
    Chord("Dm9", 2, (0, 3, 7, 10, 14), "ii"),
    Chord("G13", 7, (0, 4, 7, 10, 14, 21), "V13"),
)

# 风格 → 可选进行池。默认仍指回原来的 16/4 小节循环，保证旧调用不变；
# 新增池通过 progression_for(style, bars, progression_id=...) 显式选择。
PROGRESSION_POOLS = {
    "jp_club_jazz": {
        "core": JP_PROGRESSION,
        "modal_bossa": JP_MODAL_BOSSA,
    },
    "us_swing": {
        "core": US_PROGRESSION,
        "ii_v_i_chain": US_II_V_I_CHAIN,
    },
    "bossa_lounge": {
        "core": BOSSA_LOUNGE_CORE,
        "bossa_alt": BOSSA_LOUNGE_ALT,
    },
    "modal_nocturne": {
        "core": MODAL_NOCTURNE_CORE,
        "modal_alt": MODAL_NOCTURNE_ALT,
    },
    "blues_shuffle": {
        "core": BLUES_SHUFFLE_CORE,
        "blues_alt": BLUES_SHUFFLE_ALT,
    },
    "lofi_chill": {
        "core": LOFI_CHILL_CORE,
        "lofi_alt": LOFI_CHILL_ALT,
    },
    "latin_jazz": {
        "core": LATIN_JAZZ_CORE,
        "latin_alt": LATIN_JAZZ_ALT,
    },
    "soul_jazz": {
        "core": SOUL_JAZZ_CORE,
        "soul_alt": SOUL_JAZZ_ALT,
    },
}

# 风格 → 默认循环（供外部/调试直接取用，保持旧接口）
PROGRESSIONS = {
    "jp_club_jazz": JP_PROGRESSION,
    "us_swing": US_PROGRESSION,
    "bossa_lounge": BOSSA_LOUNGE_CORE,
    "modal_nocturne": MODAL_NOCTURNE_CORE,
    "blues_shuffle": BLUES_SHUFFLE_CORE,
    "lofi_chill": LOFI_CHILL_CORE,
    "latin_jazz": LATIN_JAZZ_CORE,
    "soul_jazz": SOUL_JAZZ_CORE,
}

# 日系 pedal bass 的常用持续音：主音 A。rhythm.py 暂未接入时，
# 外部可直接调用 pedal_bass_pitch(chord, JP_PEDAL_PC) 得到 A1=33。
JP_PEDAL_PC = 9


def progression_for(style: str, bars: int, progression_id: str = "core") -> List[Chord]:
    """返回指定风格、指定小节数的逐小节和弦序列。

    兼容旧接口：不传 progression_id 时与 v4.1 完全一致（jp=16 小节，
    us=4 小节）。新增进行池可用 progression_id="modal_bossa"（jp）或
    progression_id="ii_v_i_chain"（us）显式选择。
    """
    if bars <= 0:
        return []
    pool = PROGRESSION_POOLS.get(style, PROGRESSION_POOLS["jp_club_jazz"])
    base = pool.get(progression_id, pool["core"])
    return [base[i % len(base)] for i in range(bars)]


def available_progressions(style: str) -> Tuple[str, ...]:
    """列出某风格可用的进行池 id，供 UI/调试/未来 RAG 选择。"""
    pool = PROGRESSION_POOLS.get(style, {})
    return tuple(pool.keys())


def alt_progression_id(style: str) -> str:
    """返回该风格第一个非 core 的进行池 id；没有 alt 池时返回 "core"。"""
    pool = PROGRESSION_POOLS.get(style, {})
    for pid in pool:
        if pid != "core":
            return pid
    return "core"


def chord_for_beat(style: str, beat: float) -> Chord:
    """返回某一拍位置所处的和弦（每小节一个和弦）。"""
    bar = int(max(0.0, beat) // 4)
    return progression_for(style, bar + 1)[bar]


# --------------------------------------------------------------------------- #
# 音高工具
# --------------------------------------------------------------------------- #
def _place_pitch_class(pc: int, low: int, high: int) -> int:
    """把 pitch class 放进 [low, high] 音域，返回最靠近 low 的音高。"""
    value = low + ((pc - low) % 12)
    if value > high:
        value -= 12
    return value


def _rootless_relative_pcs(chord: Chord) -> List[int]:
    """提取 Rootless Voicing 的四个相对音级：3 / 7 / 9 / 13。

    延伸音优先取和弦定义中真实存在的 9（或 b9/#9）与 13（或 b13）；
    若和弦只有 11，则用 11 作为第四色彩音，保证始终是四音开放排列。
    """
    classes = {iv % 12 for iv in chord.intervals if iv % 12 != 0}

    def pick(*wanted: int) -> int | None:
        for pc in wanted:
            if pc in classes:
                return pc
        return None

    third = pick(3, 4)
    seventh = pick(10, 11)
    ninth = pick(2, 1)          # 自然 9 优先，其次 b9；#9 用 3 兜底
    thirteenth = pick(9, 8)     # 自然 13 优先，其次 b13

    picked: List[int] = []
    for pc in (third, seventh, ninth, thirteenth):
        if pc is not None and pc not in picked:
            picked.append(pc)

    # 极简三和弦兜底：从剩余色彩音中补齐到四个音，绝不把根音放回来。
    # 若原和弦只有 3/7，则补 9 与 13，保证 Rootless 四声部语汇完整。
    for pc in sorted(classes) + [2, 9, 5, 1, 6, 8]:
        if len(picked) >= 4:
            break
        if pc not in picked:
            picked.append(pc)

    return picked[:4]


def bass_pitch(chord: Chord, octave: int = 2, pedal_pc: int | None = None) -> int:
    """和弦低音音高；传入 pedal_pc 时返回该持续音（Pedal Bass）。

    octave=2 时 C2=36。保持原有 bass_pitch(chord, octave) 调用兼容，
    新增的 pedal_pc 只在显式传入时生效。
    """
    pc = chord.root if pedal_pc is None else pedal_pc
    return 12 * (octave + 1) + (pc % 12)


def pedal_bass_pitch(chord: Chord, pedal_pc: int, octave: int = 1) -> int:
    """Pedal Bass 接口：在低音区返回固定持续音。

    例：A 小调主音 pedal -> pedal_bass_pitch(chord, 9) == 33 (A1)。
    chord 参数保留是为了让 rhythm.py / 外部调度器用同一套和弦对象调用。
    """
    return bass_pitch(chord, octave=octave, pedal_pc=pedal_pc)


def comp_voicing(chord: Chord) -> List[int]:
    """电钢 comp 的 Rootless Voicing：省略根音，取 3 / 7 / 9 / 13。

    四个音按 3-7-9-13 的纵向顺序落在 C4~E5 附近，避免与贝斯根音打架；
    所有音都不含和弦根音的 pitch class，符合现代日系 EP 的透明排列。
    """
    rel = _rootless_relative_pcs(chord)
    if not rel:
        return []

    # 每个声部给定一个约一个八度的窗口，逐个放置并保持从低到高的顺序。
    windows = ((55, 66), (58, 69), (60, 72), (64, 76))
    result: List[int] = []
    for i, rel_pc in enumerate(rel[:4]):
        low, high = windows[i]
        midi = _place_pitch_class((chord.root + rel_pc) % 12, low, high)
        # 防止相邻声部倒挂；必要时向上补一个八度（仍保持无根音）。
        while result and midi <= result[-1]:
            midi += 12
        if midi > 88:
            midi -= 12
        result.append(midi)
    return sorted(result)


def comp_voicing_variant(chord: Chord, variant: int = 0) -> List[int]:
    """同一和弦的多种 rootless voicing（全无根音，音域 55~88），供 comp 轮换。

    variant 0: 3-7-9-13 标准排列
    variant 1: 第一转位（最低声部上移八度）
    variant 2: open voicing（低两声部降八度 + 高声部上移，宽排列）
    """
    base = comp_voicing(chord)
    if not base:
        return base
    v = int(variant) % 3
    if v == 0:
        return list(base)
    if v == 1:
        # 第一转位：最低声部上移八度
        out = sorted(base[1:] + [base[0] + 12])
    else:
        # 第二转位：最低两声部上移八度（closed voicing，仍无根音）
        out = sorted(base[2:] + [base[0] + 12, base[1] + 12])
    # 音域夹紧（一次性整体平移，不循环）
    if min(out) < 55:
        out = [p + 12 for p in out]
    if max(out) > 88:
        out = [p - 12 for p in out]
    return sorted(out)


def pad_voicing(chord: Chord) -> List[int]:
    """Pad 用的宽音域铺底 voicing（含根音，C3~G4 附近）。"""
    root = 12 * 4 + chord.root  # C3 = 48
    pitches = sorted({root + iv for iv in chord.intervals})
    return [p for p in pitches if 43 <= p <= 79]


def guide_tones(chord: Chord) -> List[int]:
    """只取 3 音与 7 音（给需要更薄织体的场合）。"""
    pcs = [chord.root + iv for iv in chord.intervals]
    third = next((p for p in pcs if (p - chord.root) % 12 in (3, 4)), chord.root + 4)
    seventh = next((p for p in pcs if (p - chord.root) % 12 in (10, 11)), chord.root + 10)
    return sorted({_place_pitch_class(third, 55, 72), _place_pitch_class(seventh, 55, 72)})


def scale_pitch_classes(style: str) -> Tuple[int, ...]:
    """旋律音阶的 pitch class 集合（含风格化色彩音）。"""
    if style == "us_swing":
        # F 大调 + 蓝调音（b3=Ab(8)、b5=B(11)、b7=Eb(3)），增强美式摇摆辨识度
        return (5, 7, 9, 10, 0, 2, 4, 8, 11, 3)
    if style == "bossa_lounge":
        # F 大调 + D9 副属的 F#(6) + Fmaj7#11 的 #11=B(11)：bossa 的明亮色彩
        return (0, 2, 4, 5, 6, 7, 9, 10, 11)
    if style == "modal_nocturne":
        # D dorian (D E F G A B C) + Ebmaj7#11 的 Eb(3)、Bb(10) 调式色彩
        return (0, 2, 3, 4, 5, 7, 9, 10, 11)
    if style == "blues_shuffle":
        # F 混合蓝调：F 混合利底亚 + b3=Ab(8)、b5=B(11)、D7(b9) 的 C#(6)
        return (0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)
    if style == "lofi_chill":
        # C 大调 + A7(b13) 的 C#(1)、Bbmaj9 的 Bb(10)：lo-fi 的雾感色彩
        return (0, 1, 2, 4, 5, 7, 9, 10, 11)
    if style == "latin_jazz":
        # D 小调拉丁：D 小调 + G7(b13) 的 Eb(3)、A7(b9) 的 Bb(10)、C#(1)
        return (0, 1, 2, 3, 4, 5, 7, 9, 10, 11)
    if style == "soul_jazz":
        # C 大调 soul + 蓝调音 b3=Eb(3)、#4=F#(6)、b7=Bb(10)、A7(b9) 的 C#(1)
        return (0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11)
    # A 自然小调 + 多利亚色彩 F#(6)，更现代的日系
    return (9, 11, 0, 2, 4, 5, 7, 6)


def scale_pitches(style: str, low: int = 55, high: int = 84) -> List[int]:
    """返回 [low, high] 内属于该风格音阶的全部 MIDI 音高。"""
    pcs = set(scale_pitch_classes(style))
    return [p for p in range(low, high + 1) if p % 12 in pcs]


def chord_tone_pitches(chord: Chord, low: int = 55, high: int = 84) -> List[int]:
    """返回 [low, high] 内的和弦音 MIDI 音高。"""
    pcs = set(chord.pitch_classes())
    return [p for p in range(low, high + 1) if p % 12 in pcs]


def describe_progression(style: str, bars: int = 4) -> str:
    """给日志/验证脚本用的可读进行描述。"""
    return " | ".join(ch.name for ch in progression_for(style, bars))


def jp_harmony_vocabulary() -> Dict[str, object]:
    """返回 jp_club_jazz 的和声语汇清单，供日志与验收脚本检查。"""
    return {
        "key": "A minor / C major relative",
        "core_iv_V_i": [ch.name for ch in JP_CORE_PROGRESSION],
        "marusa_progression": [ch.name for ch in MARUSA_PROGRESSION],
        "marusa_degrees": [ch.degree for ch in MARUSA_PROGRESSION],
        "chromatic_descending": [ch.name for ch in CHROMATIC_DESCENDING],
        "parallel_minor_borrow": [ch.name for ch in JP_PARALLEL_BORROW],
        "borrow_degrees": [ch.degree for ch in JP_PARALLEL_BORROW if ch.degree in ("bVI", "bVII7")],
        "progression_pools": {key: list(pool.keys()) for key, pool in PROGRESSION_POOLS.items()},
        "modal_bossa": [ch.name for ch in JP_MODAL_BOSSA],
        "pedal_bass": {
            "available": True,
            "function": "pedal_bass_pitch(chord, pedal_pc)",
            "default_pedal_pc": JP_PEDAL_PC,
        },
        "rootless_comp": {
            "available": True,
            "function": "comp_voicing(chord)",
            "voices": "3/7/9/13, root omitted",
        },
    }
