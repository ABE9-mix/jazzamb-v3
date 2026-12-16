# -*- coding: utf-8 -*-
"""Hero 国际主义网格重排 + 试听 demo 放大。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:120]
    s = s.replace(old, new, count)


# ---------------------------------------------------------------- HTML
old_copy = """      <div class="hero-copy">
        <h1>房间里<br>有一支<em>会听的乐队</em></h1>
        <p class="lede">
          Juke 是一台室内氛围音乐源。它不播放歌单，而是根据房间的光线、声音、有没有人，以及你随手弹下的几个音，
          持续生成一整套爵士乐——不重复、可调节、永不打断。
        </p>
        <div class="hero-actions">
          <a class="btn btn-primary" href="#download">下载体验版</a>
          <a class="btn btn-ghost" href="https://github.com/ABE9-mix/jazzamb-v3" target="_blank" rel="noopener">查看源码</a>
        </div>
        <div class="hero-meta">
          <span><b>72</b> 小节完整曲式</span>
          <span><b>5</b> 声部独立通道</span>
          <span><b>150s</b> 内可重新编曲</span>
        </div>
      </div>


      <div class="hero-amp-label">
        <span class="k">Concept-01</span>
        <span class="t">自动合成器功放</span>
      </div>"""
new_copy = """      <div class="hero-grid">
        <h1>房间里<br>有一支<em>会听的乐队</em></h1>
        <p class="lede">
          Juke 是一台室内氛围音乐源。它不播放歌单，而是根据房间的光线、声音、有没有人，以及你随手弹下的几个音，
          持续生成一整套爵士乐——不重复、可调节、永不打断。
        </p>
        <div class="hero-actions">
          <a class="btn btn-primary" href="#download">下载体验版</a>
          <a class="btn btn-ghost" href="https://github.com/ABE9-mix/jazzamb-v3" target="_blank" rel="noopener">查看源码</a>
        </div>
        <div class="hero-meta">
          <span><b>72</b> 小节完整曲式</span>
          <span><b>5</b> 声部独立通道</span>
          <span><b>150s</b> 内可重新编曲</span>
        </div>
        <div class="hero-amp-label">
          <span class="k">Concept-01</span>
          <span class="t">自动合成器功放</span>
        </div>
      </div>"""
rep(old_copy, new_copy)

# ---------------------------------------------------------------- CSS：hero
i = s.find("  /* ---------- hero：大橙块")
j = s.find("  /* ---------- 全局唯一模型画布", i)
assert i != -1 and j > i

new_hero_css = """  /* ---------- hero：大橙块 + 12 列国际主义网格（标题 / 正文 / 操作 / 参数 / 标注 分块） ---------- */
  .hero{position:relative;padding:0;background:var(--hero-bg);color:var(--hero-ink)}
  .hero-stage{position:relative;height:calc(100vh - 76px);min-height:640px;overflow:hidden}

  .hero-grid{position:absolute;left:0;right:0;top:26px;bottom:28px;z-index:4;
    max-width:1240px;margin:0 auto;padding:0 56px;
    display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px;
    grid-template-rows:auto 1fr auto auto;row-gap:16px}

  .hero h1{grid-column:1 / span 9;grid-row:1;
    font-size:clamp(42px,4.53vw,64px);line-height:1.06;letter-spacing:-.03em;font-weight:600;
    color:var(--hero-ink);white-space:nowrap}
  .hero h1 em{font-style:normal;color:inherit}

  .hero .lede{grid-column:1 / span 4;grid-row:3;margin:0;font-size:16px;line-height:1.75;
    color:rgba(26,18,6,.78);max-width:none}

  .hero-actions{grid-column:1 / span 4;grid-row:4;display:flex;gap:12px;flex-wrap:wrap;align-self:end}
  .hero-meta{grid-column:5 / span 5;grid-row:4;margin:0;display:flex;gap:28px;font-size:14px;line-height:1.5;
    color:rgba(26,18,6,.76);align-self:end;flex-wrap:wrap}
  .hero-meta b{color:var(--hero-ink);font-weight:600;font-variant-numeric:tabular-nums}

  .hero-amp-label{grid-column:10 / span 3;grid-row:4;justify-self:end;align-self:end;
    display:flex;flex-direction:column;align-items:flex-end;gap:4px;text-align:right}
  .hero-amp-label .k{font-family:var(--mono);font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:rgba(26,18,6,.8)}
  .hero-amp-label .t{font-size:16px;color:var(--hero-ink);letter-spacing:.02em}

  .btn{display:inline-flex;align-items:center;justify-content:center;gap:10px;height:54px;padding:0 30px;border-radius:999px;font-weight:500;font-size:16px;transition:.18s}
  .btn-primary{background:var(--accent);color:var(--mark-fg)}
  .btn-primary:hover{filter:brightness(1.08);transform:translateY(-1px)}
  .btn-ghost{background:var(--surface-2);color:var(--text)}
  .btn-ghost:hover{background:var(--surface-3)}
  /* 橙底上的按钮：深色主按钮 / 深色半透明次按钮 */
  .hero .btn-primary{background:var(--hero-ink);color:#F6E7CF}
  .hero .btn-primary:hover{filter:brightness(1.18)}
  .hero .btn-ghost{background:rgba(26,18,6,.10);color:var(--hero-ink)}
  .hero .btn-ghost:hover{background:rgba(26,18,6,.18)}

"""
s = s[:i] + new_hero_css + s[j:]

# 试听 demo 放大
rep(".listen-float{width:min(560px,44vw)}", ".listen-float{width:min(720px,54vw)}")

# 响应式：旧 hero-copy 引用替换
rep("    .hero-copy{width:min(460px,46vw)}\n", "")

rep("""    .hero-copy{position:static;width:auto;order:1}
    .hero-copy h1{white-space:normal}""",
"""    .hero-grid{position:static;max-width:none;padding:0 22px;display:flex;flex-direction:column;gap:16px}
    .hero-grid h1{white-space:normal}
    .hero .lede{max-width:none}
    .hero-actions{margin-top:4px}
    .hero-meta{margin-top:2px;gap:18px}
    .hero-amp-label{align-items:flex-start;text-align:left;margin-top:2px}""")

p.write_text(s, encoding="utf-8")
print("hero grid + listen demo enlarged")
