# -*- coding: utf-8 -*-
"""P2 接线：多段一次性批量采样（generate_full_batch），与 P1-2 复用叠加。

思路：首次调用 _full_voices 时，把「需要采样的段」（P1-2 已剔除复用段）一次性
批量生成并写入 _last_full 缓存；后续调用全部命中缓存。失败时静默退回逐段采样。
"""
import io

p = r"F:\Audio\jazzamb-v3\jazzamb\engine\arrangement.py"
s = io.open(p, encoding="utf-8").read()

old = '''        bars = int(self._sample_bars.get(int(sec.index), sec.bars))
        try:
            from jazzamb.engine.transformer_backend import TransformerBackend
            voices = TransformerBackend.instance().generate_full(self.plan.params, bars=bars)
        except Exception as e:
            print(f"[arrange] generate_full 失败，本段 RAG 兜底: {type(e).__name__}: {e}")
            voices = {v: [] for v in _FULL_VOICES}
        self.full_sample_count += 1'''

new = '''        bars = int(self._sample_bars.get(int(sec.index), sec.bars))

        # [P2] 批量采样：第一次进入时把「所有需要采样的段」一次喂给模型。
        # GPU 上单次 forward 极短、墙钟受 kernel launch 限制，batch 是最有效的杠杆
        # （实测 6 段: 逐段 63.5s → 批量 10.0s）。失败则退回逐段采样，不影响正确性。
        if not self._batch_attempted:
            self._batch_attempted = True
            hit = self._try_batch_sample()
            if hit is not None and key in self._last_full:
                return self._last_full[key]

        try:
            from jazzamb.engine.transformer_backend import TransformerBackend
            voices = TransformerBackend.instance().generate_full(self.plan.params, bars=bars)
        except Exception as e:
            print(f"[arrange] generate_full 失败，本段 RAG 兜底: {type(e).__name__}: {e}")
            voices = {v: [] for v in _FULL_VOICES}
        self.full_sample_count += 1'''

assert old in s, "_full_voices sample block not found"
s = s.replace(old, new, 1)

# 在 _full_voices 前插入 _try_batch_sample
anchor = "    def _full_voices(self, sec: ArrangementSection) -> Optional[Dict[str, List[NoteEvent]]]:"
assert anchor in s
helper = '''    def _try_batch_sample(self) -> Optional[dict]:
        """[P2] 把所有「需要真实采样」的段落一次性批量生成。

        返回 ``self._last_full``（成功）或 ``None``（后端不支持 / 失败 / 只有 1 段）。
        P1-2 已经把复用段排除在采样之外，所以这里通常只有 3~4 段。
        """
        if self.backend != "transformer":
            return None
        # 需要采样的段：不在 _base_full_key 里（复用段）的段
        targets = []
        seen_base = set(self._base_full_key.values())
        for sec in self.plan.sections:
            idx = int(sec.index)
            if idx in self._base_full_key:      # 复用段不采样
                continue
            bars = int(self._sample_bars.get(idx, sec.bars))
            targets.append((idx, sec.bars, bars))
        # 去重（同一 (bars) 只采一次，多个段共享）
        uniq = {}
        for idx, sec_bars, bars in targets:
            uniq.setdefault(bars, []).append((idx, sec_bars))
        if len(uniq) <= 1:
            return None                          # 单段批量没意义
        try:
            from jazzamb.engine.transformer_backend import TransformerBackend
            backend = TransformerBackend.instance()
            if not hasattr(backend, "generate_full_batch"):
                return None
            bars_list = list(uniq.keys())
            rows, info = backend.generate_full_batch(self.plan.params, bars_list, seed=self.seed)
            if not rows or len(rows) != len(bars_list):
                return None
            for bars, voices in zip(bars_list, rows):
                for idx, sec_bars in uniq[bars]:
                    self._last_full[(idx, sec_bars)] = voices
            self.full_sample_count += len(bars_list)
            print(f"[arrange] 批量采样: {len(bars_list)} 批 / {len(targets)} 段 "
                  f"bars={bars_list} batch_ms={int(info.get('model_ms', 0))}", flush=True)
            return self._last_full
        except Exception as e:
            print(f"[arrange] 批量采样失败，退回逐段: {type(e).__name__}: {e}", flush=True)
            return None

''' + anchor
s = s.replace(anchor, helper, 1)

# 初始化 _batch_attempted（在 __init__ 里 _last_full 初始化附近）
import re
m = re.search(r"(\n\s+self\._last_full\s*:\s*[^\n]*\n)", s)
if m:
    s = s[:m.end()] + "        self._batch_attempted: bool = False\n" + s[m.end():]
else:
    m2 = re.search(r"(\n\s+self\._last_full\s*=\s*\{\}\n)", s)
    if m2:
        s = s[:m2.end()] + "        self._batch_attempted: bool = False\n" + s[m2.end():]
    else:
        print("WARN: 未能定位 _last_full 初始化，需手工补 _batch_attempted")

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("P2 batch sampling wired")