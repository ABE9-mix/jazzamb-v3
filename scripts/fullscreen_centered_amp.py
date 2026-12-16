# -*- coding: utf-8 -*-
"""全屏 three.js 画布：模型居中、占屏约 2/3；去掉橙色光晕与地面阴影；去掉 slot/flow。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:110]
    s = s.replace(old, new, count)


# ---------------------------------------------------------------- CSS
rep("    --amp-w:min(1080px,78vw);\n", "")

rep("""  /* 模型主体（右侧，出血压边）：hero 的落位 */
  .hero-amp{position:absolute;right:-90px;top:50%;z-index:2;margin:0;pointer-events:none;
    transform:translateY(-50%);width:var(--amp-w);aspect-ratio:16/6.4}
  .hero-amp-poster{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;transition:opacity .6s ease}
  .hero-amp.live .hero-amp-poster{opacity:0}
""", "")

rep("""  /* ---------- 全局唯一模型画布：fixed 层 ---------- */
  #ampCanvas{position:fixed;left:0;top:0;width:var(--amp-w);height:calc(var(--amp-w)/2.5);z-index:2;
    pointer-events:none;opacity:0;will-change:transform;transition:opacity .35s ease}""",
"""  /* ---------- 全局唯一模型画布：铺满整屏的 fixed 层（模型始终位于画面中间） ---------- */
  #ampCanvas{position:fixed;left:0;top:0;width:100vw;height:100vh;z-index:2;
    pointer-events:none;opacity:0;will-change:opacity;transition:opacity .25s ease}""")

rep("  .listen-amp-slot{position:absolute;right:-90px;top:50%;transform:translateY(-50%);width:var(--amp-w);aspect-ratio:16/6.4;pointer-events:none}\n", "")

# 响应式
rep("    .hero-amp{position:relative;right:auto;top:auto;transform:none;width:var(--amp-w);order:2;margin:22px auto 6px}\n", "")
rep("    .listen-amp-slot{position:relative;right:auto;top:auto;transform:none;width:var(--amp-w);margin:22px auto 0}\n", "")
rep("    :root{--amp-w:88vw}\n", "")

# ---------------------------------------------------------------- HTML
rep("""      <figure class="hero-amp" id="heroAmp" role="img" aria-label="Juke Concept-01 自动合成器功放">
        <img class="hero-amp-poster" src="assets/img/hero-amp-poster.webp" alt="" aria-hidden="true">
      </figure>

""", "")
rep("""    <div class="listen-amp-slot" id="listenAmpSlot" aria-hidden="true"></div>
""", "")

# ---------------------------------------------------------------- JS：删掉 flow 位移（全屏画布不需要）
i = s.find("/* 模型跨 hero → 试听：同一张 fixed 画布只做位移（不缩放）；旋转/对焦由模块按滚动进度完成 */")
j = s.find("/* hero 左侧 demo UI 的音量 / 播放 / 气氛 → 右侧模型的旋钮、灯条、按键 */", i)
assert i != -1 and j > i
s = s[:i] + s[j:]

p.write_text(s, encoding="utf-8")
print("index.html: fullscreen canvas, removed slot/flow/poster")

# ================================================================ hero3d-entry.js
h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
t = h.read_text(encoding="utf-8")


def hrep(old, new, count=1):
    global t
    assert old in t, "MISSING(hero3d): " + old[:110]
    t = t.replace(old, new, count)


# 1) 顶部常量：去掉 LOOK 插值
hrep("""const YAW_LISTEN = -60 * Math.PI / 180;            /* 顺时针（俯视）60° */
const LOOK_HERO = new THREE.Vector3(0.06, 0.0, 0.10);   /* hero：看向旋钮/按键一带 */
/* 旋钮 + 按键带中心（模型本地坐标）；转到试听后镜头对上它 */
const OP_CENTER = new THREE.Vector3(0.095, 0.02, 0.32);
const LOOK_LISTEN = new THREE.Vector3(
  OP_CENTER.x * Math.cos(YAW_LISTEN) + OP_CENTER.z * Math.sin(YAW_LISTEN),
  OP_CENTER.y,
  -OP_CENTER.x * Math.sin(YAW_LISTEN) + OP_CENTER.z * Math.cos(YAW_LISTEN)
);""",
"""const YAW_LISTEN = -60 * Math.PI / 180;            /* 顺时针（俯视）60° */""")

# 2) finalPass：只保留材质对比度，去掉橙色光晕与地面阴影
old_final_start = t.find("  /* 最终合成：")
old_final_end = t.find("  composer.addPass(finalPass);", old_final_start) + len("  composer.addPass(finalPass);")
assert old_final_start != -1 and old_final_end > old_final_start
new_final = """  /* 最终合成：只输出模型本身（无光晕、无地面阴影），轻微 S 曲线拉材质对比度 */
  const finalPass = new ShaderPass({
    uniforms: {
      tDiffuse: { value: null },
      uContrast: { value: 1.18 }
    },
    vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 ); }',
    fragmentShader: [
      'uniform sampler2D tDiffuse;',
      'uniform float uContrast;',
      'varying vec2 vUv;',
      'void main() {',
      '  vec4 c = texture2D( tDiffuse, vUv );',
      '  c.rgb = clamp( ( c.rgb - 0.5 ) * uContrast + 0.5, 0.0, 1.0 );',
      '  gl_FragColor = vec4( c.rgb, c.a );',
      '}'
    ].join('\\n')
  });
  composer.addPass(finalPass);"""
t = t[:old_final_start] + new_final + t[old_final_end:]

# 3) 相机取景：目标 2/3 屏宽；不额外拉远
hrep("/* 用包围盒 8 个角算相机距离：让模型投影占 NDC 的 ~88% */",
     "/* 用包围盒 8 个角算相机距离：让模型投影约占屏宽 2/3（NDC 0.67） */")
hrep("      const k = maxN / 0.88;", "      const k = maxN / 0.67;")
hrep("    baseDist = d * 1.07;", "    baseDist = d;")

# 4) 去掉地面阴影/接触阴影（模型后面那层阴影）
i = t.find("    /* 地面：影子承接面 + 软接触阴影 */")
j = t.find("    resize();\n    api.ready = true;", i)
assert i != -1 and j > i
t = t[:i] + t[j:]

hrep("  let shadowPlane = null;\n  let contact = null;\n", "")
hrep("""    if (shadowPlane) shadowPlane.visible = false;
    if (contact) contact.visible = false;
