# -*- coding: utf-8 -*-
"""hero3d：非预乘 alpha + 最终合成 pass（与网页背景渐变衔接的光晕/对比）+ 指针改挂 window。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

# 1) 非预乘 alpha：否则 alpha=0 的地方仍会叠加颜色（背景矩形底）
old = "renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' });"
new = "renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, premultipliedAlpha: false, powerPreference: 'high-performance' });"
assert old in s
s = s.replace(old, new, 1)

# 2) 最终合成 pass：光晕向边缘衰减（与网页背景渐变过渡）+ 轻微 S 对比
old_tail = "  composer.addPass(new OutputPass());\n"
new_tail = """  composer.addPass(new OutputPass());

  /* 最终合成：
     · 光晕（网页强调色）在画布中心最强，向四边衰减到 0 —— 与网页背景渐变过渡，看不到矩形边界
     · 轻微 S 曲线拉一点材质对比度 */
  const finalPass = new ShaderPass({
    uniforms: {
      tDiffuse: { value: null },
      uGlowColor: { value: new THREE.Color(0xe8a33d) },
      uGlowStrength: { value: 0.26 },
      uContrast: { value: 1.06 }
    },
    vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4( position, 1.0 ); }',
    fragmentShader: [
      'uniform sampler2D tDiffuse;',
      'uniform vec3 uGlowColor;',
      'uniform float uGlowStrength;',
      'uniform float uContrast;',
      'varying vec2 vUv;',
      'void main() {',
      '  vec4 c = texture2D( tDiffuse, vUv );',
      '  c.rgb = clamp( ( c.rgb - 0.5 ) * uContrast + 0.5, 0.0, 1.0 );',
      '  vec2 q = ( vUv - 0.5 ) * vec2( 1.12, 1.62 );',
      '  float glow = exp( -dot( q, q ) * 6.0 ) * uGlowStrength;',
      '  vec3 rgb = mix( uGlowColor, c.rgb, c.a );',
      '  float alpha = c.a + ( 1.0 - c.a ) * glow;',
      '  gl_FragColor = vec4( rgb, clamp( alpha, 0.0, 1.0 ) );',
      '}'
    ].join('\\n')
  });
  composer.addPass(finalPass);
"""
assert old_tail in s
s = s.replace(old_tail, new_tail, 1)

# 3) setTheme 里补上光晕参数 + 对比度
old_theme = """  api.setTheme = function (isLight) {
    if (isLight) {
      scene.environmentIntensity = 1.05;
      renderer.toneMappingExposure = 0.95;
    } else {
      scene.environmentIntensity = 1.0;
      renderer.toneMappingExposure = 1.0;
    }
  };"""
new_theme = """  api.setTheme = function (isLight) {
    if (isLight) {
      scene.environmentIntensity = 1.05;
      renderer.toneMappingExposure = 0.95;
      finalPass.uniforms.uGlowColor.value.set(0x8c5312);
      finalPass.uniforms.uGlowStrength.value = 0.16;
      finalPass.uniforms.uContrast.value = 1.04;
    } else {
      scene.environmentIntensity = 1.0;
      renderer.toneMappingExposure = 1.0;
      finalPass.uniforms.uGlowColor.value.set(0xe8a33d);
      finalPass.uniforms.uGlowStrength.value = 0.26;
      finalPass.uniforms.uContrast.value = 1.06;
    }
  };"""
assert old_theme in s
s = s.replace(old_theme, new_theme, 1)

# 4) 指针视差：canvas 现在 pointer-events:none，改挂 window
old_ptr = """  const pointer = { x: 0, y: 0 };
  const cur = { x: 0, y: 0 };
  canvas.addEventListener('pointermove', (e) => {
    const r = canvas.getBoundingClientRect();
    pointer.x = Math.max(-1, Math.min(1, ((e.clientX - r.left) / r.width) * 2 - 1));
    pointer.y = Math.max(-1, Math.min(1, ((e.clientY - r.top) / r.height) * 2 - 1));
  });
  canvas.addEventListener('pointerleave', () => { pointer.x = 0; pointer.y = 0; });"""
new_ptr = """  const pointer = { x: 0, y: 0 };
  const cur = { x: 0, y: 0 };
  window.addEventListener('pointermove', (e) => {
    const r = canvas.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const nx = ((e.clientX - r.left) / r.width) * 2 - 1;
    const ny = ((e.clientY - r.top) / r.height) * 2 - 1;
    if (Math.abs(nx) > 1.4 || Math.abs(ny) > 1.4) { pointer.x = 0; pointer.y = 0; return; }
    pointer.x = Math.max(-1, Math.min(1, nx));
    pointer.y = Math.max(-1, Math.min(1, ny));
  });"""
assert old_ptr in s
s = s.replace(old_ptr, new_ptr, 1)

p.write_text(s, encoding="utf-8")
print("hero3d: premultipliedAlpha false + final glow pass + window pointer")
