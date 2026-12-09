# -*- coding: utf-8 -*-
"""player.html 重构为 Material 3 Expressive（正则匹配，容忍缩进）。"""
import re
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\templates\player.html")
s = p.read_text(encoding="utf-8")

# 1) 硬编码颜色 -> 令牌
s = s.replace(".mode-row:hover{background:rgba(230,235,242,.05)}", ".mode-row:hover{background:var(--md-state-hover)}")
s = s.replace(".setting-row-button:hover{background:rgba(230,235,242,.05)}", ".setting-row-button:hover{background:var(--md-state-hover)}")
s = s.replace("background:rgba(232,163,61,.22);", "background:color-mix(in srgb, var(--md-primary) 22%, transparent);")

# 2) 气氛容器 -> segmented
old = '<div class="mood-pills" id="homeMoods" role="listbox" aria-label="气氛" data-composite="mood-picker"></div>'
new = ('<div class="segmented" id="homeMoods" role="listbox" aria-label="气氛" '
       'data-composite="mood-picker" style="--seg-count:5">'
       '<span class="seg-thumb" aria-hidden="true"></span></div>')
assert old in s, "mood container"
s = s.replace(old, new, 1)

# 3) renderMoodPills 整体替换
new_render = '''  function renderMoodPills(container) {
      if (!container) return;
      container.innerHTML = '<span class="seg-thumb" aria-hidden="true"></span>';
      container.style.setProperty('--seg-count', String(ATMOSPHERES.length));
      ATMOSPHERES.forEach((item) => {
        const pill = document.createElement('div');
        pill.className = 'seg-item';
        pill.dataset.mood = item.id;
        pill.setAttribute('role', 'option');
        pill.setAttribute('aria-selected', 'false');
        pill.textContent = item.label;
        pill.addEventListener('click', () => chooseAtmosphere(item.id));
        container.appendChild(pill);
      });
      updateMoodSelection();
    }'''
s, n = re.subn(r"  function renderMoodPills\(container\) \{.*?\n  \}", new_render, s, count=1, flags=re.S)
assert n == 1, "renderMoodPills regex"

# 4) updateMoodSelection 整体替换
new_update = '''  function updateMoodSelection() {
      $$('.mood-card, .seg-item').forEach((el) => {
        const selected = el.dataset.mood === state.atmosphere;
        el.classList.toggle('selected', selected);
        if (el.classList.contains('seg-item')) el.setAttribute('aria-selected', selected ? 'true' : 'false');
        else el.setAttribute('aria-checked', selected ? 'true' : 'false');
        if (selected) el.setAttribute('tabindex', '0');
        else el.removeAttribute('tabindex');
      });
      const seg = $('#homeMoods');
      if (seg) {
        const idx = ATMOSPHERES.findIndex((a) => a.id === state.atmosphere);
        seg.style.setProperty('--seg-index', String(Math.max(0, idx)));
      }
    }'''
s, n = re.subn(r"  function updateMoodSelection\(\) \{.*?\n  \}", new_update, s, count=1, flags=re.S)
assert n == 1, "updateMoodSelection regex"

# 5) 设置行：外观 / 强调色
anchor = '''      <button class="setting-row-button about-row" id="aboutRow" type="button">'''
rows = '''        <div class="setting-row">
          <div><div class="setting-name">外观</div><div class="setting-desc">深色 / 浅色 / 跟随系统</div></div>
          <div class="segmented" id="themeSeg" style="--seg-count:3" role="radiogroup" aria-label="外观">
            <span class="seg-thumb" aria-hidden="true"></span>
            <div class="seg-item" role="radio" data-theme-mode="dark" aria-checked="false">深色</div>
            <div class="seg-item" role="radio" data-theme-mode="light" aria-checked="false">浅色</div>
            <div class="seg-item" role="radio" data-theme-mode="system" aria-checked="false">跟随</div>
          </div>
        </div>
        <div class="setting-row">
          <div><div class="setting-name">强调色</div><div class="setting-desc">品牌琥珀 / 跟随当前段落</div></div>
          <div class="segmented" id="accentSeg" style="--seg-count:2" role="radiogroup" aria-label="强调色">
            <span class="seg-thumb" aria-hidden="true"></span>
            <div class="seg-item" role="radio" data-accent-mode="brand" aria-checked="false">琥珀</div>
            <div class="seg-item" role="radio" data-accent-mode="stage" aria-checked="false">跟随段落</div>
          </div>
        </div>
''' + anchor
assert anchor in s, "about row"
s = s.replace(anchor, rows, 1)

# 6) JS 状态
anchor_js = "  const STORE_AUTO = 'jazzambient.autoScene';"
js = anchor_js + '''
    const STORE_THEME = 'jazzambient.themeMode';
    const STORE_ACCENT = 'jazzambient.accentMode';
    const STAGE_ACCENTS = {
      dark: { intro:'#7FA7C9', build:'#E8A33D', peak:'#E0844A', breath:'#9BB4C7', build2:'#D9A05B', outro:'#A98CC9' },
      light:{ intro:'#3E6E96', build:'#8C5312', peak:'#A34E1E', breath:'#4E7088', build2:'#8A5A22', outro:'#6B4F8A' }
    };
    let themeMode = 'system';
    let accentMode = 'brand';
    let currentStage = 'intro';
'''
assert anchor_js in s
s = s.replace(anchor_js, js, 1)

