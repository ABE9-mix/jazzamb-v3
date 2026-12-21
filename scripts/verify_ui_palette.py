# -*- coding: utf-8 -*-
"""JazzAmbient UI 配色方案验收 ——「舞台夜色」对比度 / 令牌完整性。

依据 docs/UI_REDESIGN_SPEC.md 第 0-1 节：
  · 背景采样自 docs/index.html .stage-bg（L179-181）的三层 gradient；
  · dark（:root）与 light（[data-theme="light"]）两套主题都要定义全部角色；
  · 下列 8 组 pair 的 WCAG 2.x 对比度：正文 ≥ 4.5，primary/surface（大字）≥ 3。

跑法（项目根目录）::

    python scripts\\verify_ui_palette.py

退出码 0 = 全 PASS，1 = 有 FAIL。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKENS_CSS = ROOT / "web" / "templates" / "tokens.css"
DEMO_TOKENS_CSS = ROOT / "docs" / "demo" / "tokens.css"
DOCS_INDEX = ROOT / "docs" / "index.html"

# 两套主题都必须定义的全部配色角色（--md- 前缀省略）。
REQUIRED_ROLES = (
    "backdrop",
    "backdrop-soft",
    "glow-amber",
    "glow-amber-soft",
    "glow-cool",
    "surface",
    "surface-container-lowest",
    "surface-container-low",
    "surface-container",
    "surface-container-high",
    "surface-container-highest",
    "on-surface",
    "on-surface-variant",
    "outline",
    "outline-variant",
    "primary",
    "primary-bright",
    "on-primary",
    "primary-container",
    "on-primary-container",
    "primary-container-high",
    "secondary-container",
    "on-secondary-container",
    "error",
    "on-error",
    "rim",
    "rim-strong",
    "state-hover",
    "state-focus",
    "state-press",
    "scrim",
)

# 改版前 tokens.css 就有的 23 个颜色角色：一个都不能删（只许改值、加新名）。
LEGACY_ROLES = (
    "surface",
    "surface-container-lowest",
    "surface-container-low",
    "surface-container",
    "surface-container-high",
    "surface-container-highest",
    "on-surface",
    "on-surface-variant",
    "outline",
    "outline-variant",
    "primary",
    "on-primary",
    "primary-container",
    "on-primary-container",
    "secondary-container",
    "on-secondary-container",
    "error",
    "rim",
    "rim-strong",
    "state-hover",
    "state-focus",
    "state-press",
    "scrim",
)

# (role 名称, 前景 token, 背景 token, 最低要求)。prompt 指定的 8 组。
CONTRAST_PAIRS = (
    ("正文 · on-surface / surface", "on-surface", "surface", 4.5),
    ("正文 · on-surface / surface-container", "on-surface", "surface-container", 4.5),
    ("正文 · on-surface-variant / surface", "on-surface-variant", "surface", 4.5),
    ("正文 · on-surface-variant / surface-container", "on-surface-variant", "surface-container", 4.5),
    ("正文 · on-surface / surface-container-high", "on-surface", "surface-container-high", 4.5),
    ("主色 · on-primary / primary", "on-primary", "primary", 4.5),
    ("主色 · on-primary-container / primary-container", "on-primary-container", "primary-container", 4.5),
    ("主色大字 · primary / surface", "primary", "surface", 3.0),
)

THEMES = ("dark", "light")


# ---------------------------------------------------------------------------
# CSS 解析（只用到声明块和自定义属性，够用的小解析器）
# ---------------------------------------------------------------------------
def _strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _iter_blocks(text: str):
    """粗切 CSS 块：返回 (selector, body)。本项目 tokens.css 没有嵌套块。"""
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        yield " ".join(m.group(1).split()), m.group(2)


def _parse_decls(body: str) -> dict:
    decls = {}
    for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;]+)", body):
        decls[m.group(1).strip()] = m.group(2).strip()
    return decls


def parse_themes(css_text: str):
    """取出 dark（:root）与 light（[data-theme='light']）两套 --md-* 变量。"""
    css_text = _strip_comments(css_text)
    dark, light = None, None
    for selector, body in _iter_blocks(css_text):
        d = _parse_decls(body)
        if "--md-surface" not in d:
            continue
        if "data-theme" in selector:
            light = d
        elif selector == ":root":
            dark = d
    if dark is None or light is None:
        raise AssertionError("找不到完整的 dark(:root) / light([data-theme='light']) 变量块")
    return dark, light


# ---------------------------------------------------------------------------
# 颜色：var 解析、color-mix、相对亮度、对比度
# ---------------------------------------------------------------------------
_VAR_RE = re.compile(r"var\(\s*(--[\w-]+)\s*\)")


def resolve_value(value: str, table: dict) -> str:
    """内联 var(--x)（最多 10 层，防环）。"""
    cur = value
    for _ in range(10):
        m = _VAR_RE.search(cur)
        if not m:
            return cur
        name = m.group(1)
        if name not in table:
            raise KeyError("未定义变量: " + name)
        cur = cur[: m.start()] + table[name] + cur[m.end() :]
    raise ValueError("var() 嵌套过深: " + value)


def _split_top(text: str, sep: str = ","):
    """按顶层逗号/空白切（括号里的逗号不切）。"""
    out, buf, depth = [], [], 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == sep and depth == 0:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf).strip())
    return out


def parse_color(text: str):
    """把 CSS 颜色字符串解析成 (r,g,b)。支持 #hex / rgb() / rgba() / color-mix(in srgb,...)。"""
    s = text.strip()
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 4:
            h = "".join(c * 2 for c in h[:3])
        if len(h) != 6:
            raise ValueError("不支持的颜色: " + text)
        return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))

    low = s.lower()
    if low.startswith("rgba(") or low.startswith("rgb("):
        inner = s[s.index("(") + 1 : s.rindex(")")]
        parts = [p.strip() for p in inner.split(",")]
        return tuple(int(round(float(p.rstrip("%")))) for p in parts[:3])
    if low.startswith("color-mix("):
        inner = s[s.index("(") + 1 : s.rindex(")")]
        parts = _split_top(inner)
        # parts[0] == 'in srgb'
        weighted = []
        for p in parts[1:]:
            m = re.match(r"(.+?)\s+([0-9.]+)%\s*$", p)
            if not m:
                raise ValueError("color-mix 参数无法解析: " + p)
            col = parse_color(m.group(1))
            weighted.append((col, float(m.group(2)) / 100.0))
        total = sum(w for _, w in weighted)
        if total <= 0:
            raise ValueError("color-mix 权重为 0")
        return tuple(
            int(round(sum(c[i] * w for c, w in weighted) / total)) for i in range(3)
        )
    raise ValueError("不支持的颜色写法: " + text)


