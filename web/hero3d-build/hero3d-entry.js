/* ==========================================================================
   Juke hero 3D —— 功放 GLB 产品图
   --------------------------------------------------------------------------
   模块内容（全部本地，无外网）：
     · three.js 渲染器：ACES Filmic 色调映射 / sRGB / 软阴影
     · 环境光：RoomEnvironment → PMREM（金属反射的来头）
     · 三盏灯：暖白主光（投影）+ 琥珀轮廓光 + 冷色补光 + 顶部聚光
     · AO：GTAOPass（屏幕空间环境光遮蔽，depth + normal g-buffer）
     · 泛光：UnrealBloomPass（很克制，提亮金属高光）
     · 接触阴影：ShadowMaterial 承接 + 径向渐变软阴影
     · 交互：指针移动带来极小的相机视差；模型静态缓慢浮动
   入口：window.JukeHero3D.mount(canvas, { url })
   ========================================================================== */
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { RGBELoader } from 'three/examples/jsm/loaders/RGBELoader.js';
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js';
import { GTAOPass } from 'three/examples/jsm/postprocessing/GTAOPass.js';
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js';
import { ShaderPass } from 'three/examples/jsm/postprocessing/ShaderPass.js';

const ELEV = 27 * Math.PI / 180;   /* 俯视角：正面偏高 */
const YAW_LISTEN = -60 * Math.PI / 180;            /* 顺时针（俯视）60° */
const LOOK_HERO = new THREE.Vector3(0.06, 0.0, 0.10);   /* hero：看向旋钮/按键一带 */
/* 旋钮 + 按键带中心（模型本地坐标）；转到试听后镜头对上它 */
const OP_CENTER = new THREE.Vector3(0.095, 0.02, 0.32);
const LOOK_LISTEN = new THREE.Vector3(
  OP_CENTER.x * Math.cos(YAW_LISTEN) + OP_CENTER.z * Math.sin(YAW_LISTEN),
  OP_CENTER.y,
  -OP_CENTER.x * Math.sin(YAW_LISTEN) + OP_CENTER.z * Math.cos(YAW_LISTEN)
);

