# -*- coding: utf-8 -*-
"""把 01 地面副标题做进 three.js 场景（地面两块 Plane + CanvasTexture，透视/遮挡自然）；页面 DOM 副标题仅在 fallback 显示。"""
from pathlib import Path

h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\amp-anim-entry.js")
s = h.read_text(encoding="utf-8")

# 1) 加函数（放在 renderNow 之前）
anchor = "function renderNow(ctx, frame) {"
assert anchor in s
fn = r'''/* ---------------- 01 地面副标题（三维空间里的地面文字：透视与遮挡由场景自然处理；只在首段显示） ---------------- */
function setupGroundTitle(ctx) {
  if (!ctx || ctx.groundTitle) return;
  var scene = ctx.scene;
  if (!scene) return;
  var aEl = document.querySelector('.hero-ground .hg-author');
  var pEl = document.querySelector('.hero-ground .hg-project');
  var author = (aEl && aEl.textContent || '').trim();
  var project = (pEl && pEl.textContent || '').trim();
  if (!author && !project) return;

  /* 世界坐标（frame 1 机位投影反推）：两行分别贴地，z0 远 z1 近 */
  var defs = [
    { text: author, color: 'rgba(232,238,248,0.34)', z0: 0.361, z1: 1.052, w: 0.948 },
    { text: project, color: 'rgba(232,163,61,0.46)', z0: 1.129, z1: 1.624, w: 0.744 }
  ];
  var group = new THREE.Group();
  group.name = 'groundTitle';
  var mats = [];
  var makeTex = function (text, color, aspect) {
    var cw = 2048, ch = Math.max(64, Math.round(2048 / aspect));
    var c = document.createElement('canvas');
    c.width = cw; c.height = ch;
    var g = c.getContext('2d');
    var tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = (ctx.renderer && ctx.renderer.capabilities)
      ? Math.min(8, ctx.renderer.capabilities.getMaxAnisotropy()) : 1;
    tex.minFilter = THREE.LinearMipmapLinearFilter;
    tex.magFilter = THREE.LinearFilter;
    var draw = function () {
      g.clearRect(0, 0, cw, ch);
      var fs = Math.round(cw * 0.16);
      g.font = '800 ' + fs + 'px "MiSans Web", "MiSans", sans-serif';
      var tw = g.measureText(text).width || 1;
      fs = Math.max(10, Math.floor(fs * (cw * 0.92) / tw));
      g.font = '800 ' + fs + 'px "MiSans Web", "MiSans", sans-serif';
      var m = g.measureText(text);
      var inkH = (m.actualBoundingBoxAscent || fs * 0.72) + (m.actualBoundingBoxDescent || 0);
      var ky = (ch * 0.74) / Math.max(1, inkH);
      g.save();
      g.translate(cw / 2, ch / 2);
      g.scale(1, ky);
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.fillStyle = color;
      g.fillText(text, 0, 0);
      g.restore();
      tex.needsUpdate = true;
    };
    draw();
    if (document.fonts && document.fonts.load) {
      document.fonts.load('800 40px "MiSans Web"').then(function () { draw(); }).catch(function () {});
    }
    return tex;
  };
  defs.forEach(function (d) {
    if (!d.text) return;
    var depth = d.z1 - d.z0;
    var aspect = d.w / depth;
    var tex = makeTex(d.text, d.color, aspect);
    var geo = new THREE.PlaneGeometry(d.w, depth);
    var mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, depthTest: true, toneMapped: false });
    var mesh = new THREE.Mesh(geo, mat);
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.set(0, 0.002, (d.z0 + d.z1) / 2);
    mesh.renderOrder = 3;
    mesh.frustumCulled = false;
    group.add(mesh);
    mats.push(mat);
  });
  scene.add(group);
  ctx.groundTitle = { group: group, mats: mats, lastK: -1 };
}

function updateGroundTitle(ctx, frame) {
  var gt = ctx && ctx.groundTitle;
  if (!gt) return;
  var f = Number(frame) || 1;
  var k = Math.max(0, Math.min(1, (20 - f) / 12));   /* ≤8 全显，20 之后隐去 */
  if (gt.lastK !== k) {
    gt.lastK = k;
    gt.group.visible = k > 0.002;
    for (var i = 0; i < gt.mats.length; i++) gt.mats[i].opacity = k;
  }
}

'''
s = s.replace(anchor, fn + anchor, 1)

# 2) boot 里调用 setupGroundTitle
old = "    if (LOOK.post && ctx.opts.post !== false) setupPost(ctx);"
assert old in s
s = s.replace(old, "    setupGroundTitle(ctx);\n" + old, 1)

# 3) renderNow 里更新透明度
old2 = "  applyPose(ctx, frame);\n"
assert old2 in s
s = s.replace(old2, old2 + "  updateGroundTitle(ctx, frame);\n", 1)

h.write_text(s, encoding="utf-8")
print("runtime: ground title planes added")

# 4) 页面：3D ready 时隐藏 DOM 副标题（仅 fallback 时显示）
p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
t = p.read_text(encoding="utf-8")
oldcss = '#stage[data-scene="hero"] #stageView > .hero-ground{opacity:1;visibility:visible}'
assert oldcss in t
t = t.replace(oldcss, oldcss + '\n#stage[data-amp="ready"] #stageView > .hero-ground{opacity:0;visibility:hidden}', 1)
p.write_text(t, encoding="utf-8")
print("page: DOM ground hidden when 3D ready")
