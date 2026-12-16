# -*- coding: utf-8 -*-
"""环境光改为 HDRI（Poly Haven studio_small_08 · CC0），替换手搭的 env scene。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

# import
old_imp = "import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';"
new_imp = old_imp + "\nimport { RGBELoader } from 'three/examples/jsm/loaders/RGBELoader.js';"
assert old_imp in s and 'RGBELoader' not in s
s = s.replace(old_imp, new_imp, 1)

i = s.find("/* ---------------- 环境光：自建环境场景")
j = s.find("/* ---------------- 灯 ---------------- */")
assert i != -1 and j > i

new_block = """/* ---------------- 环境光：Poly Haven HDRI（studio_small_08，CC0） ----------------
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
  scene.environmentIntensity = 0.82;

  """
s = s[:i] + new_block + s[j:]

p.write_text(s, encoding="utf-8")
print("HDRI env wired")