function mount(canvas, opts) {
  opts = opts || {};
  const api = { ready: false, failed: false };

  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, premultipliedAlpha: false, powerPreference: 'high-performance' });
  } catch (err) {
    api.failed = true;
    if (opts.onFail) opts.onFail(err);
    return api;
  }

  /* 1x 屏也超采样到 1.5x（高光带在掠射角下容易锯齿）；高分屏仍封顶 2x */
  const dpr = Math.min(2, Math.max(1.5, window.devicePixelRatio || 1));
  renderer.setPixelRatio(dpr);
  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.95;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.01, 80);

  /* ---------------- 环境光：Poly Haven HDRI（studio_small_08，CC0） ----------------
     用真实 HDRI 打环境光 + 反射，省掉手调面光源的麻烦 */
  const pmrem = new THREE.PMREMGenerator(renderer);
  const hdrLoader = new RGBELoader();
  hdrLoader.load(opts.env || 'assets/env/studio_small_08_1k.hdr', (hdr) => {
    hdr.mapping = THREE.EquirectangularReflectionMapping;
    const envRT = pmrem.fromEquirectangular(hdr);
    scene.environment = envRT.texture;
    hdr.dispose();
    if (opts.onEnv) opts.onEnv();
  });
  scene.environmentIntensity = 0.45;

  /* ---------------- 灯 ---------------- */
  const key = new THREE.DirectionalLight(0xfff1dc, 2.4);          /* 主光，暖白，投影 */
  key.position.set(-1.9, 3.2, 2.6);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.camera.left = -1.6; key.shadow.camera.right = 1.6;
  key.shadow.camera.top = 1.6; key.shadow.camera.bottom = -1.6;
  key.shadow.camera.near = 0.1; key.shadow.camera.far = 14;
  key.shadow.bias = -0.0004;
  key.shadow.normalBias = 0.012;
  key.shadow.radius = 5;
  scene.add(key);

  const rim = new THREE.DirectionalLight(0xe8a33d, 2.0);           /* 琥珀轮廓光（和页面强调色同源） */
  rim.position.set(2.6, 1.0, -2.2);
  scene.add(rim);

  const fill = new THREE.DirectionalLight(0xbfd4ff, 0.08);          /* 冷色补光，给金属一点冷暖对比 */
  fill.position.set(2.4, 1.2, 2.4);
  scene.add(fill);

  const top = new THREE.SpotLight(0xffffff, 9, 18, 0.55, 1.0, 0); /* 顶部聚光：打高光 */
  top.position.set(0.2, 3.4, 0.8);
  top.target.position.set(0, 0, 0);
  scene.add(top); scene.add(top.target);

  /* ---------------- 后期：RenderPass → GTAO → Bloom → Output ---------------- */
  /* 合成链的离屏目标开 4x MSAA：WebGLRenderer 的 antialias 只作用于默认帧缓冲，
     EffectComposer 的 RT 默认没有 MSAA */
  const msaaRT = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new EffectComposer(renderer, msaaRT);
  composer.setPixelRatio(dpr);

  const renderPass = new RenderPass(scene, camera);
  composer.addPass(renderPass);

  const gtao = new GTAOPass(scene, camera, 1, 1);
  gtao.output = GTAOPass.OUTPUT.Default;
  gtao.blendIntensity = 1.0;
  gtao.updateGtaoMaterial({
    radius: 0.26,
    distanceExponent: 1.2,
    thickness: 0.55,
    scale: 1.0,
    samples: 16,
    distanceFallOff: 1.0,
    screenSpaceRadius: false
  });
  gtao.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 4, radiusExponent: 1, rings: 2, samples: 16 });
  composer.addPass(gtao);

  const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.22, 0.5, 0.9);
  composer.addPass(bloom);

  /* alpha 修复：UnrealBloomPass 是加性混合（premultipliedAlpha），会把整片背景的
     透明度污染成很低的非零值（淡灰色矩形）。这里给每帧额外渲染一张白色剪影掩膜，
     用它在最后把 alpha 还原成「只保留模型剪影」。 */
  const maskRT = new THREE.WebGLRenderTarget(1, 1, { samples: 4 });
  const maskMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
  const alphaFix = new ShaderPass({
    uniforms: { tDiffuse: { value: null }, tMask: { value: null } },
    vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 ); }',
    fragmentShader: 'uniform sampler2D tDiffuse; uniform sampler2D tMask; varying vec2 vUv; void main() { vec4 c = texture2D( tDiffuse, vUv ); float m = texture2D( tMask, vUv ).r; gl_FragColor = vec4( c.rgb, min( c.a, m ) ); }'
  });
  alphaFix.uniforms.tMask.value = maskRT.texture;
  composer.addPass(alphaFix);

  composer.addPass(new OutputPass());

  /* 最终合成：
     · 光晕（网页强调色）在画布中心最强，向四边衰减到 0 —— 与网页背景渐变过渡，看不到矩形边界
     · 轻微 S 曲线拉一点材质对比度 */
  const finalPass = new ShaderPass({
    uniforms: {
      tDiffuse: { value: null },
      uGlowColor: { value: new THREE.Color(0xe8a33d) },
      uGlowStrength: { value: 0.32 },
      uContrast: { value: 1.18 },
      uShadowStrength: { value: 0.55 }
    },
    vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 ); }',
    fragmentShader: [
      'uniform sampler2D tDiffuse;',
      'uniform vec3 uGlowColor;',
      'uniform float uGlowStrength;',
      'uniform float uContrast;',
      'uniform float uShadowStrength;',
      'varying vec2 vUv;',
      'void main() {',
      '  vec4 c = texture2D( tDiffuse, vUv );',
      '  c.rgb = clamp( ( c.rgb - 0.5 ) * uContrast + 0.5, 0.0, 1.0 );',
      '  vec2 q = ( vUv - 0.5 ) * vec2( 1.12, 1.62 );',
      '  float glow = exp( -dot( q, q ) * 6.0 ) * uGlowStrength;',
      '  /* 地面阴影：模型脚下的一枚椭圆软阴影；alpha 只到 uShadowStrength，横幅文字仍透出 */',
      '  vec2 s = ( vUv - vec2( 0.5, 0.160 ) ) / vec2( 0.475, 0.105 );',
      '  float sh = pow( clamp( 1.0 - length( s ), 0.0, 1.0 ), 1.35 ) * uShadowStrength;',
      '  vec3 p1 = uGlowColor * glow * ( 1.0 - sh );',
      '  float a1 = sh + glow * ( 1.0 - sh );',
      '  float af = c.a + a1 * ( 1.0 - c.a );',
      '  vec3 pf = c.rgb * c.a + p1 * ( 1.0 - c.a );',
      '  vec3 rgb = pf / max( af, 1e-4 );',
      '  gl_FragColor = vec4( rgb, clamp( af, 0.0, 1.0 ) );',
      '}'
    ].join('\n')
  });
  composer.addPass(finalPass);

  /* ---------------- 状态 ---------------- */
  let model = null;
  let pivot = null;
  let shadowPlane = null;
  let contact = null;
  let baseDist = 3;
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
      pivot.add(pv);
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
      pivot.add(pv);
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

  /* 用包围盒 8 个角算相机距离：让模型投影占 NDC 的 ~88% */
  function fitCamera() {
    const target = new THREE.Vector3(0, 0, 0);
    const dir = new THREE.Vector3(0, Math.sin(ELEV), Math.cos(ELEV)).normalize();
    let d = 3;
    const v = new THREE.Vector3();
    const half = size.clone().multiplyScalar(0.5);
    for (let i = 0; i < 12; i++) {
      camera.position.copy(dir).multiplyScalar(d);
      camera.lookAt(target);
      camera.updateProjectionMatrix();
      camera.updateMatrixWorld(true);
      let maxN = 0;
      for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) {
        v.set(sx * half.x, sy * half.y, sz * half.z).project(camera);
        maxN = Math.max(maxN, Math.abs(v.x), Math.abs(v.y));
      }
      if (maxN < 0.0001) break;
      const k = maxN / 0.88;
      if (Math.abs(k - 1) < 0.005) break;
      d *= k;
    }
    baseDist = d * 1.07;
    camera.near = Math.max(0.01, d * 0.05);
    camera.far = d * 6;
    camera.updateProjectionMatrix();
  }

  function renderMask() {
    if (!model) return;
    const prevAuto = renderer.autoClear;
    scene.overrideMaterial = maskMat;
    if (shadowPlane) shadowPlane.visible = false;
    if (contact) contact.visible = false;
    renderer.setRenderTarget(maskRT);
    renderer.setClearColor(0x000000, 0);
    renderer.clear();
    renderer.render(scene, camera);
    renderer.setRenderTarget(null);
    scene.overrideMaterial = null;
    if (shadowPlane) shadowPlane.visible = true;
    if (contact) contact.visible = true;
    renderer.autoClear = prevAuto;
  }

  function resize() {
    const w = canvas.clientWidth || 1;
    const h = canvas.clientHeight || 1;
    renderer.setSize(w, h, false);
    composer.setSize(w, h);
    maskRT.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    if (model) fitCamera();
  }

  /* ---------------- 加载 GLB ---------------- */
  const loader = new GLTFLoader();
  loader.load(opts.url || 'assets/models/juke-amp.glb', (gltf) => {
    if (api.failed) return;
    model = gltf.scene;
    const box = new THREE.Box3().setFromObject(model);
    const center = box.getCenter(new THREE.Vector3());
    size = box.getSize(new THREE.Vector3());

    model.position.sub(center);       // 以几何中心为原点

    model.traverse((o) => {
      if (!o.isMesh) return;
      o.castShadow = true;
      o.receiveShadow = true;
      const m = o.material;
      if (m) {
        m.envMapIntensity = 1.5;
        if ('clearcoat' in m && m.clearcoat === undefined) m.clearcoat = 0;
      }
    });

    pivot = new THREE.Group();
    pivot.add(model);
    scene.add(pivot);
    scene.updateMatrixWorld(true);
    buildParts();

    /* 地面：影子承接面 + 软接触阴影 */
    const floorY = -size.y / 2 - 0.002;
    shadowPlane = new THREE.Mesh(
      new THREE.PlaneGeometry(size.x * 2.4, size.z * 2.6),
      new THREE.ShadowMaterial({ color: 0x000000, opacity: 0.34 })
    );
    shadowPlane.rotation.x = -Math.PI / 2;
    shadowPlane.position.y = floorY;
    shadowPlane.receiveShadow = true;
    scene.add(shadowPlane);

    /* 径向渐变接触阴影（在阴影贴图上再补一层柔化的落地感） */
    const cc = document.createElement('canvas');
    cc.width = 512; cc.height = 256;
    const cx = cc.getContext('2d');
    const grd = cx.createRadialGradient(256, 128, 16, 256, 128, 250);
    grd.addColorStop(0, 'rgba(0,0,0,0.55)');
    grd.addColorStop(0.55, 'rgba(0,0,0,0.28)');
    grd.addColorStop(1, 'rgba(0,0,0,0)');
    cx.fillStyle = grd;
    cx.fillRect(0, 0, 512, 256);
    const ccTex = new THREE.CanvasTexture(cc);
    contact = new THREE.Mesh(
      new THREE.PlaneGeometry(size.x * 1.35, size.z * 1.45),
      new THREE.MeshBasicMaterial({ map: ccTex, transparent: true, depthWrite: false, opacity: 0.9 })
    );
    contact.rotation.x = -Math.PI / 2;
    contact.position.y = floorY - 0.0005;
    scene.add(contact);

    resize();
    api.ready = true;
    api.model = model;
    if (opts.onReady) opts.onReady();
    kick();
  }, undefined, (err) => {
    api.failed = true;
    if (opts.onFail) opts.onFail(err);
  });

  /* ---------------- 滚动 → 模型顺时针转 60°，镜头从 hero 视角对到旋钮/按键 ---------------- */
  let scrollTarget = 0, scrollCur = 0;
  const lookCur = new THREE.Vector3().copy(LOOK_HERO);
  const listenEl = document.getElementById('listen');
  function readScroll() {
    const base = Math.max(1, (listenEl && listenEl.offsetTop) || window.innerHeight || 1);
    scrollTarget = Math.max(0, Math.min(1, window.scrollY / base));
  }
  window.addEventListener('scroll', readScroll, { passive: true });
  window.addEventListener('resize', readScroll);
  readScroll();

  /* ---------------- 主循环 ---------------- */
  let raf = 0;
  let running = false;
  let t0 = performance.now();
  let lastFrame = 0;
  let visible = true;

  function frame(now) {
    if (!running) return;
    const dt = lastFrame ? Math.min(0.5, (now - lastFrame) / 1000) : 0.016;
    lastFrame = now;
    /* 时间常数 ~0.29s 的指数平滑 + easeOutCubic：稳定的非线性过渡，无呼吸摆动、无缩放 */
    scrollCur += (scrollTarget - scrollCur) * (1 - Math.exp(-dt * 3.5));

    if (model) {
      const sc = Math.max(0, Math.min(1, scrollCur));
      const eased = 1 - Math.pow(1 - sc, 3);
      pivot.rotation.y = eased * YAW_LISTEN;
      lookCur.copy(LOOK_HERO).lerp(LOOK_LISTEN, eased);
      camera.position.set(0, Math.sin(ELEV) * baseDist, Math.cos(ELEV) * baseDist);
      camera.lookAt(lookCur);
      updateParts(dt);
      renderMask();
      composer.render();
    }
    raf = requestAnimationFrame(frame);
  }


  function kick() {
    if (running) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      /* 只画一帧 */
      renderMask();
      composer.render();
      return;
    }
    running = true;
    t0 = performance.now();
    raf = requestAnimationFrame(frame);
  }
  function halt() { running = false; if (raf) cancelAnimationFrame(raf); raf = 0; }

  if ('IntersectionObserver' in window) {
    new IntersectionObserver((entries) => {
      visible = entries[0].isIntersecting;
      if (visible) kick(); else halt();
    }, { threshold: 0.01 }).observe(canvas);
  }

  window.addEventListener('resize', resize);
  resize();

  /* ---------------- 主题 ---------------- */
  api.setTheme = function (isLight) {
    if (isLight) {
      /* 亮色：柔、亮、少对比 —— 奶油底上的产品图 */
      scene.environmentIntensity = 0.95;
      renderer.toneMappingExposure = 1.0;
      key.intensity = 1.2;
      rim.intensity = 0.6;
      fill.intensity = 0.2;
      top.intensity = 5;
      finalPass.uniforms.uGlowColor.value.set(0x8c5312);
      finalPass.uniforms.uGlowStrength.value = 0.14;
      finalPass.uniforms.uContrast.value = 1.06;
      finalPass.uniforms.uShadowStrength.value = 0.34;
    } else {
      /* 暗色：深底 + 强高光 */
      scene.environmentIntensity = 0.45;
      renderer.toneMappingExposure = 0.95;
      key.intensity = 2.4;
      rim.intensity = 2.0;
      fill.intensity = 0.08;
      top.intensity = 9;
      finalPass.uniforms.uGlowColor.value.set(0xe8a33d);
      finalPass.uniforms.uGlowStrength.value = 0.32;
      finalPass.uniforms.uContrast.value = 1.18;
      finalPass.uniforms.uShadowStrength.value = 0.55;
    }
  };

  api._debug = { renderer: renderer, scene: scene, camera: camera, composer: composer, gtao: gtao, bloom: bloom, parts: parts };

  api.dispose = function () {
    halt();
    window.removeEventListener('resize', resize);
  };

  return api;
}

window.JukeHero3D = { mount };
