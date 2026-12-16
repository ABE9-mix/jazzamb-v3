# -*- coding: utf-8 -*-
"""hero3d：加 alpha 掩膜修复（bloom 加性混合污染透明度）+ 灯光降曝。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

# 1) import ShaderPass
s = s.replace(
    "import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js';",
    "import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js';\n"
    "import { ShaderPass } from 'three/examples/jsm/postprocessing/ShaderPass.js';", 1)

# 2) 灯光降曝
s = s.replace("const key = new THREE.DirectionalLight(0xfff1dc, 2.6);", "const key = new THREE.DirectionalLight(0xfff1dc, 1.25);")
s = s.replace("const rim = new THREE.DirectionalLight(0xe8a33d, 2.4);", "const rim = new THREE.DirectionalLight(0xe8a33d, 0.9);")
s = s.replace("const fill = new THREE.DirectionalLight(0xbfd4ff, 0.7);", "const fill = new THREE.DirectionalLight(0xbfd4ff, 0.25);")
s = s.replace("const top = new THREE.SpotLight(0xffffff, 30, 18, 0.55, 1.0, 0);", "const top = new THREE.SpotLight(0xffffff, 5, 18, 0.55, 1.0, 0);")
s = s.replace("renderer.toneMappingExposure = 1.12;\n  renderer.shadowMap.enabled = true;",
              "renderer.toneMappingExposure = 1.0;\n  renderer.shadowMap.enabled = true;")

# 3) bloom 参数 + alpha 掩膜修复 pass
old = "const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.32, 0.55, 0.86);\n  composer.addPass(bloom);\n\n  composer.addPass(new OutputPass());"
new = """const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.22, 0.5, 0.9);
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

  composer.addPass(new OutputPass());"""
assert old in s
s = s.replace(old, new, 1)

# 4) 外层变量 + 加载回调里的 shadowPlane/contact 改为可隐藏
s = s.replace("  let model = null;\n  let pivot = null;", "  let model = null;\n  let pivot = null;\n  let shadowPlane = null;\n  let contact = null;", 1)
s = s.replace("    const shadowPlane = new THREE.Mesh(", "    shadowPlane = new THREE.Mesh(", 1)
s = s.replace("    const contact = new THREE.Mesh(", "    contact = new THREE.Mesh(", 1)

# 5) renderMask 函数 + composer.render 前先渲染掩膜
s = s.replace("  function resize() {\n    const w = canvas.clientWidth || 1;", """  function renderMask() {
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
    const w = canvas.clientWidth || 1;""", 1)

s = s.replace("    renderer.setSize(w, h, false);\n    composer.setSize(w, h);",
              "    renderer.setSize(w, h, false);\n    composer.setSize(w, h);\n    maskRT.setSize(w, h);", 1)

s = s.replace("      pivot.position.y = Math.sin(t * 0.75) * 0.006;\n      composer.render();",
              "      pivot.position.y = Math.sin(t * 0.75) * 0.006;\n      renderMask();\n      composer.render();", 1)

s = s.replace("    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {\n      /* 只画一帧 */\n      composer.render();\n      return;\n    }",
              "    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {\n      /* 只画一帧 */\n      renderMask();\n      composer.render();\n      return;\n    }", 1)

p.write_text(s, encoding="utf-8")
print("hero3d: alpha mask + light dial done")
