# -*- coding: utf-8 -*-
"""确认键流程：commit 写入 committed_at；motif_digest 只认确认时间。"""
import io

# 1) motif_server：加 commit 分支
p1 = r"F:\Audio\jazzamb-v3\motif_server.py"
s1 = io.open(p1, encoding="utf-8").read()
old1 = """            elif mtype == "panic":
                self._panic()
            else:"""
new1 = """            elif mtype == "panic":
                self._panic()
            elif mtype == "commit":
                # 用户按「确认」：收尾当前按住的音，写入 committed_at（触发引擎重建）
                self._flush_active()
                self.data["committed_at"] = iso_now()
            else:"""
assert old1 in s1, "commit anchor not found"
s1 = s1.replace(old1, new1, 1)
io.open(p1, "w", encoding="utf-8", newline="\n").write(s1)

# 2) motif_bank：digest 只基于 committed_at
p2 = r"F:\Audio\jazzamb-v3\jazzamb\engine\motif_bank.py"
s2 = io.open(p2, encoding="utf-8").read()
old2 = '''def motif_digest(path: Optional[Path] = None) -> str:
    """返回 current.json 的短 SHA-1（可用于 seed 混合）。"""
    target = _file_path(path)
    try:
        return hashlib.sha1(target.read_bytes()).hexdigest()[:8]
    except OSError:
        return ""'''
new2 = '''def motif_digest(path: Optional[Path] = None) -> str:
    """返回「已确认动机」的短摘要。

    只有用户在手机端按「确认」(commit) 写入 committed_at 时才变化；
    实时弹奏（note_on/note_off）不会改变它，避免每弹一个音就触发整曲重建。
    """
    target = _file_path(path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        key = str(data.get("committed_at") or "none")
        return hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
    except Exception:
        return ""'''
assert old2 in s2, "digest block not found"
s2 = s2.replace(old2, new2, 1)
io.open(p2, "w", encoding="utf-8", newline="\n").write(s2)

print("commit flow wired")
