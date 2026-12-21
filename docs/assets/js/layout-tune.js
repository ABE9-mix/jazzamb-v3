/* 手动调版模式（默认关闭）：在 URL 后加 ?edit=1 打开。
   用法：点任意元素选中 → 直接拖动移动；方向键 1px、Shift+方向键 10px；[ / ] 改宽度 ±8px；
   退格/Delete 还原当前元素；Esc 取消选中。右下角面板可「复制改动 CSS」「清除本机改动」。
   改动保存在 localStorage（仅本机浏览器），刷新/重新打开仍生效；不写入仓库文件。 */
(function () {
  "use strict";
  if (!/[?&](edit|tune)=1\b/.test(location.search)) return;
  var KEY = "juke-layout-tune-v1";
  var store = {};
  try { store = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) { store = {}; }

  function path(el) {
    if (!el || el.nodeType !== 1) return "";
    if (el.id) return "#" + el.id;
    var parts = [];
    while (el && el.nodeType === 1 && el !== document.body && el !== document.documentElement) {
      if (el.id) { parts.unshift("#" + el.id); break; }
      var s = el.tagName.toLowerCase();
      if (el.classList.length) s += "." + Array.prototype.slice.call(el.classList).join(".");
      else {
        var n = 1, sib = el;
        while ((sib = sib.previousElementSibling)) if (sib.tagName === el.tagName) n++;
        s += ":nth-of-type(" + n + ")";
      }
      parts.unshift(s);
      el = el.parentElement;
    }
    return parts.join(" > ");
  }
  function applyOne(sel, st) {
    var el = document.querySelector(sel);
    if (!el) return;
    if (st.translate) el.style.translate = st.translate;
    if (st.width) el.style.width = st.width;
    if (st.height) el.style.height = st.height;
  }
  function applyAll() {
    Object.keys(store).forEach(function (k) { applyOne(k, store[k]); });
  }
  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (e) {}
  }

  applyAll();

  /* ---------- 面板 ---------- */
  var panel = document.createElement("div");
  panel.id = "tunePanel";
  panel.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:99999;width:min(300px,calc(100vw - 24px));" +
    "background:#11151b;color:#e6ebf2;border:1px solid #3a4454;border-radius:12px;padding:10px 12px;" +
    "font:12px/1.5 'MiSans Web',system-ui,sans-serif;box-shadow:0 10px 30px rgba(0,0,0,.5)";
  panel.innerHTML =
    '<div style="font-weight:600;margin-bottom:4px">调版模式 <span style="opacity:.6;font-weight:400">?edit=1</span></div>' +
    '<div style="opacity:.78">点选元素后拖动；方向键 1px（Shift 10px）；<b>[ ]</b> 改宽；退格还原；Esc 取消。</div>' +
    '<div id="tuneInfo" style="margin:6px 0;color:#ffb24a;word-break:break-all;min-height:1.4em"></div>' +
    '<div style="display:flex;gap:6px;flex-wrap:wrap">' +
    '<button type="button" id="tuneCopy" style="all:unset;cursor:pointer;padding:4px 10px;border-radius:8px;background:#ffb24a;color:#1b1200;font-weight:600">复制改动 CSS</button>' +
    '<button type="button" id="tuneReset" style="all:unset;cursor:pointer;padding:4px 10px;border-radius:8px;background:#2a3342;color:#e6ebf2">清除本机改动</button>' +
    '</div>';
  document.body.appendChild(panel);
  var info = panel.querySelector("#tuneInfo");
  var selected = null;

  function setInfo() {
    if (!selected) { info.textContent = "未选中"; return; }
    var k = path(selected);
    var st = store[k] || {};
    info.textContent = k.split(" > ").slice(-2).join(" > ") + (st.translate ? " · " + st.translate : "") + (st.width ? " · w " + st.width : "");
  }
  function select(el) {
    if (el && el.nodeType !== 1) el = null;
    if (selected) { selected.style.outline = ""; selected.style.outlineOffset = ""; }
    selected = el;
    if (selected) { selected.style.outline = "2px dashed #ffb24a"; selected.style.outlineOffset = "2px"; }
    setInfo();
  }
  function update(el, patch) {
    if (!el) return;
    var k = path(el);
    var st = store[k] || {};
    Object.keys(patch).forEach(function (p) { if (patch[p] == null) delete st[p]; else st[p] = patch[p]; });
    if (Object.keys(st).length) store[k] = st; else delete store[k];
    applyOne(k, st);
    save();
    setInfo();
  }
  function parseTranslate(el) {
    var t = (el.style.translate || "0px 0px").split(/\s+/);
    return [parseFloat(t[0]) || 0, parseFloat(t[1]) || 0];
  }
  function cssText() {
    var out = ["/* juke layout-tune overrides (粘贴到 docs/index.html <style> 末尾) */"];
    Object.keys(store).forEach(function (k) {
      var st = store[k], dec = [];
      if (st.translate) dec.push("translate:" + st.translate);
      if (st.width) dec.push("width:" + st.width);
      if (st.height) dec.push("height:" + st.height);
      if (dec.length) out.push(k + "{" + dec.join(";") + "}");
    });
    return out.join("\n");
  }

  /* ---------- 事件 ---------- */
  var drag = null;
  document.addEventListener("pointerdown", function (e) {
    if (e.button !== 0 || panel.contains(e.target)) return;
    if (e.target.closest && e.target.closest("a,button,input,textarea,select,iframe")) {
      /* 链接/按钮/iframe：仍允许选中（阻止默认跳转），避免误导航 */
      e.preventDefault();
    }
    var el = e.target;
    if (!el || el.nodeType !== 1 || el === document.body || el === document.documentElement) return;
    e.preventDefault();
    select(el);
    var t = parseTranslate(el);
    drag = { el: el, x: e.clientX, y: e.clientY, tx: t[0], ty: t[1] };
    try { el.setPointerCapture(e.pointerId); } catch (err) {}
  }, true);
  document.addEventListener("pointermove", function (e) {
    if (!drag) return;
    e.preventDefault();
    var dx = Math.round(drag.tx + (e.clientX - drag.x));
    var dy = Math.round(drag.ty + (e.clientY - drag.y));
    update(drag.el, { translate: dx + "px " + dy + "px" });
  }, true);
  document.addEventListener("pointerup", function () { drag = null; }, true);
  document.addEventListener("click", function (e) {
    if (panel.contains(e.target)) return;
    e.preventDefault(); e.stopPropagation();
  }, true);
  document.addEventListener("keydown", function (e) {
    if (!selected) return;
    if (e.key === "Escape") { select(null); return; }
    if (e.key === "Backspace" || e.key === "Delete") {
      e.preventDefault();
      selected.style.translate = ""; selected.style.width = ""; selected.style.height = "";
      var k = path(selected); delete store[k]; save(); setInfo(); return;
    }
    var step = e.shiftKey ? 10 : 1;
    var t = parseTranslate(selected);
    if (e.key === "ArrowLeft") { t[0] -= step; }
    else if (e.key === "ArrowRight") { t[0] += step; }
    else if (e.key === "ArrowUp") { t[1] -= step; }
    else if (e.key === "ArrowDown") { t[1] += step; }
    else if (e.key === "[" || e.key === "]") {
      var r = selected.getBoundingClientRect();
      var w = Math.max(24, Math.round(r.width + (e.key === "]" ? 8 : -8)));
      update(selected, { width: w + "px" }); e.preventDefault(); return;
    } else return;
    e.preventDefault();
    update(selected, { translate: t[0] + "px " + t[1] + "px" });
  }, true);
  panel.querySelector("#tuneCopy").addEventListener("click", function () {
    var txt = cssText();
    try { navigator.clipboard.writeText(txt); } catch (err) {}
    console.log(txt);
    info.textContent = "已复制到剪贴板（也打印在控制台）";
  });
  panel.querySelector("#tuneReset").addEventListener("click", function () {
    Object.keys(store).forEach(function (k) {
      var el = document.querySelector(k);
      if (el) { el.style.translate = ""; el.style.width = ""; el.style.height = ""; }
    });
    store = {}; save(); setInfo();
  });
  setInfo();
})();
