# -*- coding: utf-8 -*-
"""发布页：去掉 hero 点云的音频响应（与演示框不在同一页，频谱消息桥不再需要）。"""
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")

old = """/* ---------- 接收演示框里的频谱，驱动 hero 点云 ---------- */
let liveBands = null, liveLevel = 0;
window.addEventListener('message', function (e) {
  const d = e.data;
  if (!d || d.type !== 'juke-audio') return;
  liveBands = d.bands;
  liveLevel = d.playing ? d.level : 0;
});
(function pump() {
  if (iconCloud) iconCloud.setAudio(liveBands, liveLevel);
  requestAnimationFrame(pump);
})();

"""
assert old in s, "audio bridge"
s = s.replace(old, "", 1)
p.write_text(s, encoding="utf-8")
print("index.html: hero 音频桥已移除")

# demo 侧也不再广播
m = Path(r"F:\Audio\jazzamb-v3\docs\demo\mock.js")
t = m.read_text(encoding="utf-8")
start = t.find("    /* 向父页面（发布页）广播频谱")
if start != -1:
    end = t.find("    /* 调试 / 验收用：window.__jcMock */", start)
    assert end != -1
    t = t[:start] + t[end:]
    m.write_text(t, encoding="utf-8")
    print("mock.js: 广播器已移除")
else:
    print("mock.js: 未找到广播器（已是干净状态）")
