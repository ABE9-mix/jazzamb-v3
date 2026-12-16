# -*- coding: utf-8 -*-
"""把对比度实验里选的 v3 参数写回源码（灯 / 环境 / 对比度 / 光晕）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

s = s.replace("renderer.toneMappingExposure = 1.0;\n  renderer.shadowMap.enabled = true;",
              "renderer.toneMappingExposure = 0.98;\n  renderer.shadowMap.enabled = true;")
s = s.replace("const key = new THREE.DirectionalLight(0xfff1dc, 1.25);", "const key = new THREE.DirectionalLight(0xfff1dc, 1.6);")
s = s.replace("const rim = new THREE.DirectionalLight(0xe8a33d, 0.9);", "const rim = new THREE.DirectionalLight(0xe8a33d, 1.6);")
s = s.replace("const fill = new THREE.DirectionalLight(0xbfd4ff, 0.25);", "const fill = new THREE.DirectionalLight(0xbfd4ff, 0.12);")
s = s.replace("const top = new THREE.SpotLight(0xffffff, 5, 18, 0.55, 1.0, 0);", "const top = new THREE.SpotLight(0xffffff, 7, 18, 0.55, 1.0, 0);")
s = s.replace("scene.environmentIntensity = 1.0;\n\n  /* ---------------- 灯 ---------------- */",
              "scene.environmentIntensity = 0.82;\n\n  /* ---------------- 灯 ---------------- */")
s = s.replace("uGlowStrength: { value: 0.26 },\n      uContrast: { value: 1.06 }",
              "uGlowStrength: { value: 0.32 },\n      uContrast: { value: 1.10 }")

old_theme = """  api.setTheme = function (isLight) {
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
new_theme = """  api.setTheme = function (isLight) {
    if (isLight) {
      scene.environmentIntensity = 0.95;
      renderer.toneMappingExposure = 0.94;
      finalPass.uniforms.uGlowColor.value.set(0x8c5312);
      finalPass.uniforms.uGlowStrength.value = 0.16;
      finalPass.uniforms.uContrast.value = 1.07;
    } else {
      scene.environmentIntensity = 0.82;
      renderer.toneMappingExposure = 0.98;
      finalPass.uniforms.uGlowColor.value.set(0xe8a33d);
      finalPass.uniforms.uGlowStrength.value = 0.32;
      finalPass.uniforms.uContrast.value = 1.10;
    }
  };"""
assert old_theme in s
s = s.replace(old_theme, new_theme, 1)

p.write_text(s, encoding="utf-8")
print("v3 lighting written back")
