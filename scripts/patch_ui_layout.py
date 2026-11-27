# -*- coding: utf-8 -*-
"""Patch index.html: 状态条 + 开始/停止按钮 + 统一布局。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
s = io.open(p, encoding="utf-8").read()
orig = s

# 1) CSS: status-strip
css_anchor = "  .rack-wrap{display:flex;flex-direction:column;gap:4px;margin-bottom:12px}"
css_new = css_anchor + """
  .status-strip{position:sticky;top:75px;z-index:9;background:var(--md-surface-container);
    border-bottom:1px solid var(--md-outline-variant);padding:9px 28px;display:flex;gap:14px;
    align-items:center;font-size:12.5px;color:var(--md-on-surface-variant);flex-wrap:wrap}
  .status-strip b{color:var(--md-on-surface);font-weight:600}
  .status-strip .pill{background:var(--md-surface-container-high);border-radius:8px;padding:3px 10px;font-size:12px}
  .status-strip .dot{width:9px;height:9px;border-radius:50%;background:var(--md-outline);flex:none}
  .status-strip .dot.on{background:var(--md-success);box-shadow:0 0 0 3px rgba(56,106,32,.15)}"""
assert css_anchor in s
s = s.replace(css_anchor, css_new, 1)

# 2) HTML: status-strip（header 后）
old_header = """</header>

<div class="wrap">"""
new_header = """</header>

<div class="status-strip" id="status-strip">
  <span class="dot" id="st-dot"></span>
  <span>运行状态 <b id="st-run">-</b></span>
  <span class="pill">小节 <b id="st-bar">-</b> / 72</span>
  <span class="pill">阶段 <b id="st-stage">-</b></span>
  <span class="pill">Spotlight <b id="st-spot">-</b></span>
  <span class="pill">音色 <b id="st-timbres">-</b></span>
</div>

<div class="wrap">"""
assert old_header in s
s = s.replace(old_header, new_header, 1)

# 3) 开始/停止按钮（panel-deck card-head 后）
old_tag = '''      <span class="live-tag" id="deck-live-tag"><i></i>STANDBY</span>
    </div>'''
new_tag = '''      <span class="live-tag" id="deck-live-tag"><i></i>STANDBY</span>
    </div>
    <div class="btn-row" style="margin-bottom:10px">
      <button class="md filled" id="rackStart">▶ 开始生成 / 播放</button>
      <button class="md outlined" id="rackStop">■ 停止</button>
    </div>'''
assert old_tag in s
s = s.replace(old_tag, new_tag, 1)

# 4) JS: 状态条更新 + 按钮事件
old_js = """  const isRack = !!(d.engine && d.engine.mode === "stem_rack");"""
new_js = """  const isRack = !!(d.engine && d.engine.mode === "stem_rack");
  // 顶部状态条
  const rackObj = d.rack || {};
  const timbres = ["lead","comp","bass","drums","pad"]
    .map(r => (rackObj[r] && rackObj[r].timbre) ? r + ":" + rackObj[r].timbre : "")
    .filter(Boolean).join(" · ");
  $("#st-dot").classList.toggle("on", !!d.running);
  $("#st-run").textContent = d.running ? "运行中" : "已停止";
  $("#st-bar").textContent = d.current_bar || 0;
  $("#st-stage").textContent = d.current_stage || "-";
  $("#st-spot").textContent = d.spotlight || "-";
  $("#st-timbres").textContent = timbres || "-";"""
assert old_js in s
s = s.replace(old_js, new_js, 1)

# 5) 按钮事件（在 renderDeck 外，脚本末尾附近）
anchor = "markChips(); updateToggle(); refresh();"
new_btns = """$("#rackStart").onclick = async () => {
  await fetch("/api/rack/start", {method:"POST"});
  toast("▶ 已开始播放");
  refresh();
};
$("#rackStop").onclick = async () => {
  await fetch("/api/rack/stop", {method:"POST"});
  toast("■ 已停止");
  refresh();
};

markChips(); updateToggle(); refresh();"""
assert anchor in s
s = s.replace(anchor, new_btns, 1)

assert s != orig
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("index patched: status strip + start/stop")
