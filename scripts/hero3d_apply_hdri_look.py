# -*- coding: utf-8 -*-
"""HDRI 定稿：暗色用实验 C 参数，亮色单独一套（柔、亮、少对比）。setTheme 完整切换。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

s = s.replace("renderer.toneMappingExposure = 0.98;\n  renderer.shadowMap.enabled = true;",
              "renderer.toneMappingExposure = 0.95;\n  renderer.shadowMap.enabled = true;")
s = s.replace("const key = new THREE.DirectionalLight(0xfff1dc, 1.6);", "const key = new THREE.DirectionalLight(0xfff1dc, 2.4);")
s = s.replace("const rim = new THREE.DirectionalLight(0xe8a33d, 1.6);", "const rim = new THREE.DirectionalLight(0xe8a33d, 2.0);")
s = s.replace("const fill = new THREE.DirectionalLight(0xbfd4ff, 0.12);", "const fill = new THREE.DirectionalLight(0xbfd4ff, 0.08);")
s = s.replace("const top = new THREE.SpotLight(0xffffff, 7, 18, 0.55, 1.0, 0);", "const top = new THREE.SpotLight(0xffffff, 9, 18, 0.55, 1.0, 0);")
s = s.replace("scene.environmentIntensity = 0.82;\n\n  /* ---------------- 灯 ---------------- */",
              "scene.environmentIntensity = 0.45;\n\n  /* ---------------- 灯 ---------------- */")
s = s.replace("uGlowStrength: { value: 0.32 },\n      uContrast: { value: 1.10 }",
              "uGlowStrength: { value: 0.32 },\n      uContrast: { value: 1.18 }")

old_theme = """  api.setTheme = function (isLight) {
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
new_theme = """  api.setTheme = function (isLight) {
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
    }
  };"""
assert old_theme in s
s = s.replace(old_theme, new_theme, 1)

p.write_text(s, encoding="utf-8")
print("HDRI final look applied")