""", "")
hrep("""    if (shadowPlane) shadowPlane.visible = true;
    if (contact) contact.visible = true;
""", "")

# 5) setTheme：去掉光晕/阴影参数
hrep("""      finalPass.uniforms.uGlowColor.value.set(0x8c5312);
      finalPass.uniforms.uGlowStrength.value = 0.14;
      finalPass.uniforms.uContrast.value = 1.06;
      finalPass.uniforms.uShadowStrength.value = 0.34;""",
"""      finalPass.uniforms.uContrast.value = 1.06;""")
hrep("""      finalPass.uniforms.uGlowColor.value.set(0xe8a33d);
      finalPass.uniforms.uGlowStrength.value = 0.32;
      finalPass.uniforms.uContrast.value = 1.18;
      finalPass.uniforms.uShadowStrength.value = 0.55;""",
"""      finalPass.uniforms.uContrast.value = 1.18;""")

# 6) 滚动：进度 + 离开试听段后画布淡出
hrep("""  let scrollTarget = 0, scrollCur = 0;
  const lookCur = new THREE.Vector3().copy(LOOK_HERO);
  const listenEl = document.getElementById('listen');
  function readScroll() {
    const base = Math.max(1, (listenEl && listenEl.offsetTop) || window.innerHeight || 1);
    scrollTarget = Math.max(0, Math.min(1, window.scrollY / base));
  }""",
"""  let scrollTarget = 0, scrollCur = 0, canvasAlpha = -1;
  const listenEl = document.getElementById('listen');
  function readScroll() {
    const base = Math.max(1, (listenEl && listenEl.offsetTop) || window.innerHeight || 1);
    scrollTarget = Math.max(0, Math.min(1, window.scrollY / base));
    /* 全屏画布：滚出试听段后淡出，免得挡住后面的内容 */
    if (listenEl) {
      const bottom = listenEl.offsetTop + listenEl.offsetHeight;
      const a = 1 - Math.max(0, Math.min(1, (window.scrollY - (bottom - window.innerHeight * 0.9)) / (window.innerHeight * 0.35)));
      if (Math.abs(a - canvasAlpha) > 0.002) {
        canvasAlpha = a;
        canvas.style.opacity = a.toFixed(3);
      }
    }
  }""")

# 7) frame：镜头回到模型中心（居中），不再 lookCur 插值
hrep("""      pivot.rotation.y = eased * YAW_LISTEN;
      lookCur.copy(LOOK_HERO).lerp(LOOK_LISTEN, eased);
      camera.position.set(0, Math.sin(ELEV) * baseDist, Math.cos(ELEV) * baseDist);
      camera.lookAt(lookCur);""",
"""      pivot.rotation.y = eased * YAW_LISTEN;
      camera.position.set(0, Math.sin(ELEV) * baseDist, Math.cos(ELEV) * baseDist);
      camera.lookAt(0, 0, 0);""")

h.write_text(t, encoding="utf-8")
print("hero3d-entry: fullscreen-centered fit 0.67, no glow/shadow, fade-out, no look offset")
