# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\motif_server.py"
s = io.open(p, encoding="utf-8").read()

# 1) commit 存实例属性（不被 _rebuild 覆盖）
old1 = '''            elif mtype == "commit":
                # 用户按「确认」：收尾当前按住的音，写入 committed_at（触发引擎重建）
                self._flush_active()
                self.data["committed_at"] = iso_now()'''
new1 = '''            elif mtype == "commit":
                # 用户按「确认」：收尾当前按住的音，写入 committed_at（触发引擎重建）
                self._flush_active()
                self._committed_at = iso_now()'''
assert old1 in s
s = s.replace(old1, new1, 1)

# 2) _rebuild 的 data dict 保留 committed_at
old2 = '''        self.data = {
            "schema": SCHEMA_VERSION,'''
new2 = '''        self.data = {
            "schema": SCHEMA_VERSION,
            "committed_at": getattr(self, "_committed_at", None),'''
assert old2 in s
s = s.replace(old2, new2, 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("commit persistence fixed")
