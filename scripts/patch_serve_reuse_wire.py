# -*- coding: utf-8 -*-
"""P1-2 接线：serve 的并行渲染路径使用复用变换后的音色（build2 换音色）。"""
import io

p = r"F:\Audio\jazzamb-v3\serve.py"
s = io.open(p, encoding="utf-8").read()

# 1) 每轮重置复用缓存
old1 = """        # [P0-2] 每轮清干净来源标记，重新统计
        self._last_full.clear()"""
new1 = """        # [P1-2] 每轮重置段落复用缓存（素材按段缓存，不同轮不能串）
        try:
            self.reset_reuse_cache()
        except AttributeError:
            pass
        # [P0-2] 每轮清干净来源标记，重新统计
        self._last_full.clear()"""
assert old1 in s, "clear block not found"
s = s.replace(old1, new1, 1)

# 2) 渲染时用 _timbre_for（支持 change_timbre 变换）
old2 = """              info = render_stem(role, events, sec.bars, self.plan.params.bpm, out_path,
                                 timbre=timbres.get(role))"""
new2 = """              # [P1-2] 走 _timbre_for：复用段可带 change_timbre 变换
              try:
                  _tb = self._timbre_for(sec, role, timbres)
              except AttributeError:
                  _tb = timbres.get(role)
              info = render_stem(role, events, sec.bars, self.plan.params.bpm, out_path,
                                 timbre=_tb)"""
assert old2 in s, "render_stem block not found"
s = s.replace(old2, new2, 1)

# 3) 回填 timbre_name 也用 _tb
old3 = """              if not info.get("timbre_name") and timbres.get(role):
                  info["timbre_name"] = timbres[role].name"""
new3 = """              if not info.get("timbre_name") and _tb:
                  info["timbre_name"] = _tb.name"""
assert old3 in s, "timbre_name block not found"
s = s.replace(old3, new3, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("P1-2 serve wiring applied")