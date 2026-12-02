# -*- coding: utf-8 -*-
"""按行插入（避开多行/换行符匹配问题）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
lines = io.open(p, encoding="utf-8").readlines()
out = []
i = 0
inserted_counts = 0
inserted_state = 0
while i < len(lines):
    ln = lines[i]
    out.append(ln)
    # 1) rhythm 计数块之后插入 committed 计数
    if "serverCounts.rhythm = Math.max(0, Number(rhythm.note_count));" in ln:
        # 下一行应为 "    }"
        if i + 1 < len(lines) and lines[i + 1].strip() == "}":
            out.append(lines[i + 1])
            i += 2
            out.append("    /* 已确认快照也算有内容：✓ 之后 live 清空，圆点不该变 ○ */\n")
            out.append("    const committed = data.committed || null;\n")
            out.append("    if (committed && typeof committed === 'object') {\n")
            out.append("      const cm = Number((committed.melody || {}).note_count) || 0;\n")
            out.append("      const cr = Number((committed.rhythm || {}).note_count) || 0;\n")
            out.append("      serverCounts.melody = Math.max(serverCounts.melody, cm);\n")
            out.append("      serverCounts.rhythm = Math.max(serverCounts.rhythm, cr);\n")
            out.append("      state.committedCounts = { melody: cm, rhythm: cr };\n")
            out.append("    }\n")
            inserted_counts += 1
            continue
    # 2) state 里加 committedCounts
    if ln.strip() == "rec: false" and not ln.rstrip().endswith(","):
        out[-1] = ln.rstrip("\r\n").rstrip() + ",\n"
        out.append("      committedCounts: { melody: 0, rhythm: 0 }\n")
        inserted_state += 1
    i += 1

s = "".join(out)
# 3) 竖栏 title 文案区分「待确认 / 已提交」
old = '        badge.title = `当前输入模式：${TAB_LABEL[inputMode]}｜旋律 ${melodyOn ? "●" : "○"} 律动 ${rhythmOn ? "●" : "○"}（● 有内容，点击切换）`;'
new = ('        const describe = (kind) => {\n'
       '          const cm = Number((state.committedCounts || {})[kind]) || 0;\n'
       '          if (modeHasContent(kind)) return cm > 0 ? `●待确认(已提交${cm})` : "●待确认";\n'
       '          return cm > 0 ? `●已提交${cm}` : "○";\n'
       '        };\n'
       '        badge.title = `当前输入模式：${TAB_LABEL[inputMode]}｜旋律 ${describe("melody")} 律动 ${describe("rhythm")}（点击切换）`;')
badge_done = old in s
if badge_done:
    s = s.replace(old, new, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print(f"counts={inserted_counts} state={inserted_state} badge={badge_done}")
