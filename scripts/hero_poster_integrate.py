# -*- coding: utf-8 -*-
"""接入 hero-type 子 agent 的前卫海报排版：新 hero HTML + 追加 CSS + 清理冲突媒体查询。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------------------------------------------------------- 1) 新 hero HTML
i = s.find('<div class="hero-grid">')
j = s.find('  </section>', i)
assert i != -1 and j > i

new_html = '''<div class="hero-grid">

        <div class="hero-top">
          <p class="hero-topline">
            <b>Juke</b><span>室内氛围音乐源</span><span class="en">Indoor Ambient Jazz Engine</span>
          </p>
          <h1>
            <span class="row">房间里</span><span class="row"><span class="thin">有一支</span><mark class="hl">会听的乐队</mark></span>
          </h1>
        </div>

        <div class="hero-amp-label">
          <span class="k">Concept-01</span>
          <span class="t">自动合成器功放</span>
        </div>

        <div class="hero-model-gap" aria-hidden="true"></div>

        <p class="lede">
          <strong class="hook">不播歌单，只读房间。</strong>
          <span class="say">Juke 是一台<b>室内氛围音乐源</b>——<br class="br-pc">听光线、声音、有没有人，也听你随手弹下的几个音，<br class="br-pc">持续生成<b>一整套爵士乐</b>。</span>
          <span class="tag"><b>不重复</b><i>/</i><b>可调节</b><i>/</i><b>永不打断</b></span>
        </p>

        <div class="hero-actions">
          <a class="btn btn-primary" href="#download">下载体验版</a>
          <a class="btn btn-ghost" href="https://github.com/ABE9-mix/jazzamb-v3" target="_blank" rel="noopener">查看源码</a>
        </div>

        <div class="hero-meta">
          <span><b>72</b><i>小节完整曲式</i></span>
          <span><b>5</b><i>声部独立通道</i></span>
          <span><b>150<small>s</small></b><i>内可重新编曲</i></span>
        </div>

      </div>
      <p class="hero-spine" aria-hidden="true">持续生成 · 不重复 · 可调节 · 永不打断</p>
'''
s = s[:i] + new_html + s[j:]

# ---------------------------------------------------------------- 2) 追加 CSS
css = r'''
/* ===== HERO 海报排版补丁（子 agent hero-type 提案） ===== */
.hero{
  --hero-bg:#E8A33D;--hero-ink:#1A1206;--hero-ink-2:#3B2A12;--hero-cream:#F6E7CF;
  position:relative;padding:0;background:var(--hero-bg);color:var(--hero-ink);
}
.hero-stage{position:relative;height:calc(100vh - 76px);min-height:640px;overflow:hidden}

.hero-grid{
  position:absolute;left:0;right:0;top:26px;bottom:28px;z-index:4;
  max-width:1240px;margin:0 auto;padding:0 56px;
  display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:24px;
  grid-template-rows:auto 1fr auto auto;row-gap:0;
}

.hero-top{grid-column:1 / span 10;grid-row:1;min-width:0;display:flex;flex-direction:column;gap:clamp(8px,1.3vh,12px)}
.hero-topline{
  display:flex;align-items:center;flex-wrap:wrap;gap:10px 12px;margin:0;
  font-size:12px;font-weight:600;letter-spacing:.16em;line-height:1.4;
  color:var(--hero-ink-2);white-space:nowrap;
}
.hero-topline b{font-size:13px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:var(--hero-ink)}
.hero-topline b::after{content:"";display:inline-block;vertical-align:middle;width:28px;height:2px;margin-left:12px;background:var(--hero-ink)}
.hero-topline .en{font-family:var(--mono);font-size:10.5px;font-weight:500;letter-spacing:.18em;text-transform:uppercase;color:var(--hero-ink-2)}

.hero h1{
  margin:0;color:var(--hero-ink);white-space:normal;
  font-size:clamp(46px,min(6.1vw,9.8vh),92px);
  line-height:.9;font-weight:800;letter-spacing:-.045em;
  display:flex;flex-direction:column;align-items:flex-start;
}
.hero h1 .row{display:block}
.hero h1 .thin{font-weight:300;letter-spacing:-.03em}
.hero h1 .hl{
  display:inline-block;margin-left:.14em;padding:.02em .13em .07em .09em;
  background:var(--hero-cream);color:var(--hero-ink);
  font-weight:800;letter-spacing:-.04em;
  transform:skewX(-8deg);transform-origin:0 80%;
  box-shadow:.055em .055em 0 var(--hero-ink);
}

.hero-amp-label{
  --lead:clamp(24px,11vh,104px);
  grid-column:10 / span 3;grid-row:1;justify-self:end;align-self:start;
  position:relative;margin-top:30px;
  display:flex;flex-direction:column;align-items:flex-end;gap:8px;text-align:right;
}
.hero-amp-label .k{
  font-family:var(--mono);font-size:11px;font-weight:500;line-height:1;
  letter-spacing:.18em;text-transform:uppercase;
  padding:5px 9px 4px;border-radius:2px;
  background:var(--hero-ink);color:var(--hero-cream);
}
.hero-amp-label .t{font-size:19px;font-weight:600;line-height:1.2;letter-spacing:.06em;color:var(--hero-ink)}
.hero-amp-label::after{
  content:"";position:absolute;right:6px;top:calc(100% + 10px);
  width:1.5px;height:var(--lead);background:var(--hero-ink);
}
.hero-amp-label::before{
  content:"";position:absolute;right:2px;top:calc(100% + 10px + var(--lead) - 6px);
  width:9px;height:9px;border-right:1.5px solid var(--hero-ink);border-bottom:1.5px solid var(--hero-ink);
  transform:rotate(45deg);
}

.hero .lede{
  grid-column:1 / span 6;grid-row:3;margin:0;max-width:none;
  display:flex;flex-direction:column;align-items:flex-start;gap:8px;
  font-size:17px;line-height:1.6;text-align:left;hyphens:none;color:var(--hero-ink);
}
.hero .lede .hook{
  font-size:clamp(28px,3vw,44px);font-weight:800;letter-spacing:-.02em;line-height:1.08;
  color:var(--hero-ink);
}
.hero .lede .say{
  display:block;max-width:32em;
  font-size:17px;font-weight:300;line-height:1.58;letter-spacing:.02em;
  color:var(--hero-ink-2);
}
.hero .lede .say b{font-weight:600;color:var(--hero-ink)}
.hero .lede .tag{
  display:flex;align-items:center;flex-wrap:wrap;gap:.45em;margin-top:2px;
  font-size:15px;font-weight:800;letter-spacing:.09em;line-height:1.3;color:var(--hero-ink);
}
.hero .lede .tag b{font-weight:800}
.hero .lede .tag i{font-style:normal;font-weight:300;color:var(--hero-ink-2)}

.hero-actions{grid-column:1 / span 6;grid-row:4;margin-top:18px;align-self:end;display:flex;flex-wrap:wrap;gap:12px}
.hero .btn{
  display:inline-flex;align-items:center;justify-content:center;gap:9px;
  height:52px;padding:0 26px;border-radius:999px;
  font-size:15px;font-weight:600;letter-spacing:.06em;line-height:1;white-space:nowrap;
  transition:transform .18s ease,background .18s ease,color .18s ease;
}
.hero .btn::after{font-size:1.05em;font-weight:500;line-height:1;transition:transform .18s ease}
.hero .btn-primary{background:var(--hero-ink);color:var(--hero-cream);box-shadow:3px 3px 0 rgba(26,18,6,.22)}
.hero .btn-primary::after{content:"→"}
.hero .btn-primary:hover,.hero .btn-primary:focus-visible{background:#2B1D08;color:var(--hero-cream);transform:translateY(-1px)}
.hero .btn-primary:hover::after{transform:translateX(3px)}
.hero .btn-ghost{background:transparent;color:var(--hero-ink);box-shadow:inset 0 0 0 1.5px var(--hero-ink)}
.hero .btn-ghost::after{content:"↗"}
.hero .btn-ghost:hover,.hero .btn-ghost:focus-visible{background:rgba(26,18,6,.1);color:var(--hero-ink)}
.hero .btn:focus-visible{outline:2px solid var(--hero-ink);outline-offset:3px}

.hero-meta{
  grid-column:7 / -1;grid-row:3 / span 2;align-self:end;margin:0;
  display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px;
  counter-reset:stat;color:var(--hero-ink);
}
.hero-meta>span{
  display:flex;flex-direction:column;min-width:0;
  border-top:2px solid var(--hero-ink);padding-top:9px;
}
.hero-meta>span::before{
  counter-increment:stat;content:"0" counter(stat);
  font-family:var(--mono);font-size:10.5px;font-weight:500;line-height:1;letter-spacing:.18em;
  color:var(--hero-ink-2);margin-bottom:9px;
}
.hero-meta b{
  display:block;font-weight:800;font-size:clamp(34px,3.75vw,54px);line-height:.86;letter-spacing:-.05em;
  color:var(--hero-ink);font-variant-numeric:tabular-nums;white-space:nowrap;
}
.hero-meta b small{font-size:.46em;font-weight:600;letter-spacing:0;margin-left:.05em}
.hero-meta i{
  display:block;margin-top:9px;font-style:normal;font-size:13px;font-weight:600;
  line-height:1.4;letter-spacing:.08em;color:var(--hero-ink-2);white-space:nowrap;
}

.hero-spine{display:none}
@media(min-width:1200px){
  .hero-spine{
    display:block;position:absolute;right:30px;top:50%;transform:translateY(-50%);z-index:4;
    writing-mode:vertical-rl;text-orientation:upright;padding-top:22px;
    font-size:12px;font-weight:600;letter-spacing:.34em;line-height:1;white-space:nowrap;
    color:var(--hero-ink-2);pointer-events:none;
  }
  .hero-spine::before{content:"";position:absolute;top:0;left:50%;width:6px;height:6px;margin-left:-3px;background:var(--hero-ink)}
}

.hero-model-gap{display:none}

@media(min-width:681px) and (max-width:1080px){
  .hero-grid{padding:0 40px;column-gap:18px}
  .hero-topline .en{display:none}
  .hero .lede .say{font-size:16px}
  .hero-meta{gap:18px}
  .hero .btn{height:50px;padding:0 22px}
}

@media(min-width:681px) and (max-height:840px){
  .hero h1{font-size:clamp(44px,min(6.1vw,8.6vh),84px)}
  .hero .lede{gap:6px}
  .hero .lede .hook{font-size:clamp(26px,2.4vw,36px)}
  .hero .lede .say{font-size:16px;line-height:1.5}
  .hero .lede .tag{font-size:14px}
  .hero-actions{margin-top:14px}
  .hero .btn{height:48px}
  .hero-meta b{font-size:clamp(34px,3.1vw,46px)}
}

@media(max-width:680px){
  .hero{height:auto;overflow-x:clip}
  .hero-stage{height:auto;min-height:calc(100vh - 76px);min-height:calc(100svh - 76px);overflow:visible;padding:24px 22px 32px;display:block}
  .hero-stage::after{top:18px;opacity:.05}
  .hero-grid{position:static;max-width:none;padding:0;display:flex;flex-direction:column;gap:0}

  .hero-top{gap:10px}
  .hero-topline{gap:8px 10px;font-size:11px;letter-spacing:.14em}
  .hero-topline b{font-size:12px}
  .hero-topline b::after{width:22px;margin-left:10px}
  .hero-topline .en{display:none}
  .hero h1{font-size:clamp(32px,10.3vw,54px);line-height:.94;letter-spacing:-.04em}

  .hero-amp-label{
    align-self:flex-start;align-items:center;text-align:left;margin-top:16px;
    flex-direction:row;flex-wrap:wrap;gap:8px;
  }
  .hero-amp-label .t{font-size:15px;letter-spacing:.04em}
  .hero-amp-label::before,.hero-amp-label::after{display:none}

  .hero-model-gap{
    display:block;
    height:max(190px,calc(50vh - 230px + 7.86vw));
    height:max(190px,calc(50svh - 230px + 7.86vw));
  }
  .br-pc{display:none}

  .hero .lede{width:100%;gap:7px}
  .hero .lede .hook{font-size:clamp(26px,7.2vw,30px)}
  .hero .lede .say{font-size:15.5px;line-height:1.66;max-width:none}
  .hero .lede .tag{font-size:14px;letter-spacing:.06em}

  .hero-actions{align-self:stretch;margin-top:16px;gap:10px}
  .hero .btn{height:48px;padding:0 21px;font-size:15px}

  .hero-meta{align-self:stretch;margin-top:24px;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
  .hero-meta>span{padding-top:8px}
  .hero-meta>span::before{margin-bottom:7px;font-size:10px}
  .hero-meta b{font-size:clamp(32px,9.4vw,40px)}
  .hero-meta i{font-size:11.5px;letter-spacing:.02em;margin-top:6px}
}
'''
idx = s.rfind("</style>")
assert idx != -1
s = s[:idx] + css + s[idx:]

# ---------------------------------------------------------------- 3) 去掉 1080 媒体查询里旧的 h1 字号覆盖
old = "    .hero h1{font-size:42px}\n    .sec-head{grid-template-columns:1fr;row-gap:18px;column-gap:0}"
assert old in s
s = s.replace(old, "    .sec-head{grid-template-columns:1fr;row-gap:18px;column-gap:0}", 1)

p.write_text(s, encoding="utf-8")
print("hero poster typography integrated")
