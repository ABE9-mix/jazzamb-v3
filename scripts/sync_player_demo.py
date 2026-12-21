#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 web/templates/player.html 的最新改动同步到 docs/demo/ 静态演示副本。

docs/demo/index.html 不是 player.html 的原文：它是「同构静态演示版」，
在上面 11 类专业演示适配（顶部注释、favicon、jc-m3 脚本、CSS 外链、
@font-face、demoAudio、mock.js、peak_section、message 监听、jc-toast、
window.__jukeDemo）之上，正文结构与 web/templates/player.html 完全一致。

本脚本读新 player.html，逐条套用这些 demo 适配 transform 生成
docs/demo/index.html；同时把 web/templates 下三个 CSS 原样 copy 到 docs/demo
（它们与模板逐字节一致）。

用法：
    python scripts/sync_player_demo.py             # 生成 docs/demo/index.html + 3 个 CSS
    python scripts/sync_player_demo.py --check     # 只查不改，一致时输出 in sync
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAYER = ROOT / "web" / "templates" / "player.html"
DEMO_DIR = ROOT / "docs" / "demo"
DEMO_HTML = DEMO_DIR / "index.html"
CSS_FILES = ("tokens.css", "m3-shell.css", "components.css")

# ---------------------------------------------------------------------------
# demo 独有块（从 12-16 的 demo 原样保留；说明见 docs/UI_REDESIGN_SPEC.md 第 3 节）
# ---------------------------------------------------------------------------

# 1. 顶部注释（放在 <!DOCTYPE html> 与 <html> 之间）
TOP_COMMENT = """<!--
  JazzAmbient 静态演示（由 web/templates/player.html 改造而来，界面与桌面 EXE 一致）
  · 后端 / WebSocket / pywebview / 音频全部由同目录的 mock.js 本地实现
  · 三首预录音频在 audio/，频谱由 Web Audio AnalyserNode 实时分析
  · 预览参数：?screen=now|play|settings|onboarding  ?theme=dark|light  ?accent=brand|stage
               ?track=jp_club_jazz|us_swing|peak_section  ?mood=morning|day|evening|night|empty
-->
"""

# 2. favicon（紧跟 <title> 之后）
FAVICON = """<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Crect width='24' height='24' rx='6' fill='%23E8A33D'/%3E%3Cpath d='M9 18V5l10-2v13' fill='none' stroke='%23241703' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3Ccircle cx='6.5' cy='18' r='2.5' fill='%23241703'/%3E%3Ccircle cx='16.5' cy='16' r='2.5' fill='%23241703'/%3E%3C/svg%3E">
"""

# 3+4. demo 的 jc-m3.js 是本地 defer 脚本，三个 CSS 是外链 <link>（不是 {% include %}）
DEMO_HEAD = """<script src="jc-m3.js" defer></script>
<link rel="stylesheet" href="tokens.css">
<link rel="stylesheet" href="components.css">
<link rel="stylesheet" href="m3-shell.css">
"""

# 5. <style> 末尾追加的 @font-face 块（fonts/ 目录本地字体）
FONT_FACE_BLOCK = """<style>
  @font-face{font-family:"MiSans";src:url("fonts/MiSans-Light.woff2") format("woff2");font-weight:300;font-style:normal;font-display:swap}
  @font-face{font-family:"MiSans";src:url("fonts/MiSans-Medium.woff2") format("woff2");font-weight:500;font-style:normal;font-display:swap}
  @font-face{font-family:"MiSans";src:url("fonts/MiSans-Demibold.woff2") format("woff2");font-weight:600;font-style:normal;font-display:swap}
</style>
"""

# 6. 预录音频元素（mock.js 换源 / 起停 / 频谱分析）
DEMO_AUDIO = """<!-- 预录音频（mock.js 负责换源 / 起停 / 频谱分析） -->
<audio id="demoAudio" preload="auto"></audio>

"""

# 8. 嵌入发布页时跟随父页面切深浅色
THEME_MESSAGE_LISTENER = """  /* 嵌入发布页时，跟随父页面的深浅色切换 */
  window.addEventListener('message', function (e) {
    const msg = e.data;
    if (!msg || msg.type !== 'juke-theme') return;
    if (msg.theme !== 'light' && msg.theme !== 'dark') return;
    themeMode = msg.theme;
    try { localStorage.setItem(STORE_THEME, themeMode); } catch (err) {}
    applyTheme();
  });

"""

# 9. jc-toast → snack（web 组件事件在 demo 里转成内部 snack）
JC_TOAST_LINE = "    window.addEventListener('jc-toast', (event) => snack(event.detail.message, event.detail.duration));\n"

# 10. 供父页面（介绍页）读取：音量 / 播放 / 气氛 → 驱动右侧功放模型
JUKE_DEMO_GLOBAL = """  /* 供父页面（介绍页）读取：音量 / 播放 / 气氛 → 驱动右侧功放模型 */
  window.__jukeDemo = {
    get volume() { return state.volume; },
    get running() { return state.running; },
    get atmosphere() { return state.atmosphere; }
  };

"""

# 7. STYLE_NAMES 多出来的「高潮段」演示风格
PEAK_SECTION_ENTRY = "    peak_section:'高潮段',\n"


class SyncError(RuntimeError):
    """同步前的锚点校验失败（player.html 结构变了，transform 需要跟着改）。"""


def _replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SyncError(f"{label}: 锚点应恰好出现 1 次，实际 {count} 次: {old[:120]!r}")
    return text.replace(old, new, 1)


