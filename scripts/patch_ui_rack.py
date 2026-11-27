# -*- coding: utf-8 -*-
"""Patch: 1) batch_generate 分配 timbre；2) rack 模式隐藏旧 Deck UI；3) 显示音色。"""
import io

# 1) arrangement.py: batch_generate 分配音色
p1 = r"F:\Audio\jazzamb-v3\jazzamb\engine\arrangement.py"
s1 = io.open(p1, encoding="utf-8").read()
old1 = """    def batch_generate(self) -> List[dict]:
        results = []
        for sec in self.plan.sections:
            for role in sec.active_roles:
                t0 = time.time()
                events = self._events_for(sec, role)
                name = f"sec{sec.index:02d}_{sec.stage}_{role}"
                out = os.path.join(OUT_DIR, name + ".wav")
                info = render_stem(role, events, sec.bars, self.plan.params.bpm, out)"""
new1 = """    def batch_generate(self) -> List[dict]:
        from jazzamb.output.timbre_orchestrator import TimbreOrchestrator
        orch = TimbreOrchestrator(seed=self.seed)
        timbres = orch.assign_all(self.plan.style, self.plan.params.warmth,
                                  self.plan.params.airiness, 0.5)
        results = []
        for sec in self.plan.sections:
            for role in sec.active_roles:
                t0 = time.time()
                events = self._events_for(sec, role)
                name = f"sec{sec.index:02d}_{sec.stage}_{role}"
                out = os.path.join(OUT_DIR, name + ".wav")
                info = render_stem(role, events, sec.bars, self.plan.params.bpm, out,
                                   timbre=timbres.get(role))"""
assert old1 in s1
s1 = s1.replace(old1, new1, 1)
io.open(p1, "w", encoding="utf-8", newline="\n").write(s1)

# 2) index.html: rack 模式隐藏旧 Deck UI + 显示音色
p2 = r"F:\Audio\jazzamb-v3\web\templates\index.html"
s2 = io.open(p2, encoding="utf-8").read()

css_anchor = "  .rack-wrap{display:flex;flex-direction:column;gap:4px;margin-bottom:12px}"
css_new = css_anchor + "\n  .panel-deck.rack-mode .deck-pair,.panel-deck.rack-mode .mix-col{display:none}"
assert css_anchor in s2
s2 = s2.replace(css_anchor, css_new, 1)

old_js = """function renderDeck(s) {
  const d = s.deck || {};
  renderRack(d);"""
new_js = """function renderDeck(s) {
  const d = s.deck || {};
  renderRack(d);
  const isRack = !!(d.engine && d.engine.mode === "stem_rack");
  const panel = document.querySelector(".panel-deck");
  if (panel) panel.classList.toggle("rack-mode", isRack);"""
assert old_js in s2
s2 = s2.replace(old_js, new_js, 1)
io.open(p2, "w", encoding="utf-8", newline="\n").write(s2)

print("patched: timbre assignment + rack-mode UI")
