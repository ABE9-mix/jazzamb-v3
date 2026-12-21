# -*- coding: utf-8 -*-
"""03 精简（只留标题+窗口）、demo 窗口缩小让出按钮区、02 why-card 收窄让出安全区。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:120]
    s = s.replace(old, new, count)


# ---------- 03 HTML：去掉说明、底部按钮/提示、04 FAB ----------
rep('            <p class="listen-desc">点一下播放。换气氛、弹一段，都在这里。</p>\n', '')

old_foot = '''
          <div class="listen-foot">
            <a class="btn btn--filled" href="demo/index.html" target="_blank" rel="noopener">在新窗口打开完整演示
              <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 17L17 7M9 7h8v8"/></svg>
            </a>
            <span class="listen-hint">实时界面 · 可直接点击与播放</span>
          </div>'''
assert old_foot in s
s = s.replace(old_foot, '', 1)

old_cue = '''
        <a class="next-cue" href="#mechanism" data-goto="mechanism" aria-label="继续向下，查看 04 机制与循环">
          <span class="next-num">04</span>
          机制与循环
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9L12 15L18 9"/></svg>
        </a>
'''
assert old_cue in s
s = s.replace(old_cue, '', 1)

# ---------- CSS：demo 窗口缩小；why-card 收窄 ----------
rep("  width:100%;max-width:620px;margin-top:var(--sp-6);\n  border-radius:var(--shape-xl);overflow:hidden;background:var(--md-surface-container-high);",
    "  width:100%;max-width:500px;margin-top:var(--sp-6);\n  border-radius:var(--shape-xl);overflow:hidden;background:var(--md-surface-container-high);")
rep("  width:min(640px,calc(100% - var(--pad) * 2));",
    "  width:min(560px,calc(100% - var(--pad) * 2));")

p.write_text(s, encoding="utf-8")
print("03 simplified; demo window 500; why-card 560")
