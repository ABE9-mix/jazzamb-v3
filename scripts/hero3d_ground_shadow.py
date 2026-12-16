# -*- coding: utf-8 -*-
"""最终合成 pass 加「带透明度的地面阴影」：椭圆软阴影，轴对屏幕，alpha < 1 所以横幅文字仍能透出。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
s = p.read_text(encoding="utf-8")

old_frag = """      'uniform sampler2D tDiffuse;',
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
      '}'"""

new_frag = """      'uniform sampler2D tDiffuse;',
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
      '  vec2 s = ( vUv - vec2( 0.5, 0.185 ) ) / vec2( 0.45, 0.085 );',
      '  float sh = pow( clamp( 1.0 - length( s ), 0.0, 1.0 ), 1.6 ) * uShadowStrength;',
      '  vec3 p1 = uGlowColor * glow * ( 1.0 - sh );',
      '  float a1 = sh + glow * ( 1.0 - sh );',
      '  float af = c.a + a1 * ( 1.0 - c.a );',
      '  vec3 pf = c.rgb * c.a + p1 * ( 1.0 - c.a );',
      '  vec3 rgb = pf / max( af, 1e-4 );',
      '  gl_FragColor = vec4( rgb, clamp( af, 0.0, 1.0 ) );',
      '}'"""
assert old_frag in s
s = s.replace(old_frag, new_frag, 1)

s = s.replace("uGlowStrength: { value: 0.32 },\n      uContrast: { value: 1.18 }",
              "uGlowStrength: { value: 0.32 },\n      uContrast: { value: 1.18 },\n      uShadowStrength: { value: 0.52 }", 1)

s = s.replace("      finalPass.uniforms.uContrast.value = 1.06;\n    } else {",
              "      finalPass.uniforms.uContrast.value = 1.06;\n      finalPass.uniforms.uShadowStrength.value = 0.30;\n    } else {")
s = s.replace("      finalPass.uniforms.uContrast.value = 1.18;\n    }\n  };",
              "      finalPass.uniforms.uContrast.value = 1.18;\n      finalPass.uniforms.uShadowStrength.value = 0.52;\n    }\n  };")

p.write_text(s, encoding="utf-8")
print("ground shadow added to final pass")
