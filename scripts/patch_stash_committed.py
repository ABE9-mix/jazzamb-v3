# -*- coding: utf-8 -*-
"""竖栏圆点改为「含已确认快照」：✓ 之后 live 被清空，圆点不该变 ○（像丢了东西）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

old = """    function updateRailStash() {
      const current = modeHasContent(inputMode);"""
new = """    /* 已确认快照里的音数/鼓点数（✓ 之后 live 会清空，圆点要能反映"已提交"） */
    function committedContent(kind) {
      const c = (state.motif && state.motif.committed) || null;
      if (!c) return 0;
      if (kind === "melody") {
        const m = c.melody || {};
        return Number(m.note_count || (Array.isArray(m.notes) ? m.notes.length : 0)) || 0;
      }
      const r = c.rhythm || {};
      return Number(r.note_count || (Array.isArray(r.events) ? r.events.length : 0)) || 0;
    }

    /* 某类素材是否可用：live 有内容 或 已确认快照有内容 */
    function hasContentEither(kind) {
      if (kind === "sensor") return modeHasContent("sensor");
      return modeHasContent(kind) || committedContent(kind) > 0;
    }

    function updateRailStash() {
      const current = hasContentEither(inputMode);"""
assert old in s, "updateRailStash not found"
s = s.replace(old, new, 1)

old2 = """      const melodyOn = modeHasContent("melody");
      const rhythmOn = modeHasContent("rhythm");"""
new2 = """      const melodyOn = hasContentEither("melody");
      const rhythmOn = hasContentEither("rhythm");"""
assert old2 in s
s = s.replace(old2, new2, 1)

# 标题文案区分「待确认」与「已确认」
old3 = """        badge.title = `当前输入模式：${TAB_LABEL[inputMode]}｜旋律 ${melodyOn ? "●" : "○"} 律动 ${rhythmOn ? "●" : "○"}（● 有内容，点击切换）`;"""
new3 = """        const tag = (kind) => {
          const live = modeHasContent(kind);
          const cm = committedContent(kind);
          if (live) return "●待确认";
          if (cm > 0) return `●已提交${cm}`;
          return "○";
        };
        badge.title = `当前输入模式：${TAB_LABEL[inputMode]}｜旋律 ${tag("melody")} 律动 ${tag("rhythm")}（点击切换）`;"""
assert old3 in s
s = s.replace(old3, new3, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("stash indicator now counts committed snapshot")
