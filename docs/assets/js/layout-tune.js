/* 组件微调模式 v3（默认关闭）：URL 加 ?edit=1 打开。
   · 多选：Shift / Ctrl 点击 增删组件；普通点击某个已选中的组件保持多选，可整组拖动。
   · 普通点击只选「组件」（#whyCard / .pillar / .demo-bar / #demoFrame / .listen-head 等）；Alt+点击选最里层元素；
     面板下拉可直接选任意组件。
   · 底层三维窗口锁定：#ampCanvas、.stage-bg/.stage-stills/.stage-fallback、.stage/.stage-view/.scene/.shell/.listen-grid 不可选、不可动。
   · 选中后：拖动 / 方向键（1px，Shift 10px）整组移动；面板 X / Y（多选时按增量整组移动）/ W（多选时统一设宽）；
     [ / ] 宽 ±8px；退格还原选中元素；Esc 取消。
   · 「复制改动 CSS」输出覆盖规则（粘回 index.html 固化）；改动存本机 localStorage。 */
(function () {
  "use strict";
  if (!/[?&](edit|tune)=1\b/.test(location.search)) return;
  var KEY = "juke-layout-tune-v2";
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
  /* 锁定（三维窗口/底层容器）：不可选、不可拖 */
  var LOCKED = "#ampCanvas,.stage-bg,.stage-stills,.stage-fallback,.stage,.stage-view,.scene,.scene-shell,.shell,.listen-grid";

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
  panel.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:99999;width:min(330px,calc(100vw - 24px));" +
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
    '<div style="opacity:.7;margin-bottom:6px">Shift/Ctrl+点击 多选 · 拖动整组 · 方向键 · Alt+点击选最里层 · 三维层已锁定</div>' +
    '<div id="tuneInfo" style="margin:4px 0;color:#ffb24a;word-break:break-all;min-height:1.4em"></div>' +
    '<div style="display:flex;gap:6px;flex-wrap:wrap">' +
    '<button type="button" id="tuneCopy" style="all:unset;cursor:pointer;padding:4px 10px;border-radius:8px;background:#ffb24a;color:#1b1200;font-weight:600">复制改动 CSS</button>' +
    '<button type="button" id="tuneReset" style="all:unset;cursor:pointer;padding:4px 10px;border-radius:8px;background:#2a3342;color:#e6ebf2">清除本机改动</button>' +
    '</div>';
  document.body.appendChild(panel);
  var selBox = panel.querySelector("#tuneSel"), info = panel.querySelector("#tuneInfo");
  var ix = panel.querySelector("#tx"), iy = panel.querySelector("#ty"), iw = panel.querySelector("#tw");

  var selected = [];        /* 多选数组，最后一个是主选 */
  var outlined = [];
  function primary() { return selected[selected.length - 1] || null; }

  /* 下拉列出所有组件 */
  var seenSet = new Set();
  Array.prototype.forEach.call(document.querySelectorAll(PICK), function (el) {
    var k = path(el);
    if (seenSet.has(k) || el.closest(LOCKED) && !el.matches(COMPS)) return;
    seenSet.add(k);
    var o = document.createElement("option");
    o.value = k;
    o.textContent = label(el) + "  [" + k.split(" > ").slice(-2).join(" > ").slice(0, 34) + "]";
    selBox.appendChild(o);
  });

  function parseT(el) {
    var t = (el.style.translate || "").trim().split(/\s+/);
    if (!t[0] || t[0] === "none") return [0, 0];
    return [parseFloat(t[0]) || 0, parseFloat(t[1]) || 0];
  }
  function syncInputs() {
    var p = primary();
    if (!p) { ix.value = ""; iy.value = ""; iw.value = ""; info.textContent = "未选中（三维层已锁定）"; selBox.value = ""; return; }
    var t = parseT(p);
    ix.value = t[0]; iy.value = t[1];
    iw.value = p.style.width && /px$/.test(p.style.width) ? parseFloat(p.style.width) : (selected.length > 1 ? "" : "");
    var k = path(p);
    info.textContent = (selected.length > 1 ? "已选 " + selected.length + " 个 · 主选 " : "") + k.split(" > ").slice(-2).join(" > ") + " · " + t[0] + ", " + t[1] + "px" + (p.style.width ? " · w " + p.style.width : "");
    if (selected.length === 1 && seenSet.has(k)) selBox.value = k; else selBox.value = "";
  }
  function clearOutlines() {
    outlined.forEach(function (el) { el.style.outline = ""; el.style.outlineOffset = ""; });
    outlined = [];
  }
  function paintOutlines() {
    selected.forEach(function (el, i) {
      el.style.outline = (i === selected.length - 1 ? "2px solid #ffb24a" : "2px dashed #ffb24a");
      el.style.outlineOffset = "2px";
      outlined.push(el);
    });
  }
  function setSelection(list) { clearOutlines(); selected = list.filter(function (e, i, a) { return e && e.nodeType === 1 && a.indexOf(e) === i; }); paintOutlines(); syncInputs(); }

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
  }
  function setTranslate(el, tx, ty) { update(el, { translate: Math.round(tx) + "px " + Math.round(ty) + "px" }); }
  function moveGroup(els, dx, dy) {
    els.forEach(function (el) { var t = parseT(el); setTranslate(el, t[0] + dx, t[1] + dy); });
    syncInputs();
  }
  function resetEl(el) {
    el.style.translate = ""; el.style.width = "";
    var k = path(el); delete store[k]; save();
  }
  function setW(els, w) {
    els.forEach(function (el) {
      if (!isFinite(w) || w <= 0) update(el, { width: null });
      else update(el, { width: Math.round(w) + "px" });
    });
    syncInputs();
  }

  function compOf(t) {
    var vp = t.closest && t.closest(".demo-viewport");
    if (vp && vp.querySelector("#demoFrame")) return vp.querySelector("#demoFrame");
    return (t.closest && t.closest(COMPS)) || null;
  }

  /* ---------- 事件 ---------- */
  var drag = null;
  document.addEventListener("pointerdown", function (e) {
    if (e.button !== 0 || panel.contains(e.target)) return;
    var t = e.target;
    if (!t || t.nodeType !== 1 || t === document.body || t === document.documentElement) return;

    var el = null;
    if (e.altKey) {
      if (t.closest(LOCKED)) return;          /* 三维层/底层容器：锁定 */
      el = t;
    } else {
      el = compOf(t);
      if (!el) return;                         /* 点空白/三维画布/容器：不选不动 */
    }

    /* 多选：Shift / Ctrl 切换 */
    if (e.shiftKey || e.ctrlKey || e.metaKey) {
      e.preventDefault();
      var idx = selected.indexOf(el);
      var next = selected.slice();
      if (idx >= 0) next.splice(idx, 1); else next.push(el);
      setSelection(next);
      return;
    }

    e.preventDefault();
    if (selected.indexOf(el) < 0) setSelection([el]);
    else if (selected.length > 1) syncInputs();   /* 点在已选组内：整组拖 */

    /* 拖动开始：记录所有已选元素的起始 translate */
    var items = selected.map(function (s) { var tr = parseT(s); return { el: s, tx: tr[0], ty: tr[1] }; });
    drag = { x: e.clientX, y: e.clientY, items: items };
    try { el.setPointerCapture(e.pointerId); } catch (err) {}
  }, true);
  document.addEventListener("pointermove", function (e) {
    if (!drag) return;
    e.preventDefault();
    var dx = Math.round(e.clientX - drag.x), dy = Math.round(e.clientY - drag.y);
    drag.items.forEach(function (it) { setTranslate(it.el, it.tx + dx, it.ty + dy); });
    syncInputs();
  }, true);
  document.addEventListener("pointerup", function () { drag = null; }, true);
  document.addEventListener("click", function (e) {
    if (panel.contains(e.target)) return;
    e.preventDefault(); e.stopPropagation();
  }, true);

  document.addEventListener("keydown", function (e) {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "SELECT" || e.target.tagName === "TEXTAREA")) return;
    if (e.key === "Escape") { setSelection([]); return; }
    if (!selected.length) return;
    if (e.key === "Backspace" || e.key === "Delete") {
      e.preventDefault();
      selected.forEach(resetEl);
      syncInputs();
      return;
    }
    var step = e.shiftKey ? 10 : 1;
    if (e.key === "ArrowLeft") moveGroup(selected, -step, 0);
    else if (e.key === "ArrowRight") moveGroup(selected, step, 0);
    else if (e.key === "ArrowUp") moveGroup(selected, 0, -step);
    else if (e.key === "ArrowDown") moveGroup(selected, 0, step);
    else if (e.key === "[" || e.key === "]") {
      var p = primary(), w = p.getBoundingClientRect().width + (e.key === "]" ? 8 : -8);
      setW(selected, w);
    } else return;
    e.preventDefault();
  }, true);

  selBox.addEventListener("change", function () {
    var el = selBox.value ? document.querySelector(selBox.value) : null;
    setSelection(el ? [el] : []);
  });
  ix.addEventListener("change", function () {
    var p = primary(); if (!p) return;
    var cur = parseT(p)[0], v = parseFloat(ix.value) || 0;
    if (selected.length > 1) moveGroup(selected, v - cur, 0);
    else { setTranslate(p, v, parseT(p)[1]); syncInputs(); }
  });
  iy.addEventListener("change", function () {
    var p = primary(); if (!p) return;
    var cur = parseT(p)[1], v = parseFloat(iy.value) || 0;
    if (selected.length > 1) moveGroup(selected, 0, v - cur);
    else { setTranslate(p, parseT(p)[0], v); syncInputs(); }
  });
  iw.addEventListener("change", function () { if (selected.length) setW(selected, parseFloat(iw.value)); });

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
