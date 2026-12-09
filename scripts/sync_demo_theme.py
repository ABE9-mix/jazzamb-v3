# -*- coding: utf-8 -*-
"""演示框跟随发布页的深浅色：初始带 theme 参数，切换时用 postMessage 通知。"""
from pathlib import Path

# ---------- demo 侧：接收主题 ----------
d = Path(r"F:\Audio\jazzamb-v3\docs\demo\index.html")
s = d.read_text(encoding="utf-8")

anchor = "  function applyTheme() {"
assert anchor in s, "applyTheme"
listener = '''  /* 嵌入发布页时，跟随父页面的深浅色切换 */
  window.addEventListener('message', function (e) {
    const msg = e.data;
    if (!msg || msg.type !== 'juke-theme') return;
    if (msg.theme !== 'light' && msg.theme !== 'dark') return;
    themeMode = msg.theme;
    try { localStorage.setItem(STORE_THEME, themeMode); } catch (err) {}
    applyTheme();
  });

''' + anchor
s = s.replace(anchor, listener, 1)
d.write_text(s, encoding="utf-8")
print("demo: 主题监听已加")

# ---------- 页面侧：初始参数 + 通知 ----------
p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
t = p.read_text(encoding="utf-8")

t = t.replace('<iframe id="demoIframe" src="demo/index.html?screen=now" title="Juke 桌面版界面演示"',
              '<iframe id="demoIframe" src="demo/index.html?screen=now" title="Juke 桌面版界面演示"')

old_fit = """const demoFrame = document.getElementById('demoFrame');
const demoIframe = document.getElementById('demoIframe');"""
new_fit = """const demoFrame = document.getElementById('demoFrame');
const demoIframe = document.getElementById('demoIframe');
/* 演示框初始主题跟随本页 */
if (demoIframe) {
  const th = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
  demoIframe.src = 'demo/index.html?screen=now&theme=' + th;
}"""
assert old_fit in t, "fit block"
t = t.replace(old_fit, new_fit, 1)

old_obs = """new MutationObserver(() => { if (iconCloud) iconCloud.setAccent(themeCache.accent); })
  .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });"""
new_obs = """new MutationObserver(() => {
  if (iconCloud) iconCloud.setAccent(themeCache.accent);
  /* 页面切深浅色时同步给演示框 */
  if (demoIframe && demoIframe.contentWindow) {
    try {
      demoIframe.contentWindow.postMessage({
        type: 'juke-theme',
        theme: document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'
      }, '*');
    } catch (e) { /* 忽略 */ }
  }
}).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });"""
assert old_obs in t, "theme observer"
t = t.replace(old_obs, new_obs, 1)

# demoIframe 需在 observer 之前声明：把声明提前
decl = """const demoFrame = document.getElementById('demoFrame');
const demoIframe = document.getElementById('demoIframe');
/* 演示框初始主题跟随本页 */
if (demoIframe) {
  const th = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
  demoIframe.src = 'demo/index.html?screen=now&theme=' + th;
}"""
i = t.find(decl)
j = t.find("/* ---------- 演示框：等比缩放", i)
assert i != -1 and j > i
block = t[i:j]
t = t[:i] + t[j:]
# 插到主题 observer 之前
k = t.find("/* ---------- Hero 图标：点云聚合")
assert k != -1
t = t[:k] + block + "\n" + t[k:]

p.write_text(t, encoding="utf-8")
print("index.html: 演示框主题同步已接")
