# -*- coding: utf-8 -*-
"""点云模块升级：支持分层（d + 变换矩阵 + 独立步长），供 J = 萨克斯图标使用。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\assets\fx\jc-pointcloud.js")
s = p.read_text(encoding="utf-8")

old_start = s.find("  /* -------------------------------------------------- 点云来源：SVG 图标 */")
old_end = s.find("  /**\n   * 三维模型点云入口（预留）")
assert old_start != -1 and old_end > old_start, "sampleIcon block"

new_block = '''  /* -------------------------------------------------- 点云来源：SVG 图标 */
  /**
   * 把分层 SVG 路径栅格化后按网格采样成点云。
   *
   * icon = {
   *   viewBox: 24,
   *   layers: [{ d: '路径数据', matrix: [a,b,c,d,e,f]?, step: 2?, tone: 1|0 }]
   * }
   *   tone 1 = primary（主体，大而实）  tone 0 = tint（辅助层，小而淡）
   *
   * 返回 { positions: Float32Array(xyz...), count, tone }
   */
  function sampleIcon(icon, opts) {
    opts = opts || {};
    var size = opts.size || 200;
    var viewBox = icon.viewBox || 24;
    var scale = size / viewBox;
    var defaultStep = opts.step || 2;
    var jitter = opts.jitter === undefined ? 1 : opts.jitter;

    var pts = [];
    (icon.layers || []).forEach(function (layer) {
      if (!layer || !layer.d) return;
      var step = layer.step || defaultStep;
      var tone = layer.tone === undefined ? 1 : layer.tone;

      var cv = document.createElement('canvas');
      cv.width = size; cv.height = size;
      var ctx = cv.getContext('2d');
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.fillStyle = '#fff';
      if (layer.matrix) ctx.transform.apply(ctx, layer.matrix);
      ctx.fill(new Path2D(layer.d));

      var px = ctx.getImageData(0, 0, size, size).data;
      for (var y = 0; y < size; y += step) {
        for (var x = 0; x < size; x += step) {
          if (px[(y * size + x) * 4 + 3] > 128) {
            var jx = jitter ? (Math.random() - 0.5) * step / size * 1.6 : 0;
            var jy = jitter ? (Math.random() - 0.5) * step / size * 1.6 : 0;
            pts.push({
              x: (x / size) * 2 - 1 + jx,
              y: (y / size) * 2 - 1 + jy,
              tone: tone
            });
          }
        }
      }
    });

    var positions = new Float32Array(pts.length * 3);
    for (var i = 0; i < pts.length; i++) {
      positions[i * 3] = pts[i].x;
      positions[i * 3 + 1] = pts[i].y;
      positions[i * 3 + 2] = 0;
    }
    return { positions: positions, count: pts.length, tone: pts.map(function (q) { return q.tone; }) };
  }

'''
s = s[:old_start] + new_block + s[old_end:]

# 渲染：tint / primary 的尺寸与透明度可配置
s = s.replace("    this.accent = opts.accent || '232,163,61';",
              "    this.accent = opts.accent || '232,163,61';\n"
              "    this.toneSize = opts.toneSize || 2.3;      // primary 点径\n"
              "    this.tintSize = opts.tintSize || 1.5;      // tint 点径\n"
              "    this.toneAlpha = opts.toneAlpha || 1;\n"
              "    this.tintAlpha = opts.tintAlpha || 0.3;")
s = s.replace("      var size = (q.tone ? 2.3 : 1.7) * near * (1 + q.energy * 1.1);",
              "      var size = (q.tone ? this.toneSize : this.tintSize) * near * (1 + q.energy * 1.1);")
s = s.replace("      var alpha = (q.tone ? 1 : 0.5) * clamp(near, 0.35, 1) * (0.3 + 0.7 * q.e);",
              "      var alpha = (q.tone ? this.toneAlpha : this.tintAlpha) * clamp(near, 0.35, 1) * (0.3 + 0.7 * q.e);")

p.write_text(s, encoding="utf-8")
print("module upgraded: layers + transform + tone config")
