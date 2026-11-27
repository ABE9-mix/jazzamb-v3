# -*- coding: utf-8 -*-
"""Patch index.html v2: status strip + start/stop buttons（按实际模板结构）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
s = io.open(p, encoding="utf-8").read()
orig = s

# 1) CSS: status-strip（插在 .rack-channels 前）
anchor = "  .rack-channels{display:grid;grid-template-columns:repeat(5,1fr);gap:8px}"
css = """  .status-strip{position:sticky;top:75px;z-index:9;background:var(--md-surface-container);
    border-bottom:1px solid var(--md-outline-variant);padding:9px 28px;display:flex;gap:14px;
    align-items:center;font-size:12.5px;color:var(--md-on-surface-variant);flex-wrap:wrap}
  .status-strip b{color:var(--md-on-surface);font-weight:600}
  .status-strip .pill{background:var(--md-surface-container-high);border-radius:8px;padding:3px 10px;font-size:12px}
  .status-strip .dot{width:9px;height:9px;border-radius:50%;background:var(--md-outline);flex:none}
  .status-strip .dot.on{background:var(--md-success);box-shadow:0 0 0 3px rgba(56,106,32,.15)}
  .btn-row{display:flex;gap:8px;align-items:center}
""" + anchor
assert anchor in s
s = s.replace(anchor, css, 1)

# 2) HTML: status strip
old = """  </header>

  <main class="grid">"""
new = """  </header>

  <div class="status-strip" id="status-strip">
    <span class="dot" id="st-dot"></span>
    <span>运行状态 <b id="st-run">-</b></span>
    <span class="pill">小节 <b id="st-bar">-</b> / 72</span>
    <span class="pill">阶段 <b id="st-stage">-</b></span>
    <span class="pill">Spotlight <b id="st-spot">-</b></span>
    <span class="pill">音色 <b id="st-timbres">-</b></span>
  </div>

  <main class="grid">"""
assert old in s
s = s.replace(old, new, 1)

# 3) 开始/停止按钮
old2 = """      <div class="rack-wrap">
        <div class="rack-now" id="rack-now">—</div>"""
new2 = """      <div class="btn-row" style="margin-bottom:10px">
        <button class="md filled" id="rackStart">▶ 开始生成 / 播放</button>
        <button class="md outlined" id="rackStop">■ 停止</button>
      </div>

      <div class="rack-wrap">
        <div class="rack-now" id="rack-now">—</div>"""
assert old2 in s
s = s.replace(old2, new2, 1)

# 4) JS: 状态条更新
old3 = """  const isRack = !!(d.engine && d.engine.mode === "stem_rack");"""
new3 = """  const isRack = !!(d.engine && d.engine.mode === "stem_rack");
  // 顶部状态条
  const rackObj = d.rack || {};
  const timb = ["lead", "comp", "bass", "drums", "pad"]
    .map(r => (rackObj[r] && rackObj[r].timbre) ? r + ":" + rackObj[r].timbre : "")
    .filter(Boolean).join(" · ");
  $("#st-dot").classList.toggle("on", !!d.running);
  $("#st-run").textContent = d.running ? "运行中" : "已停止";
  $("#st-bar").textContent = d.current_bar || 0;
  $("#st-stage").textContent = d.current_stage || "-";
  $("#st-spot").textContent = d.spotlight || "-";
  $("#st-timbres").textContent = timb || "-";"""
assert old3 in s
s = s.replace(old3, new3, 1)

# 5) 按钮事件（插在 refresh() 初始化前）
anchor2 = "markChips(); updateToggle(); refresh();"
btns = """$("#rackStart").onclick = async () => {
  await fetch("/api/rack/start", {method: "POST"});
  toast("▶ 已开始播放");
  setTimeout(refresh, 300);
};
$("#rackStop").onclick = async () => {
  await fetch("/api/rack/stop", {method: "POST"});
  toast("■ 已停止");
  setTimeout(refresh, 300);
};

markChips(); updateToggle(); refresh();"""
assert anchor2 in s
s = s.replace(anchor2, btns, 1)

assert s != orig
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("index patched v2: status strip + start/stop")
