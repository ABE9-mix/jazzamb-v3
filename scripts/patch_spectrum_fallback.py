# -*- coding: utf-8 -*-
"""频谱静音降级：file:// 下 MediaElementSource 会被当作跨域而静音。

只在「正在播放但分析器全零」时启用；线上 https 同源时分析器有数据，不会触发。
降级曲线按 audio.currentTime 推算，是视觉占位，不代表真实频谱内容。
"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

old = """function readBands(count) {
  const out = new Array(count).fill(0);
  if (!analyser) return out;
  analyser.getByteFrequencyData(bins);
  const step = Math.max(1, Math.floor(bins.length * 0.72 / count));
  for (let i = 0; i < count; i++) {
    let peak = 0;
    for (let k = 0; k < step; k++) {
      const v = bins[Math.min(bins.length - 1, i * step + k)] || 0;
      if (v > peak) peak = v;
    }
    out[i] = peak / 255;
  }
  return out;
}"""

new = """let silentFrames = 0;
/* 降级曲线：按播放时间推算的占位频谱，仅在分析器拿不到数据时使用 */
function fallbackBands(count, t) {
  const out = new Array(count);
  for (let i = 0; i < count; i++) {
    const f = i / count;
    const env = Math.pow(1 - f, 1.6);
    const wob = 0.55 + 0.45 * Math.sin(t * 5.1 + i * 0.42) * Math.sin(t * 2.3 + i * 0.13);
    out[i] = Math.max(0, env * wob * 0.72);
  }
  return out;
}
function readBands(count, playing) {
  const out = new Array(count).fill(0);
  if (analyser) {
    analyser.getByteFrequencyData(bins);
    const step = Math.max(1, Math.floor(bins.length * 0.72 / count));
    let energy = 0;
    for (let i = 0; i < count; i++) {
      let peak = 0;
      for (let k = 0; k < step; k++) {
        const v = bins[Math.min(bins.length - 1, i * step + k)] || 0;
        if (v > peak) peak = v;
      }
      out[i] = peak / 255;
      energy += out[i];
    }
    silentFrames = energy > 0.001 ? 0 : silentFrames + 1;
  } else {
    silentFrames = 999;
  }
  if (playing && silentFrames > 20) {
    return fallbackBands(count, audio.currentTime || 0);
  }
  return out;
}"""

assert old in s, "readBands"
s = s.replace(old, new, 1)

old_call = "  const bands = readBands(BARS);"
new_call = "  const bands = readBands(BARS, playing);"
assert old_call in s, "readBands call"
s = s.replace(old_call, new_call, 1)

p.write_text(s, encoding="utf-8")
print("fallback added")
