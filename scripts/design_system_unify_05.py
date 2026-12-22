# -*- coding: utf-8 -*-
"""05 场景组件去线性描边 → M3 tonal；字体层级统一；文案单位/格式统一。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

# ---------------- 1) 05 组件：M3 tonal 表面（无描边） ----------------
old = '''.scene-pick{
  display:flex;align-items:flex-start;gap:var(--sp-3);width:100%;text-align:left;cursor:pointer;font:inherit;color:inherit;
  padding:14px 16px;border:0;border-radius:var(--shape-lg);
  background:rgba(15,19,26,.60);-webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px);
  transition:background-color .25s var(--ease),box-shadow .25s var(--ease),transform .25s var(--ease);
}
.scene-pick:hover{background:rgba(24,30,40,.78)}
.scene-pick:focus-visible{outline:2px solid var(--md-primary);outline-offset:2px}
.scene-pick.is-active{background:rgba(15,19,26,.92);box-shadow:inset 0 0 0 1px rgba(232,163,61,.6),var(--elev-2)}
.scene-pick-idx{flex:none;font-size:var(--fs-12);line-height:1.6;font-weight:600;letter-spacing:.06em;color:var(--md-primary);font-variant-numeric:tabular-nums}
.scene-pick-text{display:flex;flex-direction:column;gap:2px;min-width:0}
.scene-pick-text b{font-size:var(--fs-16);line-height:1.4;font-weight:600;color:var(--md-on-surface)}
.scene-pick-text em{font-style:normal;font-size:var(--fs-14);line-height:1.5;font-weight:300;color:rgba(230,235,242,.74)}

.scene-detail{grid-column:7 / span 6}
.scene-detail-panes{display:grid}
.scene-detail-pane{
  grid-area:1/1;opacity:0;visibility:hidden;pointer-events:none;transition:opacity .35s var(--ease);
  padding:22px 24px 24px;border-radius:var(--shape-2xl);
  background:rgba(11,14,19,.72);-webkit-backdrop-filter:blur(16px);backdrop-filter:blur(16px);
  box-shadow:var(--elev-2);border:1px solid rgba(230,235,242,.08);
}
.scene-detail-label{font-size:var(--fs-12);line-height:1.4;letter-spacing:.08em;font-weight:500;color:var(--md-primary);margin-bottom:var(--sp-2)}
.scene-detail-pane h4{font-size:var(--fs-quote);line-height:1.25;font-weight:600;letter-spacing:-.01em;color:var(--md-on-surface);margin-bottom:var(--sp-3)}
.scene-reason{font-size:var(--fs-16);line-height:1.65;font-weight:300;color:rgba(234,239,248,.88);margin-bottom:var(--sp-4);text-wrap:pretty}
.scene-tags{display:flex;flex-wrap:wrap;gap:8px;list-style:none;margin:0 0 var(--sp-5);padding:0}
.scene-tags li{display:inline-flex;align-items:center;height:24px;padding:0 10px;border-radius:var(--shape-sm);
  border:1px solid rgba(230,235,242,.22);font-size:var(--fs-12);line-height:1;color:rgba(230,235,242,.82);white-space:nowrap}'''
new = '''.scene-pick{
  display:flex;align-items:flex-start;gap:var(--sp-3);width:100%;text-align:left;cursor:pointer;font:inherit;color:inherit;
  padding:14px 16px;border:0;border-radius:var(--shape-lg);
  background:rgba(21,26,33,.62);-webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px);
  transition:background-color .25s var(--ease),box-shadow .25s var(--ease);
}
.scene-pick:hover{background:rgba(28,35,44,.82)}
.scene-pick:focus-visible{outline:2px solid var(--md-primary);outline-offset:2px}
.scene-pick.is-active{background:var(--md-secondary-container);box-shadow:var(--elev-2)}
.scene-pick.is-active .scene-pick-text b{color:var(--md-on-secondary-container)}
.scene-pick.is-active .scene-pick-text em{color:rgba(214,227,243,.76)}
.scene-pick-idx{
  flex:none;display:inline-flex;align-items:center;justify-content:center;height:24px;padding:0 var(--sp-2);
  border-radius:var(--shape-sm);background:var(--md-primary-container);color:var(--md-on-primary-container);
  font-size:var(--fs-12);line-height:1;font-weight:600;letter-spacing:.04em;font-variant-numeric:tabular-nums;
}
.scene-pick-text{display:flex;flex-direction:column;gap:2px;min-width:0}
.scene-pick-text b{font-size:var(--fs-16);line-height:1.4;font-weight:600;color:var(--md-on-surface)}
.scene-pick-text em{font-style:normal;font-size:var(--fs-14);line-height:1.5;font-weight:300;color:var(--md-on-surface-variant)}

.scene-detail{grid-column:7 / span 6}
.scene-detail-panes{display:grid}
.scene-detail-pane{
  grid-area:1/1;opacity:0;visibility:hidden;pointer-events:none;transition:opacity .35s var(--ease);
  padding:var(--card-pad);border-radius:var(--card-radius);
  background:rgba(21,26,33,.9);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);
  box-shadow:var(--elev-2);
}
.scene-detail-label{font-size:var(--fs-12);line-height:1.4;letter-spacing:.06em;font-weight:500;color:var(--md-on-surface-variant);margin-bottom:var(--sp-2)}
.scene-detail-pane h4{font-size:var(--fs-20);line-height:1.3;font-weight:600;letter-spacing:0;color:var(--md-on-surface);margin-bottom:var(--sp-2)}
.scene-reason{font-size:var(--fs-14);line-height:1.65;font-weight:300;color:var(--md-on-surface-variant);margin-bottom:var(--sp-4);text-wrap:pretty}
.scene-tags{display:flex;flex-wrap:wrap;gap:8px;list-style:none;margin:0 0 var(--sp-5);padding:0}
.scene-tags li{display:inline-flex;align-items:center;height:24px;padding:0 var(--sp-2);border-radius:var(--shape-sm);
  background:var(--md-surface-container-high);font-size:var(--fs-12);line-height:1;color:var(--md-on-surface-variant);white-space:nowrap}'''
assert old in s, "showcase css"
s = s.replace(old, new, 1)

# eyebrow-chip：去掉描边，改 tonal chip（与 tags 同一套表达）
old_chip = '''  border-radius:var(--shape-sm);border:1px solid var(--md-outline-variant);
  background:var(--md-surface-container-high);color:var(--md-on-surface-variant);'''
new_chip = '''  border-radius:var(--shape-sm);
  background:var(--md-surface-container-high);color:var(--md-on-surface-variant);'''
assert old_chip in s, "chip"
s = s.replace(old_chip, new_chip, 1)

# 移动端 detail pane padding 用统一 token
s = s.replace("  .scene-detail-pane{padding:18px 16px 18px}", "  .scene-detail-pane{padding:var(--sp-5) var(--sp-4)}", 1)

# ---------------- 2) 文案单位 / 格式统一 ----------------
pairs = [
    ("用 5ms 交叉渐变切入", "用 5 毫秒交叉渐变切入"),
    ("<b>1.5s</b>", "<b>1.5 秒</b>"),
    ("<b>5ms</b>", "<b>5 毫秒</b>"),
    ("<b>1.03ms</b>", "<b>1.03 毫秒</b>"),
    ("Win10/11 64 位 · 8GB 内存 · WebView2", "Windows 10/11 64 位 · 8 GB 内存 · WebView2"),
    ("Win10/11 64 位 · Python 3.10+ · torch · 有 CUDA 更快", "Windows 10/11 64 位 · Python 3.10+ · torch · 有 CUDA 更快"),
]
for a, b in pairs:
    assert a in s, a
    s = s.replace(a, b, 1)

p.write_text(s, encoding="utf-8")
print("m3 tonal + typography/format unified")
