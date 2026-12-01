# -*- coding: utf-8 -*-
"""给 index.html 加 synthReason()：把引擎返回的原始 reason 翻成中文（含前缀匹配）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\index.html"
s = io.open(p, encoding="utf-8").read()

anchor = 'const synthMq = window.matchMedia("(max-width: 620px)");'
assert anchor in s

fn = '''/**
 * 把 /api/synthesis/status 的 reason 翻成人话。
 * 引擎给的 reason 常带前缀（如 `structural_changed: style us_swing->jp_club_jazz (冷却已过)`），
 * 所以先按精确键查表，再按前缀归类，最后兜底原文。
 */
function synthReason(raw) {
  const text = String(raw || "").trim();
  if (!text) return "";
  if (SYNTH_REASON_CN[text]) return SYNTH_REASON_CN[text];
  const head = text.split(":")[0].trim();
  if (head === "motif_changed") return SYNTH_REASON_CN.motif_changed;
  if (head === "structural_changed") {
    if (/style/.test(text)) return "切换了风格";
    if (/bpm/.test(text)) return "改了速度";
    return "编曲结构变了";
  }
  if (head === "expressive_jump") return "参数大幅调整";
  if (head === "expressive_only") return SYNTH_REASON_CN.expressive_only;
  if (SYNTH_REASON_CN[head]) return SYNTH_REASON_CN[head];
  return text;
}

''' + anchor

s = s.replace(anchor, fn, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("synthReason() added")