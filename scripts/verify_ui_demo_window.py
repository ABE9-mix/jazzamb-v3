#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""静态断言 docs/index.html 的「偏宽矩形演示窗口」改到位（docs/UI_REDESIGN_SPEC.md §3）。

不做浏览器启动：只读 docs/index.html 的源文件断言（等价于在页面里 eval：
document.querySelector('.demo-viewport').getBoundingClientRect() 的 w/h ≈ 2.4；
demoFrame.style.transform 的 scale == w / 1600）。

用法：python scripts/verify_ui_demo_window.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "docs" / "index.html"
DEMO = ROOT / "docs" / "demo" / "index.html"


def _num(pattern: str, text: str, flags: int = 0) -> float:
    m = re.search(pattern, text, flags)
    if not m:
        raise AssertionError(f"找不到: {pattern!r}")
    return float(m.group(1))


def main() -> int:
    html = INDEX.read_text(encoding="utf-8")
    demo = DEMO.read_text(encoding="utf-8")
    checks: list[tuple[str, bool]] = []

    def check(name: str, ok: bool) -> None:
        checks.append((name, bool(ok)))

    # 1) .demo-viewport 的 aspect-ratio 16 / 10 → 12 / 5
    m_ar = re.search(r"\.demo-viewport\{[^}]*aspect-ratio:\s*([\d.]+)\s*/\s*([\d.]+)", html)
    check(".demo-viewport aspect-ratio:12 / 5", m_ar is not None)
    if m_ar:
        check(".demo-viewport w/h 数值 = 2.4", abs(float(m_ar.group(1)) / float(m_ar.group(2)) - 2.4) < 1e-9)
    check("旧 16 / 10 已不存在", "aspect-ratio:16 / 10" not in html)

    # 2) .demo-viewport iframe 的基准尺寸 1280×800 → 1600×667
    m_if = re.search(r"\.demo-viewport iframe\{([^}]*)\}", html)
    if not m_if:
        raise AssertionError("找不到 .demo-viewport iframe 规则")
    block = m_if.group(1)
    check("iframe CSS width:1600px", "width:1600px" in block)
    check("iframe CSS height:667px", "height:667px" in block)
    check("iframe CSS 旧 1280px 已无", "1280" not in block)

    # 3) .scene-listen .demo-window 的 1.6 系数 → 2.4
    m_width = re.search(r"\.scene-listen \.demo-window\{[^}]*width:min\([^;]*\* 2\.4\)", html)
    check(".scene-listen .demo-window 宽度算式 * 2.4", m_width is not None)
    check("旧 * 1.6 系数已无", "100svh - 190px) * 1.6" not in html)

    # 4) iframe 标签 width/height 属性 1600×667
    m_tag = re.search(r"<iframe\b[^>]*\bid=\"demoFrame\"[^>]*>", html)
    if not m_tag:
        raise AssertionError("找不到 #demoFrame iframe 标签")
    tag = m_tag.group(0)
    check('iframe 标签 width="1600"', 'width="1600"' in tag)
    check('iframe 标签 height="667"', 'height="667"' in tag)
    check("iframe 标签旧 1280×800 已无", "1280" not in tag and "800" not in tag)

    # 5) fitDemo() 用 iframe 的 width 属性算 scale（不再硬编码 /1280）
    check("fitDemo 读 getAttribute(\"width\")", 'getAttribute("width")' in html or "getAttribute('width')" in html)
    check("fitDemo 有 fw 默认 1600", "|| 1600" in html)
    check("fitDemo scale 用 w / fw", '"scale(" + (w / fw) + ")"' in html)
    check("fitDemo 旧 / 1280 已无", "w / 1280" not in html)

    # 6) 全文件无 1280×800 的 demo 尺寸残留（含 media query）
    leftover = [i + 1 for i, line in enumerate(html.splitlines()) if "1280" in line or "height:800px" in line or 'height="800"' in line]
    check("全文档无 1280×800 残留", not leftover)

    # 7) 1600×667 = 2.4:1 → 新 player 的宽屏断点应命中（wide/ultrawide 规则在 demo 内可查）
    ratio = 1600 / 667
    check("1600x667 的比例≈2.4（误差<0.01）", abs(ratio - 2.4) < 0.01)
    check("玩家 wide 断点（min-aspect-ratio: 8/5 + min-width:1366）在 demo 中",
          "min-aspect-ratio: 8/5" in demo and "min-width: 1366px" in demo)
    check("玩家 ultrawide 断点（min-aspect-ratio: 21/9）在 demo 中", "min-aspect-ratio: 21/9" in demo)
    check("1600x667 命中 ultrawide（2.4 >= 21/9）", ratio >= 21 / 9)

    failed = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(("PASS " if ok else "FAIL ") + name)
    if failed:
        print(f"verify_ui_demo_window: {len(failed)} FAILED")
        return 1
    print(f"verify_ui_demo_window: {len(checks)} checks passed")
    print("demo viewport w/h ≈ 2.4; demoFrame scale = w / 1600")
    return 0


if __name__ == "__main__":
    sys.exit(main())
