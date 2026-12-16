# -*- coding: utf-8 -*-
"""hero 重构：sticky 大舞台 + 放大模型 + 文字浮动嵌入 + Concept-01 标注。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

def rep(old, new, count=1):
    global s
    assert old in s, "missing: " + old[:90]
    s = s.replace(old, new, count)

# ---------------------------------------------------------------- 1. HTML 结构
i = s.find('  <section class="hero" style="border-top:0">')
j = s.find("</section>", i) + len("</section>")
assert i != -1 and j > i
new_hero = '''  <section class="hero" style="border-top:0">
    <div class="hero-stage">
      <figure class="hero-amp" id="heroAmp">
        <canvas id="heroAmpCanvas" role="img" aria-label="Juke 功放：正面偏高视角的三维产品图"></canvas>
        <img class="hero-amp-poster" src="assets/img/hero-amp-poster.webp" alt="" aria-hidden="true">
      </figure>
      <div class="hero-copy">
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
      </div>
    </div>
  </section>'''
s = s[:i] + new_hero + s[j:]

# ---------------------------------------------------------------- 2. CSS：hero 舞台
rep("""  /* ---------- hero ---------- */
  .hero{padding:400px 0 122px;position:relative;overflow:hidden}
  .hero::before{content:"";position:absolute;inset:-20% -10% auto auto;width:860px;height:860px;background:radial-gradient(circle,var(--accent-soft),transparent 62%);pointer-events:none}
  .hero-grid{display:block;position:relative;z-index:3}""",
"""  /* ---------- hero ---------- */
  .hero{position:relative;height:210vh;padding:0}
  .hero-stage{position:sticky;top:76px;height:calc(100vh - 76px);min-height:600px;overflow:hidden}
  .hero-stage::before{content:"";position:absolute;inset:-20% -10% auto auto;width:860px;height:860px;background:radial-gradient(circle,var(--accent-soft),transparent 62%);pointer-events:none;z-index:0}""")

rep(".hero .lede{margin-top:32px;font-size:16px;line-height:2;color:var(--muted);max-width:33em}",
    ".hero .lede{margin-top:20px;font-size:16px;line-height:1.9;color:var(--muted);max-width:32em}")
rep(".hero-actions{margin-top:44px;display:flex;gap:16px;flex-wrap:wrap}",
    ".hero-actions{margin-top:26px;display:flex;gap:16px;flex-wrap:wrap}")
rep(".hero-meta{margin-top:34px;display:flex;gap:34px;font-size:14px;color:var(--dim);flex-wrap:wrap}",
    ".hero-meta{margin-top:24px;display:flex;gap:34px;font-size:14px;color:var(--dim);flex-wrap:wrap}")

# 浮动嵌入的文案 + 标注
rep("  .hero-meta b{color:var(--muted);font-weight:500}\n",
    """  .hero-meta b{color:var(--muted);font-weight:500}
  /* 文案浮在模型之上；--hp 为滚动进度（0..1，由 JS 写入 hero） */
  .hero-copy{position:absolute;left:56px;bottom:34px;z-index:4;width:min(560px,46vw);
    opacity:clamp(0,calc(1 - (var(--hp,0) - .55) * 2.4),1)}
  .hero-copy::before{content:"";position:absolute;left:-56px;right:-140px;top:-46px;bottom:-34px;z-index:0;pointer-events:none;
    background:radial-gradient(120% 115% at 0% 100%,var(--bg) 0%,color-mix(in srgb,var(--bg) 72%,transparent) 42%,transparent 72%)}
  .hero-copy>*{position:relative;z-index:1}
  .hero-amp-label{position:absolute;right:56px;bottom:44px;z-index:4;display:flex;flex-direction:column;align-items:flex-end;gap:6px;text-align:right}
  .hero-amp-label .k{font-family:var(--mono);font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:var(--dim)}
  .hero-amp-label .t{font-size:16px;color:var(--text);letter-spacing:.02em}
""")

# ---------------------------------------------------------------- 3. CSS：3D 模型块
rep("""  /* ===================== Hero 3D 功放 ===================== */
  .hero{position:relative;overflow:hidden}
  /* 居中：left 50% + 横向居中；top = 横幅(::after) 两行文字的中线（top 26px + 1.04 × 字号） */
  .hero-amp{
    position:absolute;left:50%;z-index:2;margin:0;pointer-events:none;
    top:calc(26px + 1.04 * clamp(40px,13.4vw,232px));
    transform:translate(-50%,-50%);
    width:min(840px,74vw);
  }
  .hero-amp canvas{display:block;width:100%;height:auto;aspect-ratio:16/6.4}
  .hero-amp-poster{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;transition:opacity .6s ease}
  .hero-amp.live .hero-amp-poster{opacity:0}
  @media(max-width:680px){
    .hero-amp{top:calc(20px + 1.04 * 13.4vw);width:94vw}
    .hero-amp canvas{aspect-ratio:16/7}
  }""",
"""  /* ===================== Hero 3D 功放 ===================== */
  .hero-amp{position:absolute;left:50%;top:41%;z-index:2;margin:0;pointer-events:none;
    transform:translate(-50%,-50%);width:min(1320px,94vw)}
  .hero-amp canvas{display:block;width:100%;height:auto;aspect-ratio:16/6.4}
  .hero-amp-poster{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;transition:opacity .6s ease}
  .hero-amp.live .hero-amp-poster{opacity:0}""")

# 横幅从 .hero::after 移到 .hero-stage::after
rep("""  .hero::after{
    /* 两行，避免单行溢出太多只露出两个词；\\A 在 white-space:pre 下换行 */
    content:"INDOOR AMBIENT\\A JAZZ ENGINE";
    /* 上移到导航后方（导航是毛玻璃，横幅透过它仍然成立），不压标题与图标 */
    position:absolute;left:50%;top:26px;transform:translateX(-50%);z-index:0;""",
"""  .hero-stage::after{
    /* 两行，避免单行溢出太多只露出两个词；\\A 在 white-space:pre 下换行 */
    content:"INDOOR AMBIENT\\A JAZZ ENGINE";
    position:absolute;left:50%;top:26px;transform:translateX(-50%);z-index:0;""")
rep("""  @media(max-width:680px){
    .hero::after{top:20px;opacity:.034}
  }""", """  @media(max-width:680px){
    .hero-stage::after{top:20px;opacity:.034}
  }""")

# ---------------------------------------------------------------- 4. 响应式
rep("""    .hero-grid,.concept,.hw{grid-template-columns:1fr;gap:56px}""",
    """    .concept,.hw{grid-template-columns:1fr;gap:56px}
    .hero-copy{width:min(520px,60vw)}""")

rep("""    .wrap,.nav-inner{padding:0 22px}
    .hero{padding:150px 0 64px}
    .hero h1{font-size:42px}""",
"""    .wrap,.nav-inner{padding:0 22px}
    /* 小屏退回普通文档流：模型在横幅处，文案在下面 */
    .hero{height:auto;padding:150px 0 64px}
    .hero-stage{position:static;height:auto;min-height:0;overflow:visible}
    .hero-amp{position:absolute;top:calc(20px + 1.04 * 13.4vw);width:94vw}
    .hero-amp canvas{aspect-ratio:16/7}
    .hero-copy{position:static;width:auto;opacity:1}
    .hero-copy::before{display:none}
    .hero-amp-label{position:static;margin:28px 0 0;align-items:flex-end}
    .hero h1{font-size:42px}""")

p.write_text(s, encoding="utf-8")
print("hero restructured: sticky stage, larger model, floating copy, concept label")