# 7) stage 变化时应用强调色
old_stage = "    $('#nowStage').textContent = stageName(stage) + ' · 第 ' + bar + ' 小节';"
assert old_stage in s
s = s.replace(old_stage, old_stage + '''
      if (stage !== currentStage) {
        currentStage = stage;
        applyAccent();
      }''', 1)

# 8) 主题/强调色函数
anchor_init = "  function renderMoodCards(container) {"
theme_js = '''    function currentTheme() {
      return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
    }
    function applyTheme() {
      const resolved = themeMode === 'system'
        ? (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark')
        : themeMode;
      document.documentElement.dataset.theme = resolved;
      const seg = $('#themeSeg');
      if (seg) {
        const items = Array.from(seg.querySelectorAll('[data-theme-mode]'));
        const idx = items.findIndex((el) => el.dataset.themeMode === themeMode);
        items.forEach((el) => el.setAttribute('aria-checked', el.dataset.themeMode === themeMode ? 'true' : 'false'));
        seg.style.setProperty('--seg-index', String(Math.max(0, idx)));
      }
      applyAccent();
    }
    function applyAccent() {
      const seg = $('#accentSeg');
      if (seg) {
        const items = Array.from(seg.querySelectorAll('[data-accent-mode]'));
        const idx = items.findIndex((el) => el.dataset.accentMode === accentMode);
        items.forEach((el) => el.setAttribute('aria-checked', el.dataset.accentMode === accentMode ? 'true' : 'false'));
        seg.style.setProperty('--seg-index', String(Math.max(0, idx)));
      }
      const root = document.documentElement;
      if (accentMode === 'stage') {
        const palette = STAGE_ACCENTS[currentTheme()] || STAGE_ACCENTS.dark;
        root.style.setProperty('--md-primary', palette[currentStage] || palette.build);
      } else {
        root.style.removeProperty('--md-primary');
      }
      accentCache.value = '';
    }
    function bindSegmented(seg, onPick) {
      if (!seg) return;
      seg.querySelectorAll('.seg-item').forEach((el) => {
        el.addEventListener('click', () => onPick(el));
      });
    }

''' + anchor_init
assert anchor_init in s
s = s.replace(anchor_init, theme_js, 1)

# 9) 启动初始化
old_boot = "    renderMoodCards($('#onboardMoods'));"
new_boot = '''    try {
      themeMode = localStorage.getItem(STORE_THEME) || 'system';
      accentMode = localStorage.getItem(STORE_ACCENT) || 'brand';
    } catch (e) {}
    applyTheme();
    bindSegmented($('#themeSeg'), (el) => {
      themeMode = el.dataset.themeMode;
      try { localStorage.setItem(STORE_THEME, themeMode); } catch (e) {}
      applyTheme();
    });
    bindSegmented($('#accentSeg'), (el) => {
      accentMode = el.dataset.accentMode;
      try { localStorage.setItem(STORE_ACCENT, accentMode); } catch (e) {}
      applyAccent();
    });
    window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => {
      if (themeMode === 'system') applyTheme();
    });

''' + old_boot
assert old_boot in s
s = s.replace(old_boot, new_boot, 1)

# 10) 频谱颜色跟随主色
old_helper = "  function stageName(stage) { return STAGE_LABELS[stage] || '开场'; }"
new_helper = '''    const accentCache = { value: '', rgb: '232,163,61' };
    function accentRgb() {
      const raw = getComputedStyle(document.documentElement).getPropertyValue('--md-primary').trim();
      if (raw && raw !== accentCache.value) {
        accentCache.value = raw;
        let h = raw.replace('#', '');
        if (h.length === 3) h = h.split('').map((c) => c + c).join('');
        const n = parseInt(h, 16);
        if (!Number.isNaN(n)) {
          accentCache.rgb = [(n >> 16) & 255, (n >> 8) & 255, n & 255].join(',');
        }
      }
      return accentCache.rgb;
    }
    function stageName(stage) { return STAGE_LABELS[stage] || '开场'; }'''
assert old_helper in s
s = s.replace(old_helper, new_helper, 1)

s = s.replace("ctx.fillStyle = 'rgba(232,163,61,0.30)';", "ctx.fillStyle = 'rgba(' + accentRgb() + ',0.30)';")
s = s.replace("glow.addColorStop(0, 'rgba(232,163,61,' + (0.75 + 0.2 * breath).toFixed(3) + ')');",
              "glow.addColorStop(0, 'rgba(' + accentRgb() + ',' + (0.75 + 0.2 * breath).toFixed(3) + ')');")
s = s.replace("glow.addColorStop(0.4, 'rgba(232,163,61,0.22)');", "glow.addColorStop(0.4, 'rgba(' + accentRgb() + ',0.22)');")
s = s.replace("glow.addColorStop(1, 'rgba(232,163,61,0)');", "glow.addColorStop(1, 'rgba(' + accentRgb() + ',0)');")
s = s.replace("ctx.beginPath(); ctx.arc(x, baseline, 2.2, 0, Math.PI * 2); ctx.fillStyle = 'rgba(232,163,61,0.95)'; ctx.fill();",
              "ctx.beginPath(); ctx.arc(x, baseline, 2.2, 0, Math.PI * 2); ctx.fillStyle = 'rgba(' + accentRgb() + ',0.95)'; ctx.fill();")
s = s.replace("ctx.fillStyle = 'rgba(232,163,61,' + alpha.toFixed(3) + ')';",
              "ctx.fillStyle = 'rgba(' + accentRgb() + ',' + alpha.toFixed(3) + ')';")

p.write_text(s, encoding="utf-8")
print("player.html rebuilt for M3 Expressive")
