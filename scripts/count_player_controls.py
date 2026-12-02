# -*- coding: utf-8 -*-
"""统计 player.html 每个屏幕的「可交互控件单元」数量。

计数口径（与 M3 精简原则一致）：
- button / input / select / [role=switch] / [role=radiogroup] 各算 1；
- 带 data-composite 属性的复合控件（气氛选择器、钢琴、鼓垫）整体算 1，
  其内部按键不再逐个计入（乐器键盘属于同一个输入面）；
- 隐藏屏幕各自独立统计。

用法：python scripts/count_player_controls.py
"""
from __future__ import annotations

import sys
from collections import OrderedDict
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAYER = ROOT / "web" / "templates" / "player.html"
CONTROL_TAGS = {"button", "input", "select"}
CONTROL_ROLES = {"switch", "radiogroup"}


class Counter(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict] = []
        self.screens: "OrderedDict[str, int]" = OrderedDict()
        self.current_screen: str | None = None
        self.screen_depth = 0
        self.composite_depth = 0

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        screen = attr.get("data-screen")
        if screen and self.current_screen is None:
            self.current_screen = screen
            self.screen_depth = len(self.stack)
            self.screens.setdefault(screen, 0)

        if self.current_screen is not None:
            is_composite = "data-composite" in attr
            role = (attr.get("role") or "").lower()
            if is_composite and self.composite_depth == 0:
                self.screens[self.current_screen] += 1
                self.composite_depth = len(self.stack) + 1
            elif self.composite_depth == 0 and (tag in CONTROL_TAGS or role in CONTROL_ROLES):
                self.screens[self.current_screen] += 1

        if tag not in ("br", "img", "input", "meta", "link", "hr", "source", "path", "circle", "rect", "use"):
            self.stack.append({"tag": tag, "screen": bool(screen), "composite": bool(attr.get("data-composite"))})

    def handle_startendtag(self, tag, attrs):
        # 自闭合标签（SVG path / input 等）不改变容器深度
        self.handle_starttag(tag, attrs)
        if tag not in ("br", "img", "input", "meta", "link", "hr", "source", "path", "circle", "rect", "use"):
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if not self.stack:
            return
        # 找到最近的同名标签；找不到说明是自闭合标签的结束回调，直接忽略
        index = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                index = i
                break
        if index is None:
            return
        del self.stack[index:]
        if self.current_screen is not None and len(self.stack) <= self.screen_depth:
            self.current_screen = None
            self.screen_depth = 0
        if self.composite_depth and len(self.stack) < self.composite_depth:
            self.composite_depth = 0

    def close(self):
        super().close()


def main() -> int:
    parser = Counter()
    parser.feed(PLAYER.read_text(encoding="utf-8"))
    parser.close()
    failed = False
    print(f"player.html 控件单元统计（{PLAYER}）")
    for screen, count in parser.screens.items():
        ok = count <= 7
        failed = failed or not ok
        print(f"  {screen:<12} {count:>2} 个  {'PASS' if ok else 'FAIL'}")
    print("结论:", "全部 <= 7" if not failed else "存在超过 7 的屏幕")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
