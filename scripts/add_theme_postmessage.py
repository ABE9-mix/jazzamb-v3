# -*- coding: utf-8 -*-
"""补上：页面切深浅色时用 postMessage 同步给演示框；清掉重复注释。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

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
assert old_obs in s, "observer"
s = s.replace(old_obs, new_obs, 1)

# 清掉残留的重复注释
s = s.replace("\n/* ---------- 演示框：等比缩放，保持 1280×800 的原始布局 ---------- */\n</script>",
              "\n</script>")

p.write_text(s, encoding="utf-8")
print("observer 同步已加；重复注释已清")
print("  juke-theme:", "juke-theme" in s)