def rel_luminance(rgb) -> float:
    """WCAG 2.x 相对亮度。"""
    def ch(v: int) -> float:
        x = v / 255.0
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(fg, bg) -> float:
    a, b = rel_luminance(fg), rel_luminance(bg)
    hi, lo = (a, b) if a >= b else (b, a)
    return (hi + 0.05) / (lo + 0.05)


def to_hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(rgb)


def norm_css(value: str) -> str:
    """比较 CSS 值时去掉全部空白、转小写（逗号换行无所谓）。"""
    return re.sub(r"\s+", "", value).lower()


# ---------------------------------------------------------------------------
# 断言 + 打印
# ---------------------------------------------------------------------------
FAILURES = []


def check(ok: bool, label: str, detail: str = "") -> bool:
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", label, (" — " + detail) if detail else ""))
    if not ok:
        FAILURES.append(label)
    return ok


def _stage_bg_value() -> str:
    """从 docs/index.html .stage-bg 的 background 声明里取原值。"""
    html = DOCS_INDEX.read_text(encoding="utf-8")
    m = re.search(r"\.stage-bg\s*\{([^}]*)\}", html, flags=re.S)
    if not m:
        raise AssertionError("docs/index.html 找不到 .stage-bg 块")
    mm = re.search(r"background\s*:\s*(.*?);", m.group(1), flags=re.S)
    if not mm:
        raise AssertionError(".stage-bg 里找不到 background 声明")
    return mm.group(1).strip()


