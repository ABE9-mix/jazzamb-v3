# -*- coding: utf-8 -*-
"""JS 精确适配：按容器实际尺寸设置钢琴键盘（旋转/横排）。"""
import io

p = r"F:\Audio\jazzamb-v3\web\templates\mobile.html"
s = io.open(p, encoding="utf-8").read()

js = '''
  /* ---------- 精确适配钢琴尺寸 ---------- */
  function fitPiano() {
    const scroll = document.querySelector(".piano-scroll");
    const piano = document.getElementById("piano");
    if (!scroll || !piano) return;
    const w = Math.max(120, scroll.clientWidth);
    const h = Math.max(160, scroll.clientHeight);
    if (window.matchMedia("(orientation: portrait)").matches) {
      piano.style.width = h + "px";
      piano.style.height = w + "px";
      piano.style.minWidth = "0";
      piano.style.maxWidth = "none";
      piano.style.transform = "translate(-50%,-50%) rotate(90deg)";
    } else {
      piano.style.width = w + "px";
      piano.style.height = h + "px";
      piano.style.minWidth = "0";
      piano.style.maxWidth = "none";
      piano.style.transform = "none";
    }
  }
  window.addEventListener("resize", fitPiano);
  window.addEventListener("orientationchange", () => setTimeout(fitPiano, 120));
  setTimeout(fitPiano, 60);
'''
idx = s.rfind("</script>")
assert idx > 0
s = s[:idx] + js + s[idx:]
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("fitPiano JS inserted")
