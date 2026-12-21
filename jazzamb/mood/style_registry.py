# -*- coding: utf-8 -*-
"""JazzAmbient 八风格注册表（RAG 多风格扩展 v8.0）。

统一登记风格 id、中文名、BPM 区间与默认 swing，供 mood.mapper /
mood.guardrails / mood.scenarios / web.app 的白名单共用，避免硬编码散落。
"""

ALL_STYLES = (
    "jp_club_jazz",
    "us_swing",
    "bossa_lounge",
    "modal_nocturne",
    "blues_shuffle",
    "lofi_chill",
    "latin_jazz",
    "soul_jazz",
)

# v8.0 新增的六个风格（旧两风格之外）
NEW_STYLES = ALL_STYLES[2:]

STYLE_LABELS = {
    "jp_club_jazz": "日系俱乐部爵士",
    "us_swing": "美式摇摆",
    "bossa_lounge": "波萨诺瓦",
    "modal_nocturne": "调式夜曲",
    "blues_shuffle": "蓝调摇摆",
    "lofi_chill": "慵懒 Lo-fi",
    "latin_jazz": "拉丁爵士",
    "soul_jazz": "灵魂爵士",
}

# 每个风格一条：(min, typical_min, typical_max, max)
STYLE_BPM = {
    "jp_club_jazz": (102, 110, 118, 126),
    "us_swing": (105, 115, 145, 155),
    "bossa_lounge": (88, 100, 112, 118),
    "modal_nocturne": (66, 72, 88, 96),
    "blues_shuffle": (92, 104, 124, 132),
    "lofi_chill": (68, 76, 88, 92),
    "latin_jazz": (96, 106, 122, 130),
    "soul_jazz": (92, 100, 120, 128),
}

# 默认 swing（bossa 0 / modal 0 / blues 0.66 / lofi 0 / latin 0 / soul 0.15）
STYLE_SWING = {
    "jp_club_jazz": 0.0,
    "us_swing": 0.66,
    "bossa_lounge": 0.0,
    "modal_nocturne": 0.0,
    "blues_shuffle": 0.66,
    "lofi_chill": 0.0,
    "latin_jazz": 0.0,
    "soul_jazz": 0.15,
}


def is_known_style(style: str) -> bool:
    """判断 style 是否在八风格注册表内。"""
    return style in ALL_STYLES
