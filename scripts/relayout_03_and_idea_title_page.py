# -*- coding: utf-8 -*-
"""页面部分：03 重排（demo 880 宽贴内容列左侧，iframe 逻辑 1200x500）；02 去 h2、why-stack 上移。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
t = p.read_text(encoding="utf-8")

old_demo = """.scene-listen .demo-window{
  position:absolute;left:50%;bottom:20px;transform:translateX(-50%);z-index:2;
  width:min(1128px,calc(100vw - 2*var(--pad)),calc((100svh - 190px) * 2.4));
  max-width:none;margin:0;
  border-radius:var(--shape-xl);
  box-shadow:0 -14px 54px -22px rgba(0,0,0,.7),var(--elev-3);
}"""
new_demo = """.scene-listen .demo-window{
  position:absolute;left:max(var(--pad),calc((100vw - 1240px)/2 + var(--pad)));bottom:20px;transform:none;z-index:2;
  width:min(880px,64vw,calc(100vw - 2*var(--pad)));
  max-width:none;margin:0;
  border-radius:var(--shape-xl);
  box-shadow:0 -14px 54px -22px rgba(0,0,0,.7),var(--elev-3);
}"""
assert old_demo in t
t = t.replace(old_demo, new_demo, 1)

old_ifr = ".demo-viewport iframe{position:absolute;left:0;top:0;width:1600px;height:667px;border:0;transform-origin:top left;background:var(--md-surface)}"
new_ifr = ".demo-viewport iframe{position:absolute;left:0;top:0;width:1200px;height:500px;border:0;transform-origin:top left;background:var(--md-surface)}"
assert old_ifr in t
t = t.replace(old_ifr, new_ifr, 1)

old_tag = 'title="Juke 软件界面交互演示" width="1600" height="667"'
assert old_tag in t
t = t.replace(old_tag, 'title="Juke 软件界面交互演示" width="1200" height="500"', 1)

# 02: 去掉 h2（标题改由 three.js 地面文字承担）
i = t.find('<section class="scene scene-idea"')
j = t.find('<h2 id="ideaTitle">', i)
k = t.find('</h2>', j)
assert i != -1 and j != -1 and k != -1
t = t[:j] + t[k + 5:]
t = t.replace('<section class="scene scene-idea" id="idea" data-panel="idea" aria-labelledby="ideaTitle" aria-hidden="true">',
              '<section class="scene scene-idea" id="idea" data-panel="idea" aria-label="为什么是爵士" aria-hidden="true">', 1)

old_stack = """.scene-idea .why-stack{
  position:absolute;left:var(--pad);top:50%;transform:translateY(-50%);
  width:min(560px,calc(100% - var(--pad) * 2));
  display:flex;flex-direction:column;gap:12px;
}"""
new_stack = """.scene-idea .why-stack{
  position:absolute;left:var(--pad);top:100px;transform:none;
  width:min(560px,calc(100% - var(--pad) * 2));
  display:flex;flex-direction:column;gap:12px;
}"""
assert old_stack in t
t = t.replace(old_stack, new_stack, 1)

p.write_text(t, encoding="utf-8")
print("page: 03 layout + iframe 1200x500 + 02 h2 removed + stack moved up")
