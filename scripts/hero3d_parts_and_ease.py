# -*- coding: utf-8 -*-
"""hero3d：去呼吸感（无 sin 摆动/浮动），滚动改为一屏行程 + easeOutCubic；
   添加可动部件（音量旋钮 + 面板按键）与 setVolume / setRunning / setAtmosphere。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

# ---- 1. 滚动映射：一屏行程（非 sticky） ----
old = """  let scrollTarget = 0, scrollCur = 0, hpShown = -1;
  const heroEl = canvas.closest('.hero');
  const ELEV_SCROLL = 14 * Math.PI / 180;   /* 滚完 hero 的 sticky 行程，俯视角抬升 14° */
  function readScroll() {
    if (!heroEl) return;
    const r = heroEl.getBoundingClientRect();
    /* hero 高 210vh、stage 为 sticky (100vh−76px)：行程 = hero 高 − stage 高 */
    const pin = Math.max(1, r.height - (window.innerHeight - 76));
    scrollTarget = Math.max(0, Math.min(1, -r.top / pin));
  }"""
new = """  let scrollTarget = 0, scrollCur = 0, hpShown = -1;
  const heroEl = canvas.closest('.hero');
  const ELEV_SCROLL = 14 * Math.PI / 180;   /* 滚出一屏，俯视角抬升 14° */
  function readScroll() {
    if (!heroEl) return;
    scrollTarget = Math.max(0, Math.min(1, window.scrollY / Math.max(1, window.innerHeight)));
  }"""
assert old in s
s = s.replace(old, new, 1)

# ---- 2. 主循环：去 sin 摆动 / 浮动，easeOutCubic 稳定非线性 ----
old = """  function frame(now) {
    if (!running) return;
    const t = (now - t0) / 1000;
    const dt = lastFrame ? Math.min(0.5, (now - lastFrame) / 1000) : 0.016;
    lastFrame = now;
    /* 时间常数 ~0.29s：与帧率无关 */
    scrollCur += (scrollTarget - scrollCur) * (1 - Math.exp(-dt * 3.5));
    if (heroEl && Math.abs(scrollCur - hpShown) > 0.002) {
      hpShown = scrollCur;
      heroEl.style.setProperty('--hp', scrollCur.toFixed(3));
    }

    if (model) {
      /* 相机高度随滚动升高（不再跟随鼠标），保留极小自摆 + 缓慢浮动 */
      const yaw = Math.sin(t * 0.30) * 0.012;
      const elev = ELEV + scrollCur * ELEV_SCROLL;
      camera.position.set(
        Math.sin(yaw) * Math.cos(elev) * baseDist,
        Math.sin(elev) * baseDist,
        Math.cos(yaw) * Math.cos(elev) * baseDist
      );
      camera.lookAt(0, 0, 0);
      pivot.position.y = Math.sin(t * 0.75) * 0.006;
      renderMask();
      composer.render();
    }
    raf = requestAnimationFrame(frame);
  }"""
new = """  function frame(now) {
    if (!running) return;
    const dt = lastFrame ? Math.min(0.5, (now - lastFrame) / 1000) : 0.016;
    lastFrame = now;
    /* 时间常数 ~0.29s 的指数平滑 + easeOutCubic 距离曲线：稳定、非线性的过渡，没有摆动 */
    scrollCur += (scrollTarget - scrollCur) * (1 - Math.exp(-dt * 3.5));
    if (heroEl && Math.abs(scrollCur - hpShown) > 0.002) {
      hpShown = scrollCur;
      heroEl.style.setProperty('--hp', scrollCur.toFixed(3));
    }

    if (model) {
      const sc = Math.max(0, Math.min(1, scrollCur));
      const eased = 1 - Math.pow(1 - sc, 3);
      const elev = ELEV + eased * ELEV_SCROLL;
      camera.position.set(0, Math.sin(elev) * baseDist, Math.cos(elev) * baseDist);
      camera.lookAt(0, 0, 0);
      updateParts(dt);
      renderMask();
      composer.render();
    }
    raf = requestAnimationFrame(frame);
  }"""
assert old in s
s = s.replace(old, new, 1)

# ---- 3. 可动部件状态 + 函数 ----
old = """  let baseDist = 3;
  let size = new THREE.Vector3(2, 0.2, 0.77);
