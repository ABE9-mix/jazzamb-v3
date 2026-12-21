# -*- coding: utf-8 -*-
"""03 demo 贴屏幕左下角放大；02 拆成文本卡 + 三张独立卡片纵排并精简文本。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ================================================================ 02 HTML
i = s.find('<section class="scene scene-idea" id="idea"')
j = s.find('<section class="scene scene-listen" id="listen"')
assert i != -1 and j > i
new_idea = '''<section class="scene scene-idea" id="idea" data-panel="idea" aria-labelledby="ideaTitle" aria-hidden="true">
      <div class="shell scene-shell">
        <div class="why-stack">
          <article class="why-card" id="whyCard">
            <p class="eyebrow">
              <span class="eyebrow-badge">02</span><span class="eyebrow-sep" aria-hidden="true">/</span><span>Why jazz</span>
            </p>
            <h2 id="ideaTitle"><span class="hl">爵士的自由度</span><span class="hl">不同于氛围电子或歌单</span></h2>
            <p class="why-body">爵士不是审美偏好，是工程判断：结构带着呼吸，规则写成护栏，护栏之内是即兴空间。</p>
          </article>
          <ol class="pillar-list" aria-label="Why jazz 的三点">
            <li class="pillar">
              <span class="pillar-num">01</span>
              <div>
                <h3>呼吸感</h3>
                <p>曲式有起手、稳态、发挥、收束；鼓和贝斯可以退下去。</p>
              </div>
            </li>
            <li class="pillar">
              <span class="pillar-num">02</span>
              <div>
                <h3>直接规则定义</h3>
                <p>ii–V–I、swing 的 2/3 拍、walking bass、3/7/9/13 的声部分工，都能写成护栏。</p>
              </div>
            </li>
            <li class="pillar">
              <span class="pillar-num">03</span>
              <div>
                <h3>充足自由发挥空间</h3>
                <p>同一组和弦有无数旋律可能，同一个动机可以变奏、拆解、呼应。</p>
              </div>
            </li>
          </ol>
        </div>
      </div>
    </section>

    
'''
s = s[:i] + new_idea + s[j:]

# ================================================================ 03 HTML：demo 移出 shell，贴 scene 左下角
k = s.find('<section class="scene scene-listen" id="listen"')
l = s.find('</section>', k) + len('</section>')
assert k != -1 and l > k
new_listen = '''<section class="scene scene-listen" id="listen" data-panel="listen" aria-labelledby="listenTitle" aria-hidden="true">
      <div class="shell scene-shell">
        <div class="listen-grid">
          <div class="listen-head">
            <p class="eyebrow">
              <span class="eyebrow-badge">03</span><span>试听</span><span class="eyebrow-sep" aria-hidden="true">/</span><span class="eyebrow-chip">Live Demo</span>
            </p>
            <h2 id="listenTitle"><span class="m-break">听见它</span><span class="m-break">此刻的即兴</span></h2>
          </div>
        </div>
      </div>

      <div class="demo-window" id="demoWindow">
        <div class="demo-bar">
          <span class="demo-bar-title">Juke <span class="demo-bar-sub">/ 交互演示</span></span>
          <span class="demo-bar-live"><i aria-hidden="true"></i>LIVE</span>
        </div>
        <div class="demo-viewport" id="demoViewport">
          <iframe id="demoFrame" src="demo/index.html?screen=now&amp;theme=dark" title="Juke 软件界面交互演示" width="1280" height="800" allow="autoplay"></iframe>
        </div>
      </div>
    </section>'''
s = s[:k] + new_listen + s[l:]

# ================================================================ CSS：追加覆盖
css_add = '''
/* ---------- 02 理念：文本卡 + 三张独立卡片纵排（排开、减文本） ---------- */
.scene-idea .why-stack{
  position:absolute;left:var(--pad);top:50%;transform:translateY(-50%);
  width:min(560px,calc(100% - var(--pad) * 2));
  display:flex;flex-direction:column;gap:12px;
}
.scene-idea .why-card{
  position:static;left:auto;top:auto;transform:none;width:auto;
  padding:22px 26px 24px;border-radius:var(--shape-2xl);
  background:rgba(21,26,33,.95);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);
  box-shadow:var(--elev-3);
}
.scene-idea .why-card .eyebrow{margin-bottom:var(--sp-3)}
.scene-idea .why-card h2{margin-bottom:var(--sp-3);line-height:1.16}
.scene-idea .why-body{font-size:var(--fs-16);line-height:1.6;font-weight:300;color:var(--md-on-surface-variant);max-width:30em}
.scene-idea .pillar-list{display:flex;flex-direction:column;gap:12px;margin:0;padding:0;list-style:none}
.scene-idea .pillar{
  display:grid;grid-template-columns:30px minmax(0,1fr);column-gap:12px;align-items:start;
  padding:15px 22px 16px;border-radius:var(--shape-lg);
  background:rgba(21,26,33,.92);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);
  box-shadow:var(--elev-1);
}
.scene-idea .pillar .pillar-num{margin-top:2px}
.scene-idea .pillar h3{font-size:var(--fs-16);line-height:1.4;font-weight:600;margin-bottom:2px}
.scene-idea .pillar p{font-size:var(--fs-14);line-height:1.6;font-weight:300;color:var(--md-on-surface-variant)}

/* ---------- 03 试听：demo 窗贴屏幕左下角（突破 shell 宽度），放大 ---------- */
.scene-listen .demo-window{
  position:absolute;left:0;bottom:0;z-index:2;
  width:min(760px,62vw);max-width:none;margin:0;
  border-radius:0 var(--shape-xl) 0 0;
  box-shadow:0 -14px 54px -22px rgba(0,0,0,.7),var(--elev-3);
}
@media (max-width:1080px){
  .scene-listen .demo-window{width:min(620px,66vw)}
}
@media (max-width:680px){
  .scene-idea .why-stack{
    left:0;right:0;top:auto;bottom:0;transform:none;width:auto;
    max-height:calc(100svh - 72px);overflow-y:auto;
    padding:20px var(--pad) calc(20px + env(safe-area-inset-bottom,0px));
    gap:10px;border-radius:28px 28px 0 0;background:rgba(21,26,33,.95);
    -webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);
  }
  .scene-idea .why-card{padding:0;background:transparent;box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none;border-radius:0;max-height:none;overflow:visible}
  .scene-idea .pillar{padding:12px 14px;background:var(--md-surface-container-high);box-shadow:none;-webkit-backdrop-filter:none;backdrop-filter:none}
  .scene-listen .demo-window{
    position:relative;left:auto;bottom:auto;margin:var(--sp-4) var(--pad) 0;width:auto;max-width:none;
    border-radius:var(--shape-xl);box-shadow:var(--elev-3);
  }
}
'''
idx = s.rfind("</style>")
assert idx != -1
s = s[:idx] + css_add + s[idx:]

p.write_text(s, encoding="utf-8")
print("02 restructured; 03 demo docked bottom-left")
