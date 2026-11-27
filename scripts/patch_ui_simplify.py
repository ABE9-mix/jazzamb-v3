# -*- coding: utf-8 -*-
"""Patch index.html: 多通道机架改只读展示 + 整曲结构中文化。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
s = io.open(p, encoding="utf-8").read()
orig = s

# 1) 替换 renderRack 整个函数
start = s.find("function renderRack(d) {")
end = s.find("function renderDeck(s) {")
assert start > 0 and end > start, "renderRack not found"

new_func = '''function stageName(s) {
  return {intro: "开场", build: "推进", peak: "高潮", breath: "呼吸", build2: "再推进", outro: "收尾"}[s] || s || "-";
}

function renderRack(d) {
  const rack = d.rack || {};
  const roles = ["lead", "comp", "bass", "drums", "pad"];
  const roleName = {lead: "主奏", comp: "和声", bass: "低音", drums: "鼓组", pad: "铺底"};
  const box = $("#rack-channels");
  if (box) {
    const sig = JSON.stringify(rack);
    if (box.dataset.sig !== sig) {
      box.dataset.sig = sig;
      box.innerHTML = roles.map(r => {
        const c = rack[r] || {};
        const g = Math.round((c.gain ?? 0) * 100);
        return `<div class="rack-ch ${c.mute ? "muted" : ""}" data-role="${r}">
          <div class="role"><span>${roleName[r]}</span><span>${c.loaded ? "●" : "○"}</span></div>
          <div class="timbre">${c.loaded ? (c.timbre || "—") : "—"}</div>
          <div class="ch-bar"><i style="width:${g}%"></i></div>
          <div class="ch-pct">${g}%</div>
        </div>`;
      }).join("");
    }
  }
  // 整曲结构（中文）
  const arr = d.arrangement || {};
  const secs = arr.sections || [];
  const cur = d.current_bar || 0;
  const strip = $("#arc-strip");
  if (strip) {
    strip.innerHTML = secs.map(s => {
      const parts = String(s.bars).split("-").map(Number);
      const active = cur >= parts[0] && cur <= parts[1];
      return `<div class="arc-seg ${active ? "active" : ""}" title="${stageName(s.stage)} · 第 ${parts[0]}-${parts[1]} 小节">
        ${stageName(s.stage)}<div class="dens" style="width:${Math.round((s.density || 0) * 100)}%"></div></div>`;
    }).join("");
  }
}

'''
s = s[:start] + new_func + s[end:]

# 2) CSS: 只读音量条
anchor = "  .rack-ch .timbre{font-size:12px;color:var(--md-on-surface-variant);min-height:16px}"
css = anchor + """
  .ch-bar{height:6px;border-radius:3px;background:var(--md-surface-variant);overflow:hidden;margin-top:2px}
  .ch-bar i{display:block;height:100%;background:var(--md-primary);border-radius:3px;transition:width .3s ease}
  .ch-pct{font-size:11px;color:var(--md-on-surface-variant);text-align:right}"""
assert anchor in s
s = s.replace(anchor, css, 1)

# 3) 状态条阶段中文
s = s.replace('$("#st-stage").textContent = d.current_stage || "-";',
              '$("#st-stage").textContent = stageName(d.current_stage) || "-";', 1)

# 4) 当前段落行也用中文
s = s.replace('if (rackNow) rackNow.textContent = "—";', 'if (rackNow) rackNow.textContent = "—";')
# rack-now 由其他代码更新，若包含英文 stage 也在前端替换
assert s != orig
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("patched: read-only rack + Chinese stages")
