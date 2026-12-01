# -*- coding: utf-8 -*-
"""修无限重建：committed_at 持久化 + pump 一次性消费 + watcher 先更新基线。"""
import io

# ---------- 1) motif_server: committed_at 持久化到侧车文件 ----------
p1 = r"F:\Audio\jazzamb-v3\motif_server.py"
s1 = io.open(p1, encoding="utf-8").read()
old1 = '''            elif mtype == "commit":
                # 用户按「确认」：收尾当前按住的音，写入 committed_at（触发引擎重建）
                self._flush_active()
                self._committed_at = iso_now()'''
new1 = '''            elif mtype == "commit":
                # 用户按「确认」：收尾当前按住的音，写入 committed_at（触发引擎重建）
                self._flush_active()
                self._committed_at = iso_now()
                self._persist_committed()'''
assert old1 in s1, "commit block not found"
s1 = s1.replace(old1, new1, 1)

# 插入 _persist_committed / _load_committed（放在 _flush_active 前）
anchor1 = "    def _flush_active(self, short: bool = False) -> int:"
assert anchor1 in s1
persist = '''    # ---------------- 确认时间持久化 ----------------
    # 服务重启后 committed_at 若丢失，引擎会误判成「动机变了」而重复整曲重建
    # （一次 2 分钟）。所以把确认时间单独存一份侧车文件。
    COMMITTED_SIDECAR = "committed_at.json"

    def _persist_committed(self) -> None:
        try:
            sidecar = Path(MOTIF_FILE).parent / self.COMMITTED_SIDECAR
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(
                json.dumps({"committed_at": self._committed_at or ""}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as exc:
            LOG.warning("确认时间落盘失败: %s", exc)

    def _load_committed(self) -> None:
        try:
            sidecar = Path(MOTIF_FILE).parent / self.COMMITTED_SIDECAR
            if sidecar.exists():
                data = json.loads(sidecar.read_text(encoding="utf-8"))
                stamp = str(data.get("committed_at") or "").strip()
                if stamp:
                    self._committed_at = stamp
        except Exception as exc:
            LOG.warning("确认时间读取失败: %s", exc)

''' + anchor1
s1 = s1.replace(anchor1, persist, 1)

# 启动时加载：在 __init__ 里 self._rebuild() 之前调用（找到 "self._rebuild()" 的首次出现且缩进 8）
import re
m = re.search(r"\n        self\._rebuild\(\)\n", s1)
if m:
    s1 = s1[:m.start()] + "\n        self._load_committed()\n        self._rebuild()\n" + s1[m.end():]
io.open(p1, "w", encoding="utf-8", newline="\n").write(s1)

# ---------- 2) serve.py: pump 一次性消费 motif pending ----------
p2 = r"F:\Audio\jazzamb-v3\serve.py"
s2 = io.open(p2, encoding="utf-8").read()
old2 = '''        gate_state = GATE.status()
        if gate_state.get("pending") and str(gate_state.get("pending_kind")) == "motif":
            return evaluate_rebuild(runtime, "", 0.0,
                                    gate_state.get("pending_reason") or "motif_changed",
                                    source="pump")'''
new2 = '''        gate_state = GATE.status()
        if gate_state.get("pending") and str(gate_state.get("pending_kind")) == "motif":
            # 一次性消费：先把排队标记清掉再问闸门。
            # 否则重建完成后该标记仍在，每 0.5s 重问一次 → 冷却一到就无限重建。
            pending_reason = gate_state.get("pending_reason") or "motif_changed"
            GATE.clear_pending()
            return evaluate_rebuild(runtime, "", 0.0, pending_reason, source="pump")'''
assert old2 in s2, "pump motif branch not found"
s2 = s2.replace(old2, new2, 1)

# ---------- 3) MotifWatcher: 先更新基线再回调 ----------
old3 = '''                d = motif_digest()
                if self.last_digest is not None and d != self.last_digest:
                    print(f"[serve] 动机变化 -> 重建整曲 (digest {self.last_digest} -> {d})", flush=True)
                    self.on_change()
                self.last_digest = d'''
new3 = '''                d = motif_digest()
                previous = self.last_digest
                # 先推进基线再回调：回调里即便抛异常/耗时长，也不会让同一变化被重复触发。
                self.last_digest = d
                if previous is not None and d != previous:
                    print(f"[serve] 动机变化 -> 重建整曲 (digest {previous} -> {d})", flush=True)
                    self.on_change()'''
assert old3 in s2, "motif watcher block not found"
s2 = s2.replace(old3, new3, 1)
io.open(p2, "w", encoding="utf-8", newline="\n").write(s2)

print("infinite rebuild fixes applied")