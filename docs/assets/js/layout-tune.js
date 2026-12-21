/* 组件微调模式（默认关闭）：URL 加 ?edit=1 打开。
   正常点击：选中「组件」（whyCard / pillar / demo-bar / iframe / 03 标题 等，见 COMPONENTS）；
   Alt+点击：选中最里层元素；面板下拉：直接选任何组件（iframe 也可选）。
   选中后：拖动 / 方向键（1px，Shift 10px）移动；面板 X / Y / W 数字输入（W 留空 = 原宽）；
   [ / ] 宽 ±8px；退格还原当前元素；Esc 取消。
   面板「复制改动 CSS」把覆盖规则复制出来（粘回 index.html 即可固化）；改动存本机 localStorage。 */
(function () {
  "use strict";
  if (!/[?&](edit|tune)=1\b/.test(location.search)) return;
  var KEY = "juke-layout-tune";
  var store = {};
  try { store = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) { store = {}; }

  var COMPS = [
    "#whyCard", ".why-card", ".pillar", ".pillar-list", ".why-stack",
    ".demo-bar", ".demo-viewport", "#demoFrame", ".demo-window",
    ".listen-head", ".hero-top", ".hero-claim", ".hero-ground",
    ".stage-nav", ".stage-rail", ".stage-status",
    ".section-head", ".sub-head", ".sub-block",
    ".loop", ".layers", ".engine", ".scene-grid", ".scene-card",
    ".action-list", ".action-row", ".download-card", ".dl-row", ".site-footer"
  ].join(",");
  var PICK = COMPS + ",main .section,.section>.shell>*";

  /* 编辑模式：iframe 不吃鼠标，点在 demo 内容区就选中 iframe */
  var st = document.createElement("style");
  st.textContent = "html.tune-on iframe{pointer-events:none!important}";
  document.documentElement.classList.add("tune-on");
  document.head.appendChild(st);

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
  function label(el) {
    var s = el.tagName.toLowerCase();
    if (el.id) s = "#" + el.id;
    else if (el.classList.length) s += "." + el.classList[0];
    var t = (el.getAttribute("aria-label") || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 10);
    return s + (t ? " — " + t : "");
  }
  function applyOne(sel, o) {
    var el = document.querySelector(sel);
    if (!el) return;
    if (o.translate) el.style.translate = o.translate;
    if (o.width) el.style.width = o.width;
  }
  Object.keys(store).forEach(function (k) { applyOne(k, store[k]); });
  function save() { try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (e) {} }

  /* ---------- 面板 ---------- */
  var panel = document.createElement("div");
  panel.id = "tunePanel";
  panel.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:99999;width:min(320px,calc(100vw - 24px));" +
    "background:#11151b;color:#e6ebf2;border:1px solid #3a4454;border-radius:12px;padding:10px 12px;" +
    "font:12px/1.5 'MiSans Web',system-ui,sans-serif;box-shadow:0 10px 30px rgba(0,0,0,.5)";
  panel.innerHTML =
    '<div style="font-weight:600;margin-bottom:4px">组件微调 <span style="opacity:.6;font-weight:400">?edit=1</span></div>' +
    '<select id="tuneSel" style="width:100%;margin-bottom:6px;background:#1d2430;color:#e6ebf2;border:1px solid #3a4454;border-radius:6px;padding:3px 4px;font:inherit"><option value="">— 选择组件 —</option></select>' +
    '<div style="display:flex;gap:6px;align-items:center;margin-bottom:6px">' +
    '<label>X<input id="tx" type="number" step="1" style="width:56px;background:#1d2430;color:#e6ebf2;border:1px solid #3a4454;border-radius:6px;padding:2px 4px;font:inherit;margin-left:3px"></label>' +
    '<label>Y<input id="ty" type="number" step="1" style="width:56px;background:#1d2430;color:#e6ebf2;border:1px solid #3a4454;border-radius:6px;padding:2px 4px;font:inherit;margin-left:3px"></label>' +
    '<label>W<input id="tw" type="number" step="1" placeholder="auto" style="width:64px;background:#1d2430;color:#e6ebf2;border:1px solid #3a4454;border-radius:6px;padding:2px 4px;font:inherit;margin-left:3px"></label>' +
    '</div>' +
    '<div style="opacity:.7;margin-bottom:6px">点组件后拖动 / 方向键；Alt+点击选最里层；W 清空=原宽</div>' +
    '<div id="tuneInfo" style="margin:4px 0;color:#ffb24a;word-break:break-all;min-height:1.4em"></div>' +
    '<div style="display:flex;gap:6px;flex-wrap:wrap">' +
    '<button type="button" id="tuneCopy" style="all:unset;cursor:pointer;padding:4px 10px;border-radius:8px;background:#ffb24a;color:#1b1200;font-weight:600">复制改动 CSS</button>' +
    '<button type="button" id="tuneReset" style="all:unset;cursor:pointer;padding:4px 10px;border-radius:8px;background:#2a3342;color:#e6ebf2">清除本机改动</button>' +
    '</div>';
  document.body.appendChild(panel);
  var selBox = panel.querySelector("#tuneSel"), info = panel.querySelector("#tuneInfo");
  var ix = panel.querySelector("#tx"), iy = panel.querySelector("#ty"), iw = panel.querySelector("#tw");
  var selected = null;

  /* 下拉列出所有组件 */
  var seen = [], seenSet = new Set();
  Array.prototype.forEach.call(document.querySelectorAll(PICK), function (el) {
    var k = path(el);
    if (seenSet.has(k) || el.closest("#tunePanel")) return;
    seenSet.add(k);
    var o = document.createElement("option");
    o.value = k;
    o.textContent = label(el) + "  [" + k.split(" > ").slice(-2).join(" > ").slice(0, 34) + "]";
    selBox.appendChild(o);
    seen.push(el);
  });

  function parseT(el) {
    var t = (el.style.translate || "").trim().split(/\s+/);
    if (!t[0] || t[0] === "none") return [0, 0];
    return [parseFloat(t[0]) || 0, parseFloat(t[1]) || 0];
  }
  function syncInputs() {
    if (!selected) { ix.value = ""; iy.value = ""; iw.value = ""; info.textContent = "未选中"; selBox.value = ""; return; }
    var t = parseT(selected);
    ix.value = t[0]; iy.value = t[1];
    iw.value = selected.style.width && /px$/.test(selected.style.width) ? parseFloat(selected.style.width) : "";
    var k = path(selected);
    info.textContent = k.split(" > ").slice(-2).join(" > ") + " · " + t[0] + ", " + t[1] + "px" + (selected.style.width ? " · w " + selected.style.width : "");
    if (selBox.value !== k) selBox.value = seenSet.has(k) ? k : "";
  }
  function select(el) {
    if (el && el.nodeType !== 1) el = null;
    if (selected) { selected.style.outline = ""; selected.style.outlineOffset = ""; }
    selected = el;
    if (selected) { selected.style.outline = "2px dashed #ffb24a"; selected.style.outlineOffset = "2px"; }
    syncInputs();
  }
  function update(el, patch) {
    if (!el) return;
    var k = path(el);
    var o = store[k] || {};
    Object.keys(patch).forEach(function (p) {
      if (patch[p] == null || patch[p] === "") delete o[p]; else o[p] = patch[p];
    });
    if (Object.keys(o).length) store[k] = o; else delete store[k];
    applyOne(k, o);
    save();
    if (el === selected) syncInputs();
  }
  function moveBy(el, dx, dy) {
    var t = parseT(el);
    update(el, { translate: (t[0] + dx) + "px " + (t[1] + dy) + "px" });
  }
  function setW(el, w) {
    if (!isFinite(w) || w <= 0) update(el, { width: null });
    else update(el, { width: Math.round(w) + "px" });
  }

  function compOf(el) {
    var vp = el.closest && el.closest(".demo-viewport");
    if (vp && vp.querySelector("#demoFrame")) return vp.querySelector("#demoFrame");
    var c = el.closest && el.closest(COMPS);
    return c || null;
  }

  /* ---------- 事件 ---------- */
  var drag = null;
  document.addEventListener("pointerdown", function (e) {
    if (e.button !== 0 || panel.contains(e.target)) return;
    var t = e.target;
    if (!t || t.nodeType !== 1 || t === document.body || t === document.documentElement) return;
    e.preventDefault();
    var el = e.altKey ? t : (compOf(t) || t);
    select(el);
    var tr = parseT(el);
    drag = { el: el, x: e.clientX, y: e.clientY, tx: tr[0], ty: tr[1] };
    try { el.setPointerCapture(e.pointerId); } catch (err) {}
  }, true);
  document.addEventListener("pointermove", function (e) {
    if (!drag) return;
    e.preventDefault();
    update(drag.el, { translate: Math.round(drag.tx + e.clientX - drag.x) + "px " + Math.round(drag.ty + e.clientY - drag.y) + "px" });
  }, true);
  document.addEventListener("pointerup", function () { drag = null; }, true);
  document.addEventListener("click", function (e) {
    if (panel.contains(e.target)) return;
    e.preventDefault(); e.stopPropagation();
  }, true);

  document.addEventListener("keydown", function (e) {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "SELECT")) return;
    if (e.key === "Escape") { select(null); return; }
    if (!selected) return;
    if (e.key === "Backspace" || e.key === "Delete") {
      e.preventDefault();
      selected.style.translate = ""; selected.style.width = "";
      var k = path(selected); delete store[k]; save(); syncInputs(); return;
    }
    var step = e.shiftKey ? 10 : 1;
    if (e.key === "ArrowLeft") moveBy(selected, -step, 0);
    else if (e.key === "ArrowRight") moveBy(selected, step, 0);
    else if (e.key === "ArrowUp") moveBy(selected, 0, -step);
    else if (e.key === "ArrowDown") moveBy(selected, 0, step);
    else if (e.key === "[" || e.key === "]") {
      var w = selected.getBoundingClientRect().width + (e.key === "]" ? 8 : -8);
      setW(selected, w);
    } else return;
    e.preventDefault();
  }, true);

  selBox.addEventListener("change", function () {
    var el = selBox.value ? document.querySelector(selBox.value) : null;
    select(el || null);
  });
  ix.addEventListener("change", function () { if (selected) update(selected, { translate: (parseFloat(ix.value) || 0) + "px " + parseT(selected)[1] + "px" }); });
  iy.addEventListener("change", function () { if (selected) update(selected, { translate: parseT(selected)[0] + "px " + (parseFloat(iy.value) || 0) + "px" }); });
  iw.addEventListener("change", function () { if (selected) setW(selected, parseFloat(iw.value)); });

  function cssText() {
    var out = ["/* juke layout-tune overrides（粘到 docs/index.html </style> 前） */"];
    Object.keys(store).forEach(function (k) {
      var o = store[k], d = [];
      if (o.translate) d.push("translate:" + o.translate);
      if (o.width) d.push("width:" + o.width);
      if (d.length) out.push(k + "{" + d.join(";") + "}");
    });
    return out.join("\n");
  }
  panel.querySelector("#tuneCopy").addEventListener("click", function () {
    var txt = cssText();
    try { navigator.clipboard.writeText(txt); } catch (err) {}
    console.log(txt);
    info.textContent = "已复制（也输出在控制台）";
  });
  panel.querySelector("#tuneReset").addEventListener("click", function () {
    Object.keys(store).forEach(function (k) {
      var el = document.querySelector(k);
      if (el) { el.style.translate = ""; el.style.width = ""; }
    });
    store = {}; save(); syncInputs();
  });

  syncInputs();
})();
