/* ==========================================================================
   Juke 点云系统（3D-ready）
   --------------------------------------------------------------------------
   目标：首屏载入时，离散粒子从三维空间里聚合成图标；之后随音频呼吸。

   为什么不是 tsparticles：它是二维粒子库，粒子没有 z、没有相机，无法直接
   换成三维模型。这里把数据模型定为「点云 + 相机 + 透视投影」：
     · 点：{ x, y, z } 归一化坐标（-1..1），可来自任意来源
     · 相机：yaw / pitch / dist / fov，透视投影
     · 渲染：canvas 2D（按深度排序，深度影响尺寸与透明度）
   将来上三维模型时，只需给 `setSource()` 喂另一份点云（网格顶点采样 / PLY /
   GLB），渲染与音频驱动逻辑一行都不用改。想换 WebGL 也只需替换 Renderer。

   图标来源：Material Design Icons（Apache-2.0）。
   ========================================================================== */
(function (global) {
  'use strict';

  var TAU = Math.PI * 2;

  /* ------------------------------------------------------------------ 工具 */
  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
  function lerp(a, b, t) { return a + (b - a) * t; }
  function rand(a, b) { return a + Math.random() * (b - a); }

  /* -------------------------------------------------- 点云来源：SVG 图标 */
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

  /**
   * 三维模型点云入口（预留）：喂顶点数组即可，接口与 sampleIcon 完全一致。
   * vertices: Float32Array 或 [[x,y,z], ...]，会被归一化到 -1..1。
   */
  function sampleVertices(vertices) {
    var n = vertices.length / 3;
    var positions = vertices instanceof Float32Array ? vertices : new Float32Array(vertices.flat());
    var max = 1e-6;
    for (var i = 0; i < n; i++) {
      max = Math.max(max, Math.abs(positions[i * 3]), Math.abs(positions[i * 3 + 1]), Math.abs(positions[i * 3 + 2]));
    }
    for (var j = 0; j < n * 3; j++) positions[j] /= max;
    var tone = new Array(n);
    for (var k = 0; k < n; k++) tone[k] = 1;
    return { positions: positions, count: n, tone: tone };
  }

  /* ------------------------------------------------------------- 渲染器 */
  function PointCloud(canvas, opts) {
    opts = opts || {};
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.dpr = Math.min(global.devicePixelRatio || 1, 2);
    this.w = 1; this.h = 1;
    this.points = [];
    this.camera = {
      yaw: opts.yaw || 0,
      pitch: opts.pitch || 0,
      dist: opts.dist || 2.7,
      fov: opts.fov || 0.9
    };
    this.sway = opts.sway === undefined ? 0.14 : opts.sway;   // 待机时的轻微摆动幅度
    this.swaySpeed = opts.swaySpeed || 0.25;
    this.scatter = opts.scatter === undefined ? 2.6 : opts.scatter;
    this.accent = opts.accent || '232,163,61';
    this.toneSize = opts.toneSize || 2.3;      // primary 点径
    this.tintSize = opts.tintSize || 1.5;      // tint 点径
    this.toneAlpha = opts.toneAlpha || 1;
    this.tintAlpha = opts.tintAlpha || 0.3;
    this.level = 0;
    this.bands = null;
    this.time = 0;
    this.raf = 0;
    this.progress = 0;      // 0 = 全散开，1 = 完全聚合
    this.onReady = opts.onReady || null;
    this.resize();
  }

  PointCloud.prototype.resize = function () {
    var r = this.canvas.getBoundingClientRect();
    this.w = Math.max(1, r.width);
    this.h = Math.max(1, r.height);
    this.canvas.width = Math.round(this.w * this.dpr);
    this.canvas.height = Math.round(this.h * this.dpr);
  };

  PointCloud.prototype.setAccent = function (rgb) { this.accent = rgb; };

  /** 换点云来源（图标 / 三维模型都一样用） */
  PointCloud.prototype.setSource = function (src, opts) {
    opts = opts || {};
    var n = src.count;
    var pos = src.positions;
    this.points = new Array(n);
    for (var i = 0; i < n; i++) {
      var tx = pos[i * 3], ty = pos[i * 3 + 1], tz = pos[i * 3 + 2];
      // 起点：三维空间里的随机位置
      var ang = Math.random() * TAU;
      var rad = rand(0.6, this.scatter);
      this.points[i] = {
        tx: tx, ty: ty, tz: tz,
        x: Math.cos(ang) * rad,
        y: Math.sin(ang) * rad * 0.8,
        z: rand(-this.scatter, this.scatter),
        vx: 0, vy: 0, vz: 0,
        tone: src.tone ? src.tone[i] : 1,
        band: i % 48,
        delay: Math.random() * 0.45,
        seed: Math.random() * TAU,
        e: 0, energy: 0, sx: 0, sy: 0, scale: 1
      };
    }
    this.progress = 0;
    this.startedAt = performance.now();
    this.assembleMs = opts.assembleMs || 1700;
    if (this.onReady) this.onReady(n);
  };

  PointCloud.prototype.setAudio = function (bands, level) {
    this.bands = bands; this.level = level || 0;
  };

  PointCloud.prototype.start = function () {
    if (this.raf) return;
    var self = this;
    var last = performance.now();
    function loop(now) {
      var dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      self.step(dt, now);
      self.draw();
      self.raf = requestAnimationFrame(loop);
    }
    this.raf = requestAnimationFrame(loop);
  };

  PointCloud.prototype.stop = function () {
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
  };

  /* 弹簧：把每个点拉向它的目标位置 */
  PointCloud.prototype.step = function (dt, now) {
    this.time += dt;
    var elapsed = (now - (this.startedAt || now)) / 1000;
    var n = this.points.length;
    var bands = this.bands;
    var level = this.level;
    for (var i = 0; i < n; i++) {
      var p = this.points[i];
      // 聚合进度（带逐点延迟，形成"由内而外"的聚拢感）
      var t = clamp((elapsed - p.delay) / (this.assembleMs / 1000), 0, 1);
      var e = 1 - Math.pow(1 - t, 3);              // easeOutCubic
      // 目标：聚合后叠加音频扰动（沿径向呼吸）
      var e1 = bands ? bands[p.band] || 0 : 0;
      var push = e * (e1 * 0.10 + level * 0.05);
      var gx = p.tx * (1 + push);
      var gy = p.ty * (1 + push);
      var gz = p.tz + Math.sin(this.time * 1.3 + p.seed) * 0.015 * e;
      // 起点
      var sx = p.x0 === undefined ? (p.x0 = p.x) : p.x0;
      var sy = p.y0 === undefined ? (p.y0 = p.y) : p.y0;
      var sz = p.z0 === undefined ? (p.z0 = p.z) : p.z0;
      var k = 0.16;
      p.vx = (p.vx + (lerp(sx, gx, e) - p.x) * k) * 0.86;
      p.vy = (p.vy + (lerp(sy, gy, e) - p.y) * k) * 0.86;
      p.vz = (p.vz + (lerp(sz, gz, e) - p.z) * k) * 0.86;
      p.x += p.vx; p.y += p.vy; p.z += p.vz;
      p.e = e;
      p.energy = e1;
    }
    this.progress = clamp(elapsed / (this.assembleMs / 1000), 0, 1);
  };

  PointCloud.prototype.draw = function () {
    var ctx = this.ctx, w = this.w, h = this.h, dpr = this.dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    var cam = this.camera;
    var yaw = cam.yaw + Math.sin(this.time * this.swaySpeed) * this.sway;
    var pitch = cam.pitch + Math.cos(this.time * this.swaySpeed * 0.7) * this.sway * 0.5;
    var cy = Math.cos(yaw), sy = Math.sin(yaw);
    var cp = Math.cos(pitch), sp = Math.sin(pitch);
    var f = 1 / Math.tan(cam.fov / 2);
    var unit = Math.min(w, h) * 0.5;

    var n = this.points.length;
    var order = this._order || (this._order = new Array(n));
    var depth = this._depth || (this._depth = new Float32Array(n));
    for (var i = 0; i < n; i++) {
      var p = this.points[i];
      // 绕 Y 轴再绕 X 轴
      var x1 = p.x * cy + p.z * sy;
      var z1 = -p.x * sy + p.z * cy;
      var y2 = p.y * cp - z1 * sp;
      var z2 = p.y * sp + z1 * cp;
      var zz = z2 + cam.dist;
      var s = f / Math.max(0.2, zz);
      p.sx = w / 2 + x1 * s * unit;
      p.sy = h / 2 + y2 * s * unit;
      p.scale = s;
      depth[i] = zz;
      order[i] = i;
    }
    // 由远及近画（近的盖住远的）
    var sorted = Array.prototype.slice.call(order).sort(function (a, b) { return depth[b] - depth[a]; });

    for (var k = 0; k < n; k++) {
      var q = this.points[sorted[k]];
      var d = depth[sorted[k]];
      var near = clamp(1.6 - d / cam.dist, 0.25, 1.6);
      var size = (q.tone ? this.toneSize : this.tintSize) * near * (1 + q.energy * 1.1);
      var alpha = (q.tone ? this.toneAlpha : this.tintAlpha) * clamp(near, 0.35, 1) * (0.3 + 0.7 * q.e);
      ctx.fillStyle = 'rgba(' + this.accent + ',' + alpha.toFixed(3) + ')';
      if (size < 1.8) {
        ctx.fillRect(q.sx - size / 2, q.sy - size / 2, size, size);
      } else {
        ctx.beginPath();
        ctx.arc(q.sx, q.sy, size / 2, 0, TAU);
        ctx.fill();
      }
    }
  };

  global.JukePointCloud = {
    PointCloud: PointCloud,
    sampleIcon: sampleIcon,
    sampleVertices: sampleVertices
  };
})(window);
