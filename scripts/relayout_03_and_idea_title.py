# -*- coding: utf-8 -*-
"""03 重排（demo 窗 880 宽贴左内容列，iframe 逻辑 1200x500）；02 标题移到 three.js 地面（逆时针 90°）。"""
from pathlib import Path

# ============================================================ 1) runtime: 02 ground title
h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\amp-anim-entry.js")
s = h.read_text(encoding="utf-8")

anchor = "  scene.add(group);\n  ctx.groundTitle = { group: group, mats: mats, lastK: -1 };"
assert anchor in s

add = r'''  /* ---------- 02 理念：标题贴地（逆时针旋转 90°）：两列中文，沿世界 -Z 方向读 ---------- */
  var group2 = new THREE.Group();
  group2.name = 'groundTitle2';
  group2.rotation.y = Math.PI / 2;   /* 本地 +X（文字方向）→ 世界 -Z；本地 +Z（换列）→ 世界 +X */
  var mats2 = [];
  var defs2 = [
    { text: '\u7235\u58eb\u7684\u81ea\u7531\u5ea6', color: 'rgba(232,238,248,0.12)', xw: -0.45, z0: 0.55, z1: 1.15, d: 0.20 },
    { text: '\u4e0d\u540c\u4e8e\u6c1b\u56f4\u7535\u5b50\u6216\u6b4c\u5355', color: 'rgba(232,163,61,0.13)', xw: -0.12, z0: 0.42, z1: 1.32, d: 0.20 }
  ];
  defs2.forEach(function (d) {
    var W = d.z1 - d.z0;
    var aspect = W / d.d;
    var tex = makeTex(d.text, d.color, aspect);
    var geo = new THREE.PlaneGeometry(W, d.d);
    var mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, depthTest: true, toneMapped: false });
    var mesh = new THREE.Mesh(geo, mat);
    mesh.rotation.x = -Math.PI / 2;
    /* 世界: x = local z + gx(0), z = -local x + gz(0) → local z = xw, local x = -(z0+z1)/2 */
    mesh.position.set(-(d.z0 + d.z1) / 2, 0.002, d.xw);
    mesh.renderOrder = 3;
    mesh.frustumCulled = false;
    group2.add(mesh);
    mats2.push(mat);
  });
  scene.add(group2);
  ctx.groundTitle2 = { group: group2, mats: mats2, lastK: -1 };

'''
s = s.replace(anchor, add + anchor, 1)

# updateGroundTitle: 02 fade in after hero, hold at 72, out 72..80
old_upd = "  if (gt.lastK !== k) {\n    gt.lastK = k;\n    gt.group.visible = k > 0.002;\n    for (var i = 0; i < gt.mats.length; i++) gt.mats[i].opacity = k;\n  }\n}"
assert old_upd in s
new_upd = """  if (gt.lastK !== k) {
    gt.lastK = k;
    gt.group.visible = k > 0.002;
    for (var i = 0; i < gt.mats.length; i++) gt.mats[i].opacity = k;
  }
  var g2 = ctx.groundTitle2;
  if (g2) {
    var inK = Math.max(0, Math.min(1, (f - 22) / 10));
    var outK = Math.max(0, Math.min(1, (80 - f) / 8));
    var k2 = Math.min(inK, outK);
    if (g2.lastK !== k2) {
      g2.lastK = k2;
      g2.group.visible = k2 > 0.002;
      for (var j = 0; j < g2.mats.length; j++) g2.mats[j].opacity = k2;
    }
  }
}"""
s = s.replace(old_upd, new_upd, 1)
h.write_text(s, encoding="utf-8")
print("runtime: 02 ground title added")

# ============================================================ 2) page: 03 layout + iframe logical size + 02 h2 removal
p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
t = p.read_text(encoding="utf-8")

# 2a) demo-window CSS 重排（桌面）
old_demo = """.scene-listen .demo-window{
  position:absolute;left:50%;bottom:20px;transform:translateX(-50%);z-index:2;
  width:min(1128px,calc(100vw - 2*var(--pad)),calc((100svh - 190px) * 1.6));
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

# iframe 逻辑尺寸 1600x667 → 1200x500（演示自带 fluid 布局；显示缩放比更大 → 更清晰）
old_ifr = "  .demo-viewport iframe{position:absolute;left:0;top:0;width:1600px;height:667px;border:0;transform-origin:top left;background:var(--md-surface)}"
if old_ifr in t:
    t = t.replace(old_ifr, "  .demo-viewport iframe{position:absolute;left:0;top:0;width:1200px;height:500px;border:0;transform-origin:top left;background:var(--md-surface)}", 1)
else:
    # fallback: regex-ish simple replace of width:1600px;height:667px
    assert "width:1600px;height:667px" in t
    t = t.replace("width:1600px;height:667px", "width:1200px;height:500px", 1)
old_tag = 'title="Juke 软件界面交互演示" width="1600" height="667"'
assert old_tag in t
t = t.replace(old_tag, 'title="Juke 软件界面交互演示" width="1200" height="500"', 1)

# 2b) 02：去掉 why-card 里的 h2（移到地面），section aria-label 改动
i = t.find('<section class="scene scene-idea"')
j = t.find('<h2 id="ideaTitle">', i)
k = t.find('</h2>', j)
assert i != -1 and j != -1 and k != -1
t = t[:j] + t[k + 5:]
# 清理 h2 留下的空行缩进
t = t.replace('<section class="scene scene-idea" id="idea" data-panel="idea" aria-labelledby="ideaTitle" aria-hidden="true">',
              '<section class="scene scene-idea" id="idea" data-panel="idea" aria-label="为什么是爵士" aria-hidden="true">', 1)

# 2c) 02 why-stack 上移，给地面标题让出下方空间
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
