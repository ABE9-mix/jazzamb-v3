# -*- coding: utf-8 -*-
from pathlib import Path
p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")
s = s.replace("vec2 s = ( vUv - vec2( 0.5, 0.185 ) ) / vec2( 0.45, 0.085 );",
              "vec2 s = ( vUv - vec2( 0.5, 0.160 ) ) / vec2( 0.475, 0.105 );")
s = s.replace("float sh = pow( clamp( 1.0 - length( s ), 0.0, 1.0 ), 1.6 ) * uShadowStrength;",
              "float sh = pow( clamp( 1.0 - length( s ), 0.0, 1.0 ), 1.35 ) * uShadowStrength;")
s = s.replace("uShadowStrength: { value: 0.52 }", "uShadowStrength: { value: 0.55 }")
s = s.replace("finalPass.uniforms.uShadowStrength.value = 0.30;", "finalPass.uniforms.uShadowStrength.value = 0.34;")
s = s.replace("finalPass.uniforms.uShadowStrength.value = 0.52;", "finalPass.uniforms.uShadowStrength.value = 0.55;")
p.write_text(s, encoding="utf-8")
print("shadow ellipse tuned")
