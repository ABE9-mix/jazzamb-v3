# -*- coding: utf-8 -*-
"""Patch: WebUI rack 面板细节优化（状态同步 + 形式贴近功能）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
s = io.open(p, encoding="utf-8").read()
orig = s

# 1) 标题/副标题
s = s.replace("<h2>DJ 双 Deck 面板</h2>", "<h2>多通道机架（Stem Rack）</h2>", 1)
s = s.replace("小节对齐混音 · Rhythm / Lead 独立通道", "5 通道独立电平 · 曲式结构调度", 1)

# 2) 加当前状态行
s = s.replace('<div class="rack-wrap">\n      <div class="arc-label">整曲结构（72 小节 · 6 阶段 · 密度条）</div>',
              '<div class="rack-wrap">\n      <div class="rack-now" id="rack-now">—</div>\n      <div class="arc-label">整曲结构（72 小节 · 6 阶段 · 密度条）</div>', 1)

# 3) CSS
css_anchor = "  .rack-ch.muted{opacity:.45}"
css_add = css_anchor + """
  .rack-ch.active{outline:1px solid var(--md-primary)}
  .rack-now{font-size:13px;font-weight:600;color:var(--md-primary);margin-bottom:4px;min-height:18px}
  .gain-val{font-size:12px;color:var(--md-on-surface-variant);text-align:right;margin-top:-4px}"""
assert css_anchor in s
s = s.replace(css_anchor, css_add, 1)

# 4) 替换 renderRack
start = s.index("function renderRack(d) {")
end = s.index("function renderDeck(s) {")
new_fn = '''function renderRack(d) {
  const rack = d.rack || {};
  const roles = ["lead", "comp", "bass", "drums", "pad"];
  const box = $("#rack-channels");
  if (!box) return;
  const arr0 = d.arrangement || {};
  const now = $("#rack-now");
  if (now) {
    const total = arr0.total_bars || 72;
    const spot = d.spotlight ? ` · ⚡高光 ${String(d.spotlight).toUpperCase()}` : "";
    now.textContent = `当前：第 ${d.current_bar || 0} / ${total} 小节 · ${d.current_stage || "-"}${spot}`;
  }
  const dragging = document.activeElement && document.activeElement.classList &&
                   document.activeElement.classList.contains("rack-gain");
  const sig = JSON.stringify(rack);
  if (box.dataset.sig !== sig && !dragging) {
    box.dataset.sig = sig;
    box.innerHTML = roles.map(r => {
      const c = rack[r] || {};
      const active = !c.mute && (c.gain ?? 1) > 0.01;
      return `<div class="rack-ch ${active ? "active" : "muted"}" data-role="${r}">
        <div class="role"><span>${r.toUpperCase()}</span><span>${c.loaded ? "●" : "○"}</span></div>
        <div class="timbre">${c.loaded ? (c.timbre || "") : "未加载"}</div>
        <input type="range" min="0" max="1" step="0.01" value="${c.gain ?? 1}" data-role="${r}" class="rack-gain">
        <div class="gain-val" id="gv-${r}">${Math.round((c.gain ?? 1) * 100)}%</div>
        <label class="rack-mute"><input type="checkbox" ${c.mute ? "checked" : ""} data-role="${r}"> mute</label>
      </div>`;
    }).join("");
    box.querySelectorAll(".rack-gain").forEach(el => {
      el.addEventListener("input", () => { const v = $("#gv-" + el.dataset.role); if (v) v.textContent = Math.round(Number(el.value) * 100) + "%"; });
      el.addEventListener("change", () => fetch("/api/rack/channel", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({role: el.dataset.role, gain: Number(el.value)})}));
    });
    box.querySelectorAll(".rack-mute input").forEach(el => {
      el.addEventListener("change", () => fetch("/api/rack/channel", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({role: el.dataset.role, mute: el.checked})}));
    });
  }
  const secs = arr0.sections || [];
  const cur = d.current_bar || 0;
  const strip = $("#arc-strip");
  if (strip) {
    strip.innerHTML = secs.map(s => {
      const parts = String(s.bars).split("-").map(Number);
      const active = cur >= parts[0] && cur <= parts[1];
      return `<div class="arc-seg ${active ? "active" : ""}" title="${s.stage} ${s.bars} density ${s.density}">
        ${s.stage}<div class="dens" style="width:${Math.round((s.density || 0) * 100)}%"></div></div>`;
    }).join("");
  }
}

'''
s = s[:start] + new_fn + s[end:]

assert s != orig
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("UI polished")