"""
new = """  let baseDist = 3;
  let size = new THREE.Vector3(2, 0.2, 0.77);

  /* ---------------- 可动部件：音量旋钮 / 面板按键 ---------------- */
  const parts = {
    knob: null, knobCur: 0, knobTarget: 0,
    buttons: [], atmo: -1, glow: 0, glowTarget: 0
  };

  function buildParts() {
    const byName = {};
    model.traverse((o) => { if (o.isMesh) byName[o.name] = o; });

    /* 音量旋钮：顶面的圆柱 Extruded002 → 独立转轴 */
    const knob = byName['Extruded002'];
    if (knob) {
      const kb = new THREE.Box3().setFromObject(knob);
      const kc = kb.getCenter(new THREE.Vector3());
      const pv = new THREE.Group();
      pv.position.copy(kc);
      scene.add(pv);
      pv.attach(knob);
      /* 指针：贴在旋钮顶面，让旋转真正可见 */
      const markMat = new THREE.MeshStandardMaterial({ color: 0xffd18a, emissive: 0xe8a33d, emissiveIntensity: 1.4, roughness: 0.4, metalness: 0.0 });
      const mark = new THREE.Mesh(new THREE.BoxGeometry(0.016, 0.006, 0.06), markMat);
      mark.position.set(0, 0.048, 0.03);
      pv.add(mark);
      parts.knob = pv;
    }

    /* 前脸玻璃条后的 7 枚小圆键 */
    const BTN = ['Solid_125', 'Solid_137', 'Solid001', 'Solid002', 'Solid003', 'Solid004', 'Solid_142'];
    BTN.forEach((n) => {
      const b = byName[n];
      if (!b) return;
      const bb = new THREE.Box3().setFromObject(b);
      const c = bb.getCenter(new THREE.Vector3());
      const pv = new THREE.Group();
      pv.position.copy(c);
      scene.add(pv);
      pv.attach(b);
      const mat = b.material.clone();
      mat.emissive = new THREE.Color(0xe8a33d);
      mat.emissiveIntensity = 0;
      b.material = mat;
      parts.buttons.push({ pv: pv, z: c.z, mat: mat });
    });
  }

  function updateParts(dt) {
    if (parts.knob) {
      const k = 1 - Math.exp(-dt * 8);
      parts.knobCur += (parts.knobTarget - parts.knobCur) * k;
      parts.knob.rotation.y = parts.knobCur;
    }
    if (parts.buttons.length) {
      const k = 1 - Math.exp(-dt * 7);
      parts.glow += (parts.glowTarget - parts.glow) * k;
      for (let i = 0; i < parts.buttons.length; i++) {
        const b = parts.buttons[i];
        const active = i === parts.atmo;
        b.mat.emissiveIntensity = parts.glow * 0.55 + (active ? 0.95 : 0);
        b.pv.position.z = b.z - (active ? 0.012 : 0);
      }
    }
  }

  api.setVolume = function (v) {
    v = Math.max(0, Math.min(1, Number(v) || 0));
    parts.knobTarget = (v - 0.5) * Math.PI * 1.4;   /* ±126° */
  };
  api.setRunning = function (b) { parts.glowTarget = b ? 1 : 0; };
  api.setAtmosphere = function (idx) {
    parts.atmo = (typeof idx === 'number' && idx >= 0) ? Math.round(idx) : -1;
  };
"""
assert old in s
s = s.replace(old, new, 1)

# ---- 4. 加载完模型后 buildParts ----
old = """    pivot = new THREE.Group();
    pivot.add(model);
    scene.add(pivot);
"""
new = """    pivot = new THREE.Group();
    pivot.add(model);
    scene.add(pivot);
    scene.updateMatrixWorld(true);
    buildParts();
"""
assert old in s
s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
print("hero3d-entry: breathing removed, scroll eased, parts API added")