def main() -> int:
    print("=" * 78)
    print("JazzAmbient UI 配色方案验收 · 舞台夜色")
    print("=" * 78)

    # 1) 两份 tokens.css 必须逐字节一致
    b1 = TOKENS_CSS.read_bytes()
    b2 = DEMO_TOKENS_CSS.read_bytes()
    check(b1 == b2, "web/templates/tokens.css 与 docs/demo/tokens.css 逐字节一致", "%d bytes" % len(b1))

    css = TOKENS_CSS.read_text(encoding="utf-8")
    dark, light = parse_themes(css)

    # 2) 两套主题都定义全部角色
    print("\n[1] 角色完整性（dark + light）")
    for theme_name, table in (("dark", dark), ("light", light)):
        missing = [r for r in REQUIRED_ROLES if ("--md-" + r) not in table]
        check(not missing, "%s 定义全部 %d 个配色角色" % (theme_name, len(REQUIRED_ROLES)),
              "缺: %s" % missing if missing else "31/31")
    check(len(REQUIRED_ROLES) == 31, "REQUIRED_ROLES 清单 31 个")
    check(set(LEGACY_ROLES) <= set(REQUIRED_ROLES), "原有 23 个 --md-* 颜色角色名一个没删", "%d/23" % len(LEGACY_ROLES))

    # 3) --md-backdrop 三层原文 + 三个色停 + glow
    print("\n[2] --md-backdrop / 采样源断言")
    src = _stage_bg_value()
    bd = resolve_value(dark["--md-backdrop"], dark)
    check("--md-backdrop" in dark, "--md-backdrop 存在（dark）")
    check(norm_css(bd) == norm_css(src), "--md-backdrop 与 docs/index.html .stage-bg 的 background 原值逐值一致")
    low_bd = norm_css(bd)
    check(low_bd.count("radial-gradient(") == 2 and low_bd.count("linear-gradient(") == 1,
          "--md-backdrop 含 3 层 gradient（2 radial + 1 linear）")
    check(all(h in low_bd for h in ("#080b0f", "#0b0e12", "#07090d")),
          "--md-backdrop 含 #080B0F / #0B0E12 / #07090D")
    check("--md-backdrop" in light and "gradient(" in light["--md-backdrop"].lower(),
          "--md-backdrop 也有 light 对应值（三层暖纸渐变）")
    check(norm_css(dark.get("--md-glow-amber", "")) == norm_css("rgba(232,163,61,.14)"),
          "--md-glow-amber == rgba(232,163,61,.14)")
    check(norm_css(dark.get("--md-glow-cool", "")) == norm_css("rgba(168,180,196,.07)"),
          "--md-glow-cool == rgba(168,180,196,.07)")
    check(norm_css(dark.get("--md-primary-bright", "")) == "#f2b65c", "--md-primary-bright == #F2B65C")
    check(norm_css(dark.get("--md-surface", "")) == "#0b0e12", "--md-surface 对齐 #0B0E12")
    check(norm_css(dark.get("--md-surface-container-lowest", "")) == "#07090d",
          "--md-surface-container-lowest 对齐 #07090D")
    check(norm_css(dark.get("--md-primary", "")) == "#e8a33d", "--md-primary 保留 #E8A33D")

    # 4) 对比度表
    print("\n[3] 对比度表（WCAG 2.x，sRGB 相对亮度）")
    header = "%-5s %-46s %-9s %-9s %8s %6s  %s" % ("theme", "role", "fg", "bg", "ratio", "min", "判定")
    print(header)
    print("-" * len(header))
    all_rows = []
    for theme_name, table in (("dark", dark), ("light", light)):
        for label, fg_name, bg_name, minimum in CONTRAST_PAIRS:
            fg_raw = resolve_value(table["--md-" + fg_name], table)
            bg_raw = resolve_value(table["--md-" + bg_name], table)
            fg, bg = parse_color(fg_raw), parse_color(bg_raw)
            ratio = contrast_ratio(fg, bg)
            ok = ratio >= minimum
            verdict = "PASS" if ok else "FAIL"
            print("%-5s %-46s %-9s %-9s %8.2f %6.1f  %s" % (
                theme_name, label, to_hex(fg), to_hex(bg), ratio, minimum, verdict))
            if not ok:
                FAILURES.append("%s %s %.2f < %.1f" % (theme_name, label, ratio, minimum))
            all_rows.append((ratio, theme_name, label, minimum))

    print("\n[4] 最差 5 对（按对比度升序，全部 %d 对）" % len(all_rows))
    for i, (ratio, theme_name, label, minimum) in enumerate(sorted(all_rows)[:5], 1):
        print("  %d. [%s] %s — %.2f:1（阈值 %.1f）" % (i, theme_name, label, ratio, minimum))

    print("\n" + "=" * 78)
    if FAILURES:
        print("FAIL：%d 项未通过" % len(FAILURES))
        for f in FAILURES:
            print("  - " + f)
        return 1
    print("PASS：全部断言通过（%d 对对比度 × 2 主题）" % len(CONTRAST_PAIRS))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    raise SystemExit(main())
