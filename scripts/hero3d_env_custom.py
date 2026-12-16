# -*- coding: utf-8 -*-
"""把 RoomEnvironment 换成「跟网页同源」的自建环境光场景，并加大材质对比。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

# 1) 引入：去掉 RoomEnvironment，改成自建
s = s.replace("import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';\n", "")

old_env = """  /* ---------------- 环境光：PMREM RoomEnvironment ---------------- */
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envRT = pmrem.fromScene(new RoomEnvironment(), 0.04);
  scene.environment = envRT.texture;
  scene.environmentIntensity = 0.9;"""
new_env = """  /* ---------------- 环境光：自建环境场景（网页同源配色） ----------------
     深底 #0B0E12、强调色琥珀 #E8A33D、冷灰蓝 #9AA7B8 —— 金属反射里带的就是这一套颜色 */
  function buildEnvScene() {
    const env = new THREE.Scene();
    env.background = new THREE.Color(0x05070a);
    const plane = new THREE.PlaneGeometry(1, 1);
    const panel = (hex, power, w, h, pos) => {
      const mat = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
      mat.color.set(hex).multiplyScalar(power);
      const mesh = new THREE.Mesh(plane, mat);
      mesh.scale.set(w, h, 1);
      mesh.position.set(pos[0], pos[1], pos[2]);
      mesh.lookAt(0, 0, 0);
      env.add(mesh);
      return mesh;
    };
    panel(0xfff3e0, 2.4, 9, 5, [0, 6, 0.5]);          // 顶：暖白柔光箱
    panel(0xe8a33d, 3.2, 4.5, 3.2, [-5.5, 1.2, 1.5]);  // 左：网页强调色琥珀
    panel(0x9aa7b8, 1.0, 4.5, 3.2, [5.5, 1.2, 1.2]);  // 右：网页冷灰蓝
    panel(0xffffff, 2.2, 7, 0.6, [0, 2.5, -5]);       // 后：细长白条（勾边）
    panel(0xffe6c0, 0.35, 6, 3, [0, 0.5, 6]);         // 前：微弱补光
    return env;
  }
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envRT = pmrem.fromScene(buildEnvScene(), 0.04);
  scene.environment = envRT.texture;
  scene.environmentIntensity = 1.0;"""
assert old_env in s
s = s.replace(old_env, new_env, 1)

# 2) setTheme 的数值跟新灯位对齐（原先会覆写成旧值）
s = s.replace("""  api.setTheme = function (isLight) {
    if (isLight) {
      scene.environmentIntensity = 0.95;
      renderer.toneMappingExposure = 1.02;
      rim.intensity = 1.6;
    } else {
      scene.environmentIntensity = 0.9;
      renderer.toneMappingExposure = 1.12;
      rim.intensity = 2.4;
    }
  };""", """  api.setTheme = function (isLight) {
    if (isLight) {
      scene.environmentIntensity = 1.05;
      renderer.toneMappingExposure = 0.95;
    } else {
      scene.environmentIntensity = 1.0;
      renderer.toneMappingExposure = 1.0;
    }
  };""")

# 3) 材质对比：金属环境反射强度加大
s = s.replace("m.envMapIntensity = 1.15;", "m.envMapIntensity = 1.5;")

p.write_text(s, encoding="utf-8")
print("env scene built; setTheme fixed")
