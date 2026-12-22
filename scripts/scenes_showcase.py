# -*- coding: utf-8 -*-
"""05 场景展示组件：整节背景换成场景图（ComfyUI 生成，4 张），左侧 4 个场景选择器（hover/focus 切换），右侧展示参数与理由。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

SCENES = [
    {
        "key": "restaurant", "idx": "01", "name": "餐厅 · 晚间", "sub": "不抢谈话，能待久",
        "reason": "餐具声和说话声是主角，音乐退在后面，只把安静的空档填满。",
        "tags": ["慢速", "和声丰富", "鼓和贝斯常退场"], "air": "0.62", "airv": 62, "den": "0.38", "denv": 38,
    },
    {
        "key": "living", "idx": "02", "name": "家庭 · 客厅", "sub": "有存在感，不打扰",
        "reason": "家里总有人走动、聊天、做家务，音乐要在场，但不抢话。",
        "tags": ["中等密度", "随活动变化", "可长时间播放"], "air": "0.45", "airv": 45, "den": "0.55", "denv": 55,
    },
    {
        "key": "bar", "idx": "03", "name": "酒吧 · 夜间", "sub": "有氛围，有节奏",
        "reason": "需要一点推动力，让角落的谈话和吧台的节奏都跟得上。",
        "tags": ["律动清晰", "稍微激进", "鼓和贝斯更积极"], "air": "0.30", "airv": 30, "den": "0.72", "denv": 72,
    },
    {
        "key": "study", "idx": "04", "name": "书房 · 工作", "sub": "帮助专注",
        "reason": "长时间听不累，旋律别出头，只留稳定的背景。",
        "tags": ["低密度", "无强旋律", "稳定"], "air": "0.78", "airv": 78, "den": "0.24", "denv": 24,
    },
]

# ---------------- 1) section 元素加 data-scene 并把背景层插到 .shell 之前 ----------------
old_sec = '<section class="section section--alt" id="scenes" aria-labelledby="scenesTitle">\n    <div class="shell">'
assert old_sec in s, "sec open"
bg_imgs = "\n".join(
    f'      <img class="scenes-bg-img" data-bg="{d["key"]}" src="assets/img/scenes/{d["key"]}.webp" alt="" decoding="async" loading="lazy" />'
    for d in SCENES
)
new_sec = f'''<section class="section section--alt" id="scenes" data-scene="restaurant" aria-labelledby="scenesTitle">
    <div class="scenes-bg" aria-hidden="true">
{bg_imgs}
      <div class="scenes-bg-shade"></div>
    </div>
    <div class="shell">'''
s = s.replace(old_sec, new_sec, 1)

# ---------------- 2) 替换 .scene-grid 四张卡 → 展示组件 ----------------
start = s.find('<div class="scene-grid" aria-label="四个场景与默认参数">')
assert start != -1, "grid start"
end = s.find('</div>\n      </div>\n\n      <div class="sub-block">', start)
assert end != -1, "grid end"
# 网格结束 div（4 空格缩进的 div 结束）——找到 aria-label 容器后匹配的关闭（直接找下一处 "</article>\n          </div>" 之后）
end = s.find('</article>\n          </div>', s.rfind('</article>', start, start + 6000))
# 更稳妥：从 start 找 grid 的关闭（第一个 "</article>" 后缩进 10 空格的 "</div>"）
last_art = s.rfind('</article>', start, start + 9000)
grid_close = s.find('\n          </div>', last_art)
assert grid_close != -1, "grid close"

picks = []
panes = []
for i, d in enumerate(SCENES):
    act = " is-active" if i == 0 else ""
    selv = "true" if i == 0 else "false"
    picks.append(f'''            <button class="scene-pick{act}" type="button" role="tab" aria-selected="{selv}" data-scene-key="{d["key"]}" aria-controls="scenePane-{d["key"]}">
              <span class="scene-pick-idx">{d["idx"]}</span>
              <span class="scene-pick-text"><b>{d["name"]}</b><em>{d["sub"]}</em></span>
            </button>''')
    tags = "".join(f"<li>{t}</li>" for t in d["tags"])
    panes.append(f'''            <div class="scene-detail-pane" id="scenePane-{d["key"]}" data-pane="{d["key"]}" role="tabpanel" aria-label="{d["name"]}">
              <p class="scene-detail-label">默认参数</p>
              <h4>{d["name"]}</h4>
              <p class="scene-reason">{d["reason"]}</p>
              <ul class="scene-tags" aria-label="默认设置">{tags}</ul>
              <div class="metrics">
                <div class="metric"><span>留白 <em>airiness</em></span><b>{d["air"]}</b><i style="--v:{d["airv"]}%" aria-hidden="true"></i></div>
                <div class="metric"><span>密度 <em>density</em></span><b>{d["den"]}</b><i style="--v:{d["denv"]}%" aria-hidden="true"></i></div>
              </div>
            </div>''')

showcase = '''<div class="scene-showcase" aria-label="四个场景与默认参数">
          <div class="scene-picker" role="tablist" aria-label="选择场景">
''' + "\n".join(picks) + '''
          </div>
          <div class="scene-detail">
            <div class="scene-detail-panes">
''' + "\n".join(panes) + '''
            </div>
          </div>
        </div>'''

# 替换 start 到 grid_close+len('\n          </div>')
s = s[:start] + showcase + s[grid_close + len("\n          </div>"):]

# ---------------- 3) CSS ----------------
css = r'''
/* ---------- 05 场景：整节背景随焦点切换（ComfyUI 生成图）+ 左侧选择器 + 右侧参数与理由 ---------- */
#scenes{position:relative;overflow:hidden;background:#0a0c10}
.scenes-bg{position:absolute;inset:0;z-index:0;pointer-events:none;overflow:hidden;background:#0a0c10}
.scenes-bg-img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:center;
  opacity:0;transform:scale(1.06);transition:opacity .7s var(--ease),transform 1.6s var(--ease);will-change:opacity,transform}
#scenes > .shell{position:relative;z-index:1}
.scenes-bg-shade{position:absolute;inset:0;
  background:linear-gradient(180deg,rgba(8,10,14,.92) 0%,rgba(8,10,14,.80) 26%,rgba(8,10,14,.50) 58%,rgba(8,10,14,.86) 100%),
             linear-gradient(90deg,rgba(8,10,14,.88) 0%,rgba(8,10,14,.58) 46%,rgba(8,10,14,.14) 100%)}
#scenes[data-scene="restaurant"] .scenes-bg-img[data-bg="restaurant"],
#scenes[data-scene="living"] .scenes-bg-img[data-bg="living"],
#scenes[data-scene="bar"] .scenes-bg-img[data-bg="bar"],
#scenes[data-scene="study"] .scenes-bg-img[data-bg="study"]{opacity:1;transform:scale(1)}

.scene-showcase{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));column-gap:var(--gap);row-gap:var(--sp-5);align-items:start}
.scene-picker{grid-column:1 / span 5;display:flex;flex-direction:column;gap:10px}
.scene-pick{
  display:flex;align-items:flex-start;gap:var(--sp-3);width:100%;text-align:left;cursor:pointer;font:inherit;color:inherit;
  padding:14px 16px;border:0;border-radius:var(--shape-lg);
  background:rgba(15,19,26,.60);-webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px);
  transition:background-color .25s var(--ease),box-shadow .25s var(--ease),transform .25s var(--ease);
}
.scene-pick:hover{background:rgba(24,30,40,.78)}
.scene-pick:focus-visible{outline:2px solid var(--md-primary);outline-offset:2px}
.scene-pick.is-active{background:rgba(15,19,26,.92);box-shadow:inset 0 0 0 1px rgba(232,163,61,.6),var(--elev-2)}
.scene-pick-idx{flex:none;font-size:var(--fs-12);line-height:1.6;font-weight:600;letter-spacing:.06em;color:var(--md-primary);font-variant-numeric:tabular-nums}
.scene-pick-text{display:flex;flex-direction:column;gap:2px;min-width:0}
.scene-pick-text b{font-size:var(--fs-16);line-height:1.4;font-weight:600;color:var(--md-on-surface)}
.scene-pick-text em{font-style:normal;font-size:var(--fs-14);line-height:1.5;font-weight:300;color:rgba(230,235,242,.74)}

.scene-detail{grid-column:7 / span 6}
.scene-detail-panes{display:grid}
.scene-detail-pane{
  grid-area:1/1;opacity:0;visibility:hidden;pointer-events:none;transition:opacity .35s var(--ease);
  padding:22px 24px 24px;border-radius:var(--shape-2xl);
  background:rgba(11,14,19,.72);-webkit-backdrop-filter:blur(16px);backdrop-filter:blur(16px);
  box-shadow:var(--elev-2);border:1px solid rgba(230,235,242,.08);
}
.scene-detail-label{font-size:var(--fs-12);line-height:1.4;letter-spacing:.08em;font-weight:500;color:var(--md-primary);margin-bottom:var(--sp-2)}
.scene-detail-pane h4{font-size:var(--fs-quote);line-height:1.25;font-weight:600;letter-spacing:-.01em;color:var(--md-on-surface);margin-bottom:var(--sp-3)}
.scene-reason{font-size:var(--fs-16);line-height:1.65;font-weight:300;color:rgba(234,239,248,.88);margin-bottom:var(--sp-4);text-wrap:pretty}
.scene-tags{display:flex;flex-wrap:wrap;gap:8px;list-style:none;margin:0 0 var(--sp-5);padding:0}
.scene-tags li{display:inline-flex;align-items:center;height:24px;padding:0 10px;border-radius:var(--shape-sm);
  border:1px solid rgba(230,235,242,.22);font-size:var(--fs-12);line-height:1;color:rgba(230,235,242,.82);white-space:nowrap}
.scene-detail-pane .metrics{margin-top:0}
#scenes[data-scene="restaurant"] .scene-detail-pane[data-pane="restaurant"],
#scenes[data-scene="living"] .scene-detail-pane[data-pane="living"],
#scenes[data-scene="bar"] .scene-detail-pane[data-pane="bar"],
#scenes[data-scene="study"] .scene-detail-pane[data-pane="study"]{opacity:1;visibility:visible;pointer-events:auto}

@media (max-width:980px){
  .scene-picker{grid-column:1 / -1}
  .scene-detail{grid-column:1 / -1}
}
@media (max-width:680px){
  .scene-pick{padding:12px 14px}
  .scene-detail-pane{padding:18px 16px 18px}
  .scenes-bg-shade{background:linear-gradient(180deg,rgba(8,10,14,.93) 0%,rgba(8,10,14,.80) 34%,rgba(8,10,14,.72) 100%)}
}
'''
idx = s.rfind("</style>")
assert idx != -1
s = s[:idx] + css + s[idx:]

# ---------------- 4) JS：hover / focus / click 切换 ----------------
js = r'''
<script>
/* 05 场景展示：悬停 / 聚焦 / 点击切换当前场景（整节背景 + 右侧参数） */
(function () {
  var sec = document.getElementById("scenes");
  if (!sec) return;
  var picks = Array.prototype.slice.call(sec.querySelectorAll(".scene-pick"));
  function setScene(key) {
    if (!key || sec.getAttribute("data-scene") === key) return;
    sec.setAttribute("data-scene", key);
    picks.forEach(function (b) {
      var on = b.getAttribute("data-scene-key") === key;
      b.classList.toggle("is-active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
  }
  picks.forEach(function (b) {
    var key = b.getAttribute("data-scene-key");
    b.addEventListener("mouseenter", function () { setScene(key); });
    b.addEventListener("focus", function () { setScene(key); });
    b.addEventListener("click", function () { setScene(key); });
  });
  /* 初始：与 data-scene 对齐高亮 */
  picks.forEach(function (b) {
    var on = b.getAttribute("data-scene-key") === sec.getAttribute("data-scene");
    b.classList.toggle("is-active", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
})();
</script>
'''
assert "</body>" in s
s = s.replace("</body>", js + "</body>", 1)

p.write_text(s, encoding="utf-8")
print("05 scene showcase added")
