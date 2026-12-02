# -*- coding: utf-8 -*-
"""修审计发现的 G：用户确认了旋律动机，但 lead 全段优先用 Transformer → 用户旋律被覆盖。

规则改为：**有已确认的用户旋律时，lead 走 RAG**（RAG 的 generate_lead 会优先用
用户动机作主题）；没有用户旋律时才用 Transformer 的高质量产出。
"""
import io

p = r"F:\Audio\jazzamb-v3\jazzamb\engine\arrangement.py"
s = io.open(p, encoding="utf-8").read()

old = '''        if role == "lead":
            # 全段优先用 Transformer 的 lead（不再只 peak/build2），空/稀疏则 RAG
            ev = self._transformer_voice(sec, "lead", full)'''

new = '''        if role == "lead":
            # 用户意图优先：确认过的旋律动机必须能被听见。
            # Transformer 的 lead 是"模型即兴"，会覆盖掉用户动机；所以一旦有已确认
            # 的用户旋律，lead 一律走 RAG（generate_lead 内部以用户动机为主题）。
            if self._user_melody_ready():
                lead = generate_lead(p, bars, seed=self.rng.randint(0, 10 ** 6))
                self.stem_sources[(sec.index, role)] = "rag_user_motif"
                detail["events"] = len(lead)
                detail["user_motif"] = True
                return self._polish_lead(lead, sec)
            # 没有用户旋律：全段优先用 Transformer 的 lead（空/稀疏则 RAG）
            ev = self._transformer_voice(sec, "lead", full)'''

assert old in s, "lead branch not found"
s = s.replace(old, new, 1)

# 插入 _user_melody_ready 辅助方法（放在 _base_events 之前）
anchor = "    def _base_events(self, sec: ArrangementSection, role: str) -> List[NoteEvent]:"
assert anchor in s
helper = '''    def _user_melody_ready(self) -> bool:
        """是否已有「可用的用户旋律动机」（快照优先）。

        缓存一次：同一轮 batch_generate 里段很多，不要每次都读盘。
        """
        if self._user_melody_cache is not None:
            return self._user_melody_cache
        ready = False
        try:
            from jazzamb.engine.motif_bank import get_motif_theme
            ready = get_motif_theme() is not None
        except Exception:
            ready = False
        self._user_melody_cache = ready
        if ready:
            print("[arrange] 检测到用户旋律动机 → lead 走 RAG（尊重用户输入）", flush=True)
        return ready

''' + anchor
s = s.replace(anchor, helper, 1)

# 初始化缓存（在 __init__ 里 _last_full 初始化之后）
import re
m = re.search(r"(\n\s+self\._last_full\s*:\s*[^\n]*\n)", s)
if m:
    s = s[:m.end()] + "        self._user_melody_cache: Optional[bool] = None\n" + s[m.end():]
else:
    m2 = re.search(r"(\n\s+self\._batch_attempted\s*:\s*bool\s*=\s*False\n)", s)
    if m2:
        s = s[:m2.end()] + "        self._user_melody_cache: Optional[bool] = None\n" + s[m2.end():]

# 每轮 batch_generate 重置缓存（与 _batch_attempted 一起）
old_reset = """        # [P1-2] 每轮重置段落复用缓存（素材按段缓存，不同轮不能串）"""
new_reset = """        # [G] 每轮重判「用户旋律是否可用」：用户可能刚按过 ✓
        self._user_melody_cache = None
        # [P1-2] 每轮重置段落复用缓存（素材按段缓存，不同轮不能串）"""
if old_reset in s:
    s = s.replace(old_reset, new_reset, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("user-motif priority wired into lead")
