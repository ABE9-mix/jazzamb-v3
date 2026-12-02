# -*- coding: utf-8 -*-
"""竖栏圆点纳入「已确认快照」计数：✓ 之后 live 清空，圆点不该变 ○。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

# 1) hydrateFromServer：把 committed 计数并入 serverCounts
old = """      if (Number.isFinite(Number(rhythm.note_count))) {
        serverCounts.rhythm = Math.max(0, Number(rhythm.note_count));
      }"""
new = """      if (Number.isFinite(Number(rhythm.note_count))) {
        serverCounts.rhythm = Math.max(0, Number(rhythm.note_count));
      }
      /* 已确认快照也算「有内容」：✓ 之后 live 会清空，圆点不该变 ○（像把东西丢了） */
      const committed = data.committed || null;
      if (committed && typeof committed === "object") {
        const cm = Number((committed.melody || {}).note_count) || 0;
        const cr = Number((committed.rhythm || {}).note_count) || 0;
        serverCounts.melody = Math.max(serverCounts.melody, cm);
        serverCounts.rhythm = Math.max(serverCounts.rhythm, cr);
        state.committedCounts = { melody: cm, rhythm: cr };
      }"""
assert old in s, "rhythm count block not found"
s = s.replace(old, new, 1)

# 2) state 里加字段
old2 = """      lastStep: -1,
      currentStep: -1,
      rec: false
    };"""
new2 = """      lastStep: -1,
      currentStep: -1,
      rec: false,
      committedCounts: { melody: 0, rhythm: 0 }
    };"""
assert old2 in s
s = s.replace(old2, new2, 1)

# 3) 竖栏 title 文案区分「待确认 / 已提交」
old3 = """        badge.title = `当前输入模式：${TAB_LABEL[inputMode]}｜旋律 ${melodyOn ? "●" : "○"} 律动 ${rhythmOn ? "●" : "○"}（● 有内容，点击切换）`;"""
new3 = """        const describe = (kind) => {
          const cm = Number((state.committedCounts || {})[kind]) || 0;
          if (modeHasContent(kind)) return cm > 0 ? `●待确认(已提交${cm})` : "●待确认";
          return cm > 0 ? `●已提交${cm}` : "○";
        };
        badge.title = `当前输入模式：${TAB_LABEL[inputMode]}｜旋律 ${describe("melody")} 律动 ${describe("rhythm")}（点击切换）`;"""
assert old3 in s
s = s.replace(old3, new3, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("stash counts committed snapshot")
