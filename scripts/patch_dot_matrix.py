# -*- coding: utf-8 -*-
"""频谱改成网点阵列：48 列 × N 行，点亮高度 = 电平；去掉待机小球、柱体与倒影。

同时改 EXE（web/templates/player.html）与网页 demo（docs/demo/index.html）。
"""
from pathlib import Path

NEW_DRAW = '''  function drawSpectrum(now) {
    if (!spectrum.ctx || !spectrum.width || !spectrum.height || state.screen !== 'now') return;
    const ctx = spectrum.ctx, width = spectrum.width, height = spectrum.height;
    const elapsed = spectrum.last ? Math.min(0.1, (now - spectrum.last) / 1000) : 0.016;
    spectrum.last = now;
    ctx.setTransform(spectrum.dpr, 0, 0, spectrum.dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const running = !!state.running;
    const COLS = 48;
    for (let i = 0; i < COLS; i++) {
      const goal = running ? spectrum.target[i] : 0;
      const factor = goal > spectrum.current[i]
        ? 1 - Math.pow(1 - 0.32, elapsed * 60)
        : 1 - Math.pow(1 - 0.055, elapsed * 60);
      spectrum.current[i] += (goal - spectrum.current[i]) * Math.max(0, Math.min(1, factor));
    }

    /* 网点阵列：48 列 × N 行，点亮高度 = 该频段电平；未点亮为暗点，待机即整片暗点 */
    const gapR = 0.5;
    const d = Math.max(2, width / (COLS + (COLS - 1) * gapR));
    const pitch = d * (1 + gapR);
    const rows = Math.max(6, Math.min(20, Math.floor((height - 6) / pitch)));
    const gridW = COLS * pitch - d * gapR;
    const gridH = rows * pitch - d * gapR;
    const ox = (width - gridW) / 2;
    const oy = height - gridH - 3;
    const rgb = accentRgb();
    const r = d / 2;

    for (let c = 0; c < COLS; c++) {
      const lit = spectrum.current[c] * rows;
      const x = ox + c * pitch + r;
      for (let k = 0; k < rows; k++) {
        const y = oy + gridH - r - k * pitch;
        const isLit = k + 0.5 <= lit;
        const alpha = isLit ? (k + 1 > lit - 0.5 ? 1 : 0.82) : 0.07;
        ctx.fillStyle = 'rgba(' + rgb + ',' + alpha.toFixed(3) + ')';
        ctx.beginPath();
        ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }
'''

TARGETS = [
    Path(r"F:\Audio\jazzamb-v3\web\templates\player.html"),
    Path(r"F:\Audio\jazzamb-v3\docs\demo\index.html"),
]

for p in TARGETS:
    s = p.read_text(encoding="utf-8")
    start = s.find("  function drawSpectrum(now) {")
    assert start != -1, f"{p.name}: drawSpectrum not found"
    # 函数结束：下一个 "  /* ----------" 注释块
    end = s.find("\n  /* ----------", start)
    assert end != -1, f"{p.name}: end marker not found"
    s = s[:start] + NEW_DRAW + s[end:]

    # 去掉不再使用的 roundedTopBar
    rs = s.find("  function roundedTopBar(")
    if rs != -1:
        re_ = s.find("\n  }\n", rs)
        if re_ != -1:
            s = s[:rs] + s[re_ + len("\n  }\n"):]

    p.write_text(s, encoding="utf-8")
    print(f"{p.name}: 点阵频谱已替换")