def build_demo_html(player_text: str) -> str:
    """读新 player.html → 生成 docs/demo/index.html 的全文（11 类 demo 适配）。"""
    # 统一 LF 处理（源文件是 CRLF；写出时再转回 CRLF）
    text = player_text.replace("\r\n", "\n")

    # 1) 顶部注释
    text = _replace_once(
        text,
        "<!DOCTYPE html>\n<html lang=\"zh-CN\">",
        "<!DOCTYPE html>\n" + TOP_COMMENT + "<html lang=\"zh-CN\">",
        "顶部注释",
    )

    # 2) favicon
    text = _replace_once(
        text,
        "<title>JazzAmbient</title>\n",
        "<title>JazzAmbient</title>\n" + FAVICON,
        "favicon",
    )

    # 3+4) jc-m3 脚本 → defer 本地脚本 + CSS 外链（替换 {% include %} 三行）
    text = _replace_once(
        text,
        '<script type="module" src="/static/m3/jc-m3.js"></script>\n<style>\n',
        DEMO_HEAD + "<style>\n",
        "jc-m3/CSS 外链",
    )
    text = _replace_once(
        text,
        '{% include "tokens.css" %}\n{% include "components.css" %}\n{% include "m3-shell.css" %}\n',
        "",
        "删除 {% include %}",
    )

    # 5) @font-face 块（接在第一个 </style> 之后）
    text = _replace_once(
        text,
        "</style>\n</head>\n<body>\n",
        "</style>\n" + FONT_FACE_BLOCK + "</head>\n<body>\n",
        "@font-face",
    )

    # 6) demoAudio
    text = _replace_once(
        text,
        '</section>\n\n<div class="snackbar" id="snackbar" role="status" aria-live="polite"></div>',
        "</section>\n\n" + DEMO_AUDIO + '<div class="snackbar" id="snackbar" role="status" aria-live="polite"></div>',
        "demoAudio",
    )

    # 6b) mock.js（主 <script> 之前）
    text = _replace_once(
        text,
        "</md-dialog>\n\n<script>\n",
        '</md-dialog>\n\n<script src="mock.js"></script>\n<script>\n',
        "mock.js",
    )

    # 7) STYLE_NAMES 加 peak_section:'高潮段'（8 个 STYLE_NAMES 是 player 新增的）
    anchor = "  const STYLE_NAMES = {\n    jp_club_jazz:'日系俱乐部爵士', us_swing:'美式摇摆',\n"
    text = _replace_once(
        text,
        anchor,
        anchor.replace("\n    jp_club_jazz", "\n" + PEAK_SECTION_ENTRY + "    jp_club_jazz"),
        "STYLE_NAMES peak_section",
    )

    # 8) message 监听（function applyTheme 之前）
    text = _replace_once(
        text,
        "  function applyTheme() {\n",
        THEME_MESSAGE_LISTENER + "  function applyTheme() {\n",
        "juke-theme 监听",
    )

    # 9) jc-toast 监听（syncSettingsUI 一行之前）
    text = _replace_once(
        text,
        "    syncSettingsUI(); bindUI(); bindKeyboard(); initSpectrum(); connectWS();\n",
        JC_TOAST_LINE + "    syncSettingsUI(); bindUI(); bindKeyboard(); initSpectrum(); connectWS();\n",
        "jc-toast 监听",
    )

    # 10) window.__jukeDemo（DOMContentLoaded 判断之前）
    text = _replace_once(
        text,
        "  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);\n",
        JUKE_DEMO_GLOBAL + "  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);\n",
        "window.__jukeDemo",
    )

    return text.replace("\n", "\r\n")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check() -> list[str]:
    """只读校验；返回问题列表（空 = in sync）。"""
    problems: list[str] = []
    player_bytes = PLAYER.read_bytes()
    expected = build_demo_html(player_bytes.decode("utf-8")).encode("utf-8")
    current = DEMO_HTML.read_bytes() if DEMO_HTML.exists() else b""
    if current != expected:
        problems.append(f"docs/demo/index.html 与生成结果不一致 (sha {_sha256(DEMO_HTML) if DEMO_HTML.exists() else '-'} != {hashlib.sha256(expected).hexdigest()})")
    for name in CSS_FILES:
        src, dst = ROOT / "web" / "templates" / name, DEMO_DIR / name
        if not dst.exists() or _sha256(src) != _sha256(dst):
            problems.append(f"docs/demo/{name} 与 web/templates/{name} 不一致")
    return problems


def write() -> None:
    player_text = PLAYER.read_bytes().decode("utf-8")
    out = build_demo_html(player_text)
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    DEMO_HTML.write_bytes(out.encode("utf-8"))
    for name in CSS_FILES:
        (DEMO_DIR / name).write_bytes((ROOT / "web" / "templates" / name).read_bytes())
    print(f"synced docs/demo/index.html ({len(out)} chars)")
    print("copied: " + ", ".join(CSS_FILES))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步 player.html 到 docs/demo 静态演示副本")
    parser.add_argument("--check", action="store_true", help="只校验不修改；一致时输出 in sync")
    args = parser.parse_args(argv)

    try:
        if args.check:
            problems = check()
            if problems:
                for p in problems:
                    print("MISMATCH: " + p)
                return 1
            print("in sync")
            return 0

        write()
        problems = check()
        if problems:
            for p in problems:
                print("MISMATCH: " + p)
            return 1
        print("in sync")
        return 0
    except SyncError as exc:
        print(f"sync_player_demo: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
