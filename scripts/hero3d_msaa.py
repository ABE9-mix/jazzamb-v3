# -*- coding: utf-8 -*-
"""抗锯齿：composer 用 4x MSAA 渲染目标 + 1x 屏也超采样到 1.5x。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

old_dpr = "  const dpr = Math.min(window.devicePixelRatio || 1, 2);\n  renderer.setPixelRatio(dpr);"
new_dpr = ("  /* 1x 屏也超采样到 1.5x（高光带在掠射角下容易锯齿）；高分屏仍封顶 2x */\n"
           "  const dpr = Math.min(2, Math.max(1.5, window.devicePixelRatio || 1));\n"
           "  renderer.setPixelRatio(dpr);")
assert old_dpr in s
s = s.replace(old_dpr, new_dpr, 1)

old_composer = "  const composer = new EffectComposer(renderer);\n  composer.setPixelRatio(dpr);"
new_composer = ("  /* 合成链的离屏目标开 4x MSAA：WebGLRenderer 的 antialias 只作用于默认帧缓冲，\n"
                "     EffectComposer 的 RT 默认没有 MSAA */\n"
                "  const msaaRT = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 });\n"
                "  const composer = new EffectComposer(renderer, msaaRT);\n"
                "  composer.setPixelRatio(dpr);")
assert old_composer in s
s = s.replace(old_composer, new_composer, 1)

p.write_text(s, encoding="utf-8")
print("MSAA + supersample applied")
