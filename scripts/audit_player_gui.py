#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JazzAmbient 桌面 GUI 视觉合规审计（只读）。

默认依次审计：
  首次引导 1/2/3 → 现在 → 演奏（选方式/旋律/律动/姿态）→ 设置
视口：1280×800、1024×700。
浏览器：agent-browser（优先）→ playwright → selenium。

用法：
  python scripts/audit_player_gui.py
  python scripts/audit_player_gui.py --url http://127.0.0.1:5402/player
  python scripts/audit_player_gui.py --url web/templates/player.html --sizes 1280x800
  python scripts/audit_player_gui.py --json-out <临时文件>
不修改页面、不启停 5400/5401、不写设计代码。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URLS = [
    "http://127.0.0.1:5411/player",
    "http://127.0.0.1:5402/player",
    "http://127.0.0.1:5400/player",
]
DEFAULT_SIZES = [(1280, 800), (1024, 700)]
ALLOWED_FONT_SIZES = {12.0, 14.0, 16.0, 20.0, 32.0, 56.0}
ALLOWED_RADII = {4.0, 8.0, 12.0, 16.0, 999.0}
REQUIRED_ROLES = [
    "surface", "surface-container-low", "surface-container", "surface-container-high",
    "primary", "on-primary", "primary-container", "secondary-container",
    "outline", "on-surface", "on-surface-variant",
]
ENGINEERING_RE = re.compile(
    r"(?<![A-Za-z])(BPM|density|tension|airiness|swing)(?![A-Za-z])"
    r"|通道音量|段落结构|stem\s*volume|section\s*structure"
    r"|密度|张力|留白度|摇摆值|速度值|每通道音量|段落编排",
    re.IGNORECASE,
)
ANNOTATION_RE = re.compile(
    r"此按钮|该按钮|本按钮|用于|点击此处|点此|操作说明|使用说明|说明：|This button|Click here|Use this to",
    re.IGNORECASE,
)


class BrowserError(RuntimeError):
    pass


class AgentBrowser:
    name = "agent-browser"

    def __init__(self) -> None:
        self.exe = find_agent_browser()
        self.node = shutil.which("node")
        self.session = f"jazz-gui-audit-{os.getpid()}"
        self.started = False

    def _cmd(self, args: list[str]) -> list[str]:
        if self.exe.lower().endswith(".js"):
            if not self.node:
                raise BrowserError("找到 agent-browser.js，但未找到 node")
            return [self.node, self.exe, "--session", self.session, *args, "--json"]
        return [self.exe, "--session", self.session, *args, "--json"]

    def call(self, args: list[str], stdin: Optional[str] = None, timeout: int = 90) -> Any:
        # agent-browser 首次启动会驻留一个后台 daemon；若用 PIPE 捕获输出，
        # daemon 会继承 stdout 句柄导致 Python 一直等 EOF。改为临时文件收集。
        # 不立即删除文件：Windows 上 daemon 可能仍持有句柄，放到系统临时目录即可。
        tmp_root = Path(tempfile.gettempdir()) / f"jazz-gui-audit-{os.getpid()}"
        tmp_root.mkdir(parents=True, exist_ok=True)
        stamp = f"{time.time_ns()}-{os.getpid()}"
        out_path = tmp_root / f"stdout-{stamp}.txt"
        err_path = tmp_root / f"stderr-{stamp}.txt"
        with open(out_path, "w", encoding="utf-8") as fo, open(err_path, "w", encoding="utf-8") as fe:
            try:
                proc = subprocess.run(
                    self._cmd(args), input=stdin, text=True, encoding="utf-8", errors="replace",
                    stdout=fo, stderr=fe, timeout=timeout, cwd=str(ROOT),
                )
            except subprocess.TimeoutExpired as exc:
                raise BrowserError(f"agent-browser 超时: {' '.join(args)}") from exc
        out = out_path.read_text(encoding="utf-8", errors="replace").strip()
        err = err_path.read_text(encoding="utf-8", errors="replace").strip()
        if not out:
            raise BrowserError(f"agent-browser 无输出: {' '.join(args)}; stderr={err[:400]}")
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            lines = [ln for ln in out.splitlines() if ln.strip().startswith("{")]
            if not lines:
                raise BrowserError(f"无法解析 agent-browser 输出: {out[:800]}")
            payload = json.loads(lines[-1])
        if not payload.get("success", False):
            raise BrowserError(f"agent-browser 失败: {payload.get('error') or payload}")
        return payload.get("data") or {}

    def open(self, url: str, width: int, height: int, reset_onboarding: bool = True) -> None:
        self.call(["set", "viewport", str(width), str(height), "1"], timeout=30)
        self.call(["open", url], timeout=60)
        self.started = True
        time.sleep(0.8)
        if reset_onboarding:
            try:
                self.eval_js("localStorage.removeItem('jazzambient.onboarded.v1');localStorage.removeItem('jazzambient.onboarded.v2');sessionStorage.clear();location.reload();'reload'")
            except Exception:
                pass
            time.sleep(1.5)

    def click(self, selector: str) -> None:
        self.call(["click", selector], timeout=30)
        time.sleep(0.55)

    def eval_js(self, script: str, timeout: int = 60) -> Any:
        data = self.call(["eval", "--stdin"], stdin=script, timeout=timeout)
        result = data.get("result")
        if isinstance(result, str):
            try:
                return json.loads(result)
            except json.JSONDecodeError:
                return result
        return result

    def screenshot(self, path: str) -> None:
        self.call(["screenshot", path], timeout=30)

    def errors(self) -> list[Any]:
        try:
            data = self.call(["errors"], timeout=20)
            return data.get("errors") or []
        except Exception:
            return []

    def close(self) -> None:
        if self.started:
            try:
                self.call(["close"], timeout=20)
            except Exception:
                pass


class PlaywrightBrowser:
    name = "playwright"

    def __init__(self) -> None:
        from playwright.sync_api import sync_playwright  # type: ignore
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.launch(headless=True)
        self.page = None

    def open(self, url: str, width: int, height: int, reset_onboarding: bool = True) -> None:
        if self.page is None:
            self.page = self.browser.new_page(viewport={"width": width, "height": height})
        else:
            self.page.set_viewport_size({"width": width, "height": height})
        self.page.goto(url, wait_until="load", timeout=60000)
        if reset_onboarding:
            self.page.evaluate("localStorage.removeItem('jazzambient.onboarded.v1');localStorage.removeItem('jazzambient.onboarded.v2');sessionStorage.clear();location.reload()")
            self.page.wait_for_timeout(1500)
        else:
            self.page.wait_for_timeout(800)

    def click(self, selector: str) -> None:
        self.page.click(selector)
        self.page.wait_for_timeout(550)

    def eval_js(self, script: str, timeout: int = 60) -> Any:
        result = self.page.evaluate(script)
        if isinstance(result, str):
            try:
                return json.loads(result)
            except json.JSONDecodeError:
                return result
        return result

    def errors(self) -> list[Any]:
        try:
            return [m.text for m in self.page.console_messages if m.type == "error"]
        except Exception:
            return []

    def close(self) -> None:
        try:
            self.browser.close()
            self._pw.stop()
        except Exception:
            pass


class SeleniumBrowser:
    name = "selenium"

    def __init__(self) -> None:
        from selenium import webdriver  # type: ignore
        from selenium.webdriver.chrome.options import Options  # type: ignore
        opts = Options()
        opts.add_argument("--headless=new")
        opts.add_argument("--disable-gpu")
        self.driver = webdriver.Chrome(options=opts)

    def open(self, url: str, width: int, height: int, reset_onboarding: bool = True) -> None:
        self.driver.set_window_size(width, height)
        self.driver.get(url)
        if reset_onboarding:
            self.driver.execute_script("localStorage.removeItem('jazzambient.onboarded.v1');localStorage.removeItem('jazzambient.onboarded.v2');sessionStorage.clear();location.reload();")
        time.sleep(1.6)

    def click(self, selector: str) -> None:
        self.driver.find_element("css selector", selector).click()
        time.sleep(0.55)

    def eval_js(self, script: str, timeout: int = 60) -> Any:
        result = self.driver.execute_script(script)
        if isinstance(result, str):
            try:
                return json.loads(result)
            except json.JSONDecodeError:
                return result
        return result

    def errors(self) -> list[Any]:
        try:
            return list(self.driver.get_log("browser"))
        except Exception:
            return []

    def close(self) -> None:
        try:
            self.driver.quit()
        except Exception:
            pass


def find_agent_browser() -> str:
    for name in ("agent-browser", "agent-browser.cmd", "agent-browser.exe"):
        found = shutil.which(name)
        if found:
            return found
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        for rel in [
            "npm/node_modules/agent-browser/bin/agent-browser-win32-x64.exe",
            "npm/node_modules/agent-browser/bin/agent-browser.js",
        ]:
            candidate = Path(appdata) / rel
            if candidate.exists():
                return str(candidate)
    raise BrowserError("未找到 agent-browser")


def make_browser() -> Any:
    errors: list[str] = []
    try:
        return AgentBrowser()
    except Exception as exc:
        errors.append(f"agent-browser: {exc}")
    try:
        import playwright  # noqa: F401
        return PlaywrightBrowser()
    except Exception as exc:
        errors.append(f"playwright: {exc}")
    try:
        import selenium  # noqa: F401
        return SeleniumBrowser()
    except Exception as exc:
        errors.append(f"selenium: {exc}")
    raise BrowserError("没有可用的无头浏览器：" + " | ".join(errors))


AUDIT_STATE_JS = r"""
(() => {
  const root = document.querySelector('.screen.active') || document.body;
  const px = v => Math.round((parseFloat(v) || 0) * 100) / 100;
  const visible = el => {
    if (!el || el.nodeType !== 1) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0.01 && r.height > 0.01;
  };
  const ownText = el => {
    let s = '';
    for (const n of el.childNodes) if (n.nodeType === 3) s += n.textContent;
    return s.replace(/\s+/g, ' ').trim();
  };
  const label = el => (el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('placeholder') || ownText(el) || el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const selectorFor = el => {
    if (!el || el.nodeType !== 1) return '';
    if (el.id) {
      try { const s = '#' + CSS.escape(el.id); if (document.querySelectorAll(s).length === 1) return s; } catch (e) {}
    }
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur !== document.documentElement && parts.length < 6) {
      let seg = cur.tagName.toLowerCase();
      if (cur.classList && cur.classList.length) seg += [...cur.classList].filter(Boolean).slice(0, 2).map(c => '.' + CSS.escape(c)).join('');
      const parent = cur.parentElement;
      if (parent) {
        const sibs = [...parent.children].filter(x => x.tagName === cur.tagName);
        if (sibs.length > 1) seg += ':nth-of-type(' + (sibs.indexOf(cur) + 1) + ')';
      }
      parts.unshift(seg);
      try { const s = parts.join(' > '); if (document.querySelectorAll(s).length === 1) return s; } catch (e) {}
      cur = parent;
    }
    return parts.join(' > ');
  };
  const parseColor = input => {
    if (!input) return { r: 0, g: 0, b: 0, a: 0 };
    const s = String(input).trim().toLowerCase();
    if (s === 'transparent' || s === 'none') return { r: 0, g: 0, b: 0, a: 0 };
    if (s[0] === '#') {
      let h = s.slice(1);
      if (h.length === 3 || h.length === 4) h = h.split('').map(c => c + c).join('');
      if (h.length >= 6) return { r: parseInt(h.slice(0,2),16), g: parseInt(h.slice(2,4),16), b: parseInt(h.slice(4,6),16), a: h.length === 8 ? parseInt(h.slice(6,8),16)/255 : 1 };
    }
    const m = s.match(/^rgba?\(([^)]+)\)$/i);
    if (m) {
      const nums = m[1].split(/[,\s/]+/).filter(Boolean).map(Number);
      if (nums.length >= 3) return { r: nums[0], g: nums[1], b: nums[2], a: nums.length > 3 ? nums[3] : 1 };
    }
    return { r: 0, g: 0, b: 0, a: 0 };
  };
  const rgb = c => 'rgb(' + Math.round(c.r) + ', ' + Math.round(c.g) + ', ' + Math.round(c.b) + ')';
  const rgba = c => c.a >= 0.999 ? rgb(c) : 'rgba(' + Math.round(c.r) + ', ' + Math.round(c.g) + ', ' + Math.round(c.b) + ', ' + (Math.round(c.a*100)/100) + ')';
  const blend = (fg, bg) => ({ r: fg.r*fg.a + bg.r*(1-fg.a), g: fg.g*fg.a + bg.g*(1-fg.a), b: fg.b*fg.a + bg.b*(1-fg.a), a: 1 });
  const lum = c => {
    const cv = v => { v = v/255; return v <= 0.04045 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); };
    return 0.2126*cv(c.r) + 0.7152*cv(c.g) + 0.0722*cv(c.b);
  };
  const contrast = (a, b) => {
    const x = lum(a), y = lum(b);
    return Math.round(((Math.max(x,y)+0.05)/(Math.min(x,y)+0.05))*100)/100;
  };
  const hue = c => {
    const r=c.r/255,g=c.g/255,b=c.b/255,max=Math.max(r,g,b),min=Math.min(r,g,b),d=max-min;
    if (d<0.001) return -1;
    let h=max===r?((g-b)/d)%6:max===g?(b-r)/d+2:(r-g)/d+4;
    h*=60; return h<0?h+360:h;
  };
  const sat = c => {
    const r=c.r/255,g=c.g/255,b=c.b/255,max=Math.max(r,g,b),min=Math.min(r,g,b);
    return max===0?0:(max-min)/max;
  };
  const bgCandidates = el => {
    const chain=[]; let cur=el;
    while (cur && cur.nodeType===1) { chain.unshift(cur); cur=cur.parentElement; }
    let bg={r:15,g:19,b:24,a:1};
    for (const node of chain) {
      const cs=getComputedStyle(node), c=parseColor(cs.backgroundColor);
      if (c.a>0) bg=blend(c,bg);
    }
    const img=getComputedStyle(el).backgroundImage;
    const found=[];
    if (img && img!=='none') {
      for (const m of String(img).matchAll(/rgba?\([^)]+\)/gi)) found.push(parseColor(m[0]));
      for (const m of String(img).matchAll(/#[0-9a-f]{3,8}/gi)) found.push(parseColor(m[0]));
    }
    const good=found.filter(c=>c.a>0.05);
    return good.length?good.map(c=>blend(c,bg)):[bg];
  };
  const all=[...root.querySelectorAll('*')].filter(visible);
  const textEls=all.filter(el=>{
    const tag=el.tagName;
    if (ownText(el)) return true;
    if (['H1','H2','H3','H4','H5','H6'].includes(tag) && (el.innerText||'').trim()) return true;
    if (tag === 'TEXTAREA' || tag === 'SELECT') return !!(el.value || el.getAttribute('placeholder'));
    if (tag === 'INPUT') {
      const type = (el.type || 'text').toLowerCase();
      return ['text','search','email','password','number','tel','url'].includes(type) && !!(el.value || el.getAttribute('placeholder'));
    }
    return false;
  });

  const tokenNames = %TOKEN_NAMES%;
  const tokens = {};
  for (const name of tokenNames) {
    for (const prefix of ['--md-','--m3-','--']) {
      const val = getComputedStyle(document.documentElement).getPropertyValue(prefix+name).trim();
      if (val) { tokens[prefix+name] = val; break; }
    }
  }
  const tokenColors = Object.entries(tokens).map(([k,v])=>[k,parseColor(v)]).filter(([k,c])=>c.a>0);

  // 字号 / 文本块
  const fontSizeMap = {};
  for (const el of textEls) {
    const v = Math.round(parseFloat(getComputedStyle(el).fontSize) * 10) / 10;
    if (!fontSizeMap[v]) fontSizeMap[v] = [];
    if (fontSizeMap[v].length < 3) fontSizeMap[v].push({selector: selectorFor(el), text: label(el)});
  }
  const fontSizes = Object.keys(fontSizeMap).map(Number).sort((a,b)=>a-b);
  const fontSizeExamples = Object.fromEntries(fontSizes.map(v => [v, fontSizeMap[v]]));
  const longTexts=[];
  const textSeen=new Set();
  for (const el of all) {
    const txt=ownText(el);
    if (!txt || textSeen.has(txt) || ['SCRIPT','STYLE'].includes(el.tagName)) continue;
    textSeen.add(txt);
    if (txt.length>30) longTexts.push({selector:selectorFor(el), text:txt, length:txt.length});
  }
  longTexts.sort((a,b)=>b.length-a.length);

  // 文案总量（每个文本节点只计一次）
  let copyChars=0;
  const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const n=walker.currentNode, p=n.parentElement;
    if (!p || ['SCRIPT','STYLE'].includes(p.tagName) || !visible(p)) continue;
    copyChars += (n.textContent||'').replace(/\s+/g,'').length;
  }

  // 颜色 / 对比度
  const textColors={}, contrastRows=[], contrastFails=[];
  for (const el of textEls) {
    const cs=getComputedStyle(el), fs=parseFloat(cs.fontSize), fg=parseColor(cs.color);
    let min=Infinity, minBg=null;
    for (const bg of bgCandidates(el)) {
      const r=contrast(blend(fg,bg),bg);
      if (r<min) { min=r; minBg=bg; }
    }
    const threshold=fs>=24?3:4.5;
    const row={selector:selectorFor(el),text:label(el),fontSize:fs,color:rgba(fg),background:rgba(minBg),contrast:min,threshold};
    contrastRows.push(row);
    if (min<threshold) contrastFails.push(row);
    const k=rgba(fg); textColors[k]=(textColors[k]||0)+1;
  }
  contrastRows.sort((a,b)=>a.contrast-b.contrast);

  // 边框对比度
  const borderFails=[];
  for (const el of all) {
    if (el.closest('[aria-hidden="true"]')) continue;
    const cs=getComputedStyle(el);
    for (const side of ['Top','Right','Bottom','Left']) {
      if (!parseFloat(cs['border'+side+'Width']) || cs['border'+side+'Style']==='none') continue;
      const bc=parseColor(cs['border'+side+'Color']);
      if (bc.a<0.05) continue;
      const ownBg=parseColor(cs.backgroundColor);
      if (ownBg.a>0.5 && Math.abs(bc.r-ownBg.r)<=2 && Math.abs(bc.g-ownBg.g)<=2 && Math.abs(bc.b-ownBg.b)<=2) continue;
      let min=Infinity; for (const bg of bgCandidates(el)) min=Math.min(min,contrast(blend(bc,bg),bg));
      if (min<3.0) borderFails.push({selector:selectorFor(el),side,color:rgba(bc),contrast:min,threshold:3});
    }
  }

  // 背景与令牌
  const unmatchedColors={};
  const pureBg=[];
  const chromatic={};
  for (const el of all) {
    if (el.closest('[aria-hidden="true"]') || el.tagName==='CANVAS') continue;
    const cs=getComputedStyle(el);
    const props=['backgroundColor','color','borderTopColor','borderLeftColor','outlineColor'];
    for (const prop of props) {
      const c=parseColor(cs[prop]);
      if (c.a<0.05) continue;
      if (prop==='backgroundColor' && c.a>=0.999 && ((c.r===0&&c.g===0&&c.b===0)||(c.r===255&&c.g===255&&c.b===255))) pureBg.push({selector:selectorFor(el),color:rgb(c)});
      let matched=false;
      for (const [,tc] of tokenColors) if (Math.abs(c.r-tc.r)<=2 && Math.abs(c.g-tc.g)<=2 && Math.abs(c.b-tc.b)<=2) { matched=true; break; }
      if (!matched && c.a>=0.5) {
        const k=rgba(c); if (!unmatchedColors[k]) unmatchedColors[k]={count:0,samples:[]};
        unmatchedColors[k].count++; if (unmatchedColors[k].samples.length<3) unmatchedColors[k].samples.push(selectorFor(el));
      }
      const chroma = Math.max(c.r,c.g,c.b) - Math.min(c.r,c.g,c.b);
      if (sat(c)>0.38 && chroma>=30 && c.a>0.1) {
        const h=Math.round(hue(c)/30)*30; const key=String(((h%360)+360)%360);
        if (!chromatic[key]) chromatic[key]={count:0,sample:rgba(c)};
        chromatic[key].count++;
      }
    }
  }

  // 形状
  const radiusValues={}, radiusViolations=[];
  for (const el of all) {
    if (el.closest('[aria-hidden="true"]')) continue;
    const cs=getComputedStyle(el), r=el.getBoundingClientRect();
    const hasBg=parseColor(cs.backgroundColor).a>0.05;
    const borderSides=['Top','Right','Bottom','Left'].filter(s=>parseFloat(cs['border'+s+'Width'])>0 && cs['border'+s+'Style']!=='none').length;
    const hasBorder=borderSides>=4;  // 单/双边分隔线是行/区的内部线，不是独立形状
    if (!hasBg && !hasBorder) continue;
    // 全宽布局带（appbar / mood strip / screen）允许 0 圆角；复合乐器键单独豁免。
    if (r.width >= innerWidth*0.95) continue;
    if (el.matches('.key-white,.key-black,.key-black .black-visual')) continue;
    for (const corner of ['borderTopLeftRadius','borderTopRightRadius','borderBottomRightRadius','borderBottomLeftRadius']) {
      let raw=cs[corner].split(/\s+/)[0]; let v=parseFloat(raw);
      if (raw.endsWith('%')) v=v/100*Math.min(r.width,r.height);
      v=Math.round(v*2)/2;
      radiusValues[v]=(radiusValues[v]||0)+1;
      if (![4,8,12,16,999].includes(v)) radiusViolations.push({selector:selectorFor(el),corner,value:raw,px:v});
    }
  }

  // 点击区（含复合乐器键，用于严格口径）
  const controlSel='button,input,select,textarea,a[href],[role="button"],[role="radio"],[role="switch"],[role="slider"],[role="tab"],[tabindex]';
  const controlSet=new Set([...root.querySelectorAll(controlSel)]);
  const controls=[]; const smallTargets=[];
  for (const el of controlSet) {
    if (!visible(el) || (el.tagName==='INPUT' && el.type==='hidden')) continue;
    const r=el.getBoundingClientRect();
    const row={selector:selectorFor(el),tag:el.tagName.toLowerCase(),label:label(el),width:Math.round(r.width*10)/10,height:Math.round(r.height*10)/10};
    controls.push(row);
    if (r.width<48 || r.height<48) smallTargets.push(row);
  }
  // 主操作
  const primaryEls=all.filter(el=>el.matches('.filled-button,.play-main,.fab,[data-primary="true"],button.primary,.btn-primary'));
  const primaries=primaryEls.map(el=>{const r=el.getBoundingClientRect();return{selector:selectorFor(el),label:label(el),width:Math.round(r.width),height:Math.round(r.height),disabled:!!el.disabled,ariaDisabled:el.getAttribute('aria-disabled')}});

  // H1
  const h1s=all.filter(el=>el.tagName==='H1').map(el=>({selector:selectorFor(el),text:label(el),fontSize:parseFloat(getComputedStyle(el).fontSize)}));

  // 状态层规则
  const layer={hover:[],focus:[],pressed:[]}; const focusRules=[];
  const walk=rules=>{for(const rule of rules){if(rule.cssRules&&rule.cssRules.length)walk(rule.cssRules);if(!rule.selectorText)continue;
    const st=rule.style||{};
    if(/:hover/.test(rule.selectorText) && (parseFloat(st.opacity)===0.08 || /rgba\([^)]*,\s*0?\.08\)/.test(st.background||''))) layer.hover.push(rule.selectorText.split(':hover')[0].trim());
    if(/:focus-visible/.test(rule.selectorText) && (parseFloat(st.opacity)===0.12 || (st.outlineWidth&&parseFloat(st.outlineWidth)>=2))) { layer.focus.push(rule.selectorText.split(':focus-visible')[0].trim()); focusRules.push(rule.cssText.slice(0,180)); }
    if(/:active/.test(rule.selectorText) && (parseFloat(st.opacity)===0.12 || /rgba\([^)]*,\s*0?\.12\)/.test(st.background||''))) layer.pressed.push(rule.selectorText.split(':active')[0].trim());
  }};
  for(const sheet of document.styleSheets){try{walk(sheet.cssRules)}catch(e){}}
  const missingFocus=[...new Set(layer.hover.filter(x=>!layer.focus.includes(x)))];
  const shadows=all.filter(el=>{const s=getComputedStyle(el).boxShadow;return s&&s!=='none'}).map(el=>({selector:selectorFor(el),shadow:getComputedStyle(el).boxShadow.slice(0,120)}));

  // 布局
  const de=document.documentElement, body=document.body;
  const overflow={clientWidth:de.clientWidth,scrollWidth:de.scrollWidth,clientHeight:de.clientHeight,scrollHeight:de.scrollHeight,bodyScrollWidth:body.scrollWidth,bodyScrollHeight:body.scrollHeight,horizontal:de.scrollWidth>de.clientWidth+1||body.scrollWidth>de.clientWidth+1,vertical:de.scrollHeight>de.clientHeight+1};
  const offscreen=all.filter(el=>{const r=el.getBoundingClientRect();return r.right>innerWidth+1||r.left<-1}).map(el=>{const r=el.getBoundingClientRect();return{selector:selectorFor(el),left:Math.round(r.left),right:Math.round(r.right)}});
  const overlapCandidates=all.filter(el=>el.matches('h1,h2,p,button,a[href],input,select,textarea,[role="button"],[role="radio"],[role="switch"],[role="slider"],img,svg'))
    .filter(el=>!el.matches('.key-white,.key-black,.black-visual'))
    .filter(el=>ownText(el)||['IMG','SVG','INPUT','SELECT','TEXTAREA','BUTTON'].includes(el.tagName));
  const overlaps=[];
  for(let i=0;i<overlapCandidates.length;i++)for(let j=i+1;j<overlapCandidates.length;j++){
    const a=overlapCandidates[i],b=overlapCandidates[j];
    if(a.contains(b)||b.contains(a))continue;
    const ra=a.getBoundingClientRect(),rb=b.getBoundingClientRect();
    const x=Math.max(0,Math.min(ra.right,rb.right)-Math.max(ra.left,rb.left));
    const y=Math.max(0,Math.min(ra.bottom,rb.bottom)-Math.max(ra.top,rb.top));
    if(x<=1||y<=1)continue;
    const minArea=Math.min(ra.width*ra.height,rb.width*rb.height);
    if(minArea<=0)continue;
    const ratio=x*y/minArea;
    if(ratio>=0.15)overlaps.push({a:selectorFor(a),b:selectorFor(b),ratio:Math.round(ratio*100)/100,width:Math.round(x),height:Math.round(y)});
  }
  const fixedBars=all.filter(el=>{const cs=getComputedStyle(el);if(!['fixed','sticky'].includes(cs.position))return false;const r=el.getBoundingClientRect();return r.width>=innerWidth*0.6&&(Math.abs(r.top)<=2||Math.abs(innerHeight-r.bottom)<=2)}).map(el=>({selector:selectorFor(el),height:Math.round(el.getBoundingClientRect().height)}));

  // 可访问性 / 引导
  const unnamed=[];
  for(const el of root.querySelectorAll('button,[role="button"],a[href]')){
    if(!visible(el))continue;
    const name=(el.getAttribute('aria-label')||'').trim()||(el.getAttribute('title')||'').trim()||(el.innerText||'').trim()||[...el.querySelectorAll('img[alt]')].map(x=>x.alt).join(' ').trim();
    if(!name)unnamed.push({selector:selectorFor(el),html:el.outerHTML.slice(0,200)});
  }
  const dots=root.querySelector('.dots');
  const stepIndicator=dots&&visible(dots)?{selector:selectorFor(dots),count:dots.querySelectorAll('span').length,active:dots.querySelectorAll('span.active').length,ariaHidden:dots.getAttribute('aria-hidden')}:null;
  let focusStyle=null;
  for(const sheet of document.styleSheets){
    try{
      for(const rule of sheet.cssRules){
        if(!rule.selectorText||!rule.selectorText.includes(':focus-visible')||!rule.style) continue;
        const raw=rule.style.outline||rule.style.outlineWidth||'';
        const m=String(raw).match(/(\d+(?:\.\d+)?)px/);
        if(!m) continue;
        focusStyle={selector:rule.selectorText,width:parseFloat(m[1]),style:rule.style.outlineStyle,color:rule.style.outlineColor};
        break;
      }
    }catch(e){}
    if(focusStyle) break;
  }

  // 实时频谱证据
  const spectrumCanvas=root.querySelector('#spectrum,canvas[aria-label*="频谱"]');
  const spectrumBars=[...root.querySelectorAll('.spectrum-bar,[data-spectrum-bar]')].filter(visible);
  let canvasStats=null;
  if(spectrumCanvas){
    try{
      const cctx=spectrumCanvas.getContext('2d');
      const cw=spectrumCanvas.width, ch=spectrumCanvas.height;
      const data=cctx.getImageData(0,0,cw,ch).data;
      let sum=0, nonBg=0, total=0, upperAmber=0, lowerAmber=0, upperTotal=0, lowerTotal=0;
      const baselineY=Math.round(ch*0.72);
      for(let y=0;y<ch;y+=4){
        for(let x=0;x<cw;x+=4){
          const i=(y*cw+x)*4, r=data[i], g=data[i+1], b=data[i+2], a=data[i+3];
          sum=(sum+r*3+g*5+b*7)%1000000007;
          if(a>5 && Math.abs(r-11)+Math.abs(g-14)+Math.abs(b-18)>18) nonBg++;
          total++;
          const amber=a>5 && r>50 && r>g*1.15 && g>b*1.15;
          if(y<baselineY){upperTotal++; if(amber)upperAmber++;}
          else {lowerTotal++; if(amber)lowerAmber++;}
        }
      }
      canvasStats={width:cw,height:ch,hash:sum,nonBgRatio:total?Math.round(nonBg/total*10000)/10000:0,upperAmberRatio:upperTotal?Math.round(upperAmber/upperTotal*10000)/10000:0,lowerAmberRatio:lowerTotal?Math.round(lowerAmber/lowerTotal*10000)/10000:0};
    }catch(e){}
  }
  const spectrumRequests=performance.getEntriesByType('resource').filter(r=>r.name.indexOf('/api/spectrum')>=0).map(r=>({name:r.name,duration:Math.round(r.duration)})).slice(-8);
  const spectrumBox=spectrumCanvas?spectrumCanvas.getBoundingClientRect():null;
  const nowMain=root.querySelector('.home-content,.now-main,.stage,.now-screen main');
  const contentBox=nowMain?nowMain.getBoundingClientRect():root.getBoundingClientRect();
  const spectrumWidthRatio=spectrumBox&&contentBox.width?Math.round(spectrumBox.width/contentBox.width*1000)/1000:0;
  const reflectionEl=root.querySelector('[class*="reflect" i],[id*="reflect" i],[class*="mirror" i],[id*="mirror" i]');
  const maxText=textEls.reduce((best,el)=>{const fs=parseFloat(getComputedStyle(el).fontSize);return !best||fs>best.fontSize?{selector:selectorFor(el),text:label(el),fontSize:fs}:best;},null);
  const primaryToken=tokenColors.find(([k])=>/primary$/.test(k));
  const solidPrimary=[...root.querySelectorAll('button,[role="button"]')].filter(el=>{
    if(!visible(el)) return false;
    const c=parseColor(getComputedStyle(el).backgroundColor);
    return primaryToken&&c.a>=0.9&&Math.abs(c.r-primaryToken[1].r)<=2&&Math.abs(c.g-primaryToken[1].g)<=2&&Math.abs(c.b-primaryToken[1].b)<=2;
  }).map(el=>({selector:selectorFor(el),label:label(el)}));
  const titleEl=maxText?document.querySelector(maxText.selector):null;
  let infoBox=null;
  if(titleEl){
    try{
      const rg=document.createRange(); rg.selectNodeContents(titleEl);
      const rr=rg.getBoundingClientRect();
      infoBox={left:rr.left,width:rr.width};
    }catch(e){infoBox=titleEl.getBoundingClientRect();}
  }
  const asymmetry=infoBox?{centerX:Math.round(infoBox.left+infoBox.width/2),viewportCenter:Math.round(innerWidth/2),offsetRatio:Math.round(Math.abs((infoBox.left+infoBox.width/2)-innerWidth/2)/innerWidth*1000)/1000}:null;
  const titlebar=document.querySelector('.titlebar,[role="titlebar"],[data-titlebar]');
  const dragRegions=[...document.querySelectorAll('.pywebview-drag-region,[data-drag-region]')].filter(visible);
  const winButtons=[...document.querySelectorAll('[data-window-action],.window-btn,.window-control,[class*="window-button" i]')].filter(visible);
  const titlebarBox=titlebar?titlebar.getBoundingClientRect():null;
  const dragOverlap=[];
  for(const d of dragRegions){const dr=d.getBoundingClientRect();for(const b of winButtons){const br=b.getBoundingClientRect();const x=Math.max(0,Math.min(dr.right,br.right)-Math.max(dr.left,br.left));const y=Math.max(0,Math.min(dr.bottom,br.bottom)-Math.max(dr.top,br.top));if(x>0&&y>0)dragOverlap.push({drag:selectorFor(d),button:selectorFor(b),width:Math.round(x),height:Math.round(y)});}}

  // 工程参数泄漏 / 注释式文案（只扫可见文本与可访问名称）
  const engineeringTexts=[];
  const annotationTexts=[];
  const engRe=/(?<![A-Za-z])(BPM|density|tension|airiness|swing)(?![A-Za-z])|通道音量|段落结构|stem\s*volume|section\s*structure|密度|张力|留白度|摇摆值|速度值|每通道音量|段落编排/i;
  const annRe=/此按钮|该按钮|本按钮|用于|点击此处|点此|操作说明|使用说明|说明：|This button|Click here|Use this to/i;
  const tw=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
  while(tw.nextNode()){
    const node=tw.currentNode, p=node.parentElement;
    if(!p || ['SCRIPT','STYLE'].includes(p.tagName) || !visible(p)) continue;
    const txt=(node.textContent||'').replace(/\s+/g,' ').trim();
    if(!txt) continue;
    if(engRe.test(txt)) engineeringTexts.push({where:'text',text:txt.slice(0,120),selector:selectorFor(p)});
    if(annRe.test(txt)) annotationTexts.push({where:'text',text:txt.slice(0,120),selector:selectorFor(p)});
  }
  for(const el of root.querySelectorAll('[aria-label],[title],[placeholder],[alt]')){
    if(!visible(el)) continue;
    for(const attr of ['aria-label','title','placeholder','alt']){
      const v=el.getAttribute(attr);
      if(!v) continue;
      if(engRe.test(v)) engineeringTexts.push({where:attr,text:v.slice(0,120),selector:selectorFor(el)});
      if(annRe.test(v)) annotationTexts.push({where:attr,text:v.slice(0,120),selector:selectorFor(el)});
    }
  }
  const moodHint=!!root.querySelector('.mood-title,.mood-strip,[data-composite="mood-picker"]') || /换个气氛|选择气氛/.test(root.innerText||'');

  // 当前状态推断
  const onboardVisual=root.querySelector('.onboard-visual[style*="display: flex"],.onboard-visual[style*="display:flex"]');
  const activeStep=root.querySelector('.step-label.active');
  const shownArea=['Melody','Rhythm','Sensor'].map(n=>root.querySelector('#area'+n)).find(el=>el&&getComputedStyle(el).display!=='none');
  return JSON.stringify({
    viewport:{width:innerWidth,height:innerHeight},
    screen:root.dataset?root.dataset.screen:null,
    title:document.title,
    state:{onboardStep:onboardVisual?Number(onboardVisual.dataset.onboardVisual):null,playStep:activeStep?Number(activeStep.dataset.step):null,mode:shownArea?shownArea.id.replace('area','').toLowerCase():null},
    inventory:[...document.querySelectorAll('[data-screen]')].map(el=>el.dataset.screen),
    typography:{fontSizes,fontSizeExamples,longTexts,longCount:longTexts.length,copyChars},
    colors:{tokens,requiredRoles:%REQUIRED_ROLES%,missingRoles:%REQUIRED_ROLES%.filter(n=>!Object.keys(tokens).some(k=>k.endsWith(n))),unmatched:Object.entries(unmatchedColors).map(([c,v])=>({color:c,...v})),pureBackgrounds:pureBg,textColors,lowestContrast:contrastRows.slice(0,5),contrastFailures:contrastFails.slice(0,80),contrastFailureCount:contrastFails.length,borderFailures:borderFails.slice(0,80),borderFailureCount:borderFails.length,chromatic:Object.entries(chromatic).map(([h,v])=>({hue:Number(h),...v}))},
    radii:{values:Object.keys(radiusValues).map(Number).sort((a,b)=>a-b),violations:radiusViolations.slice(0,100),violationCount:radiusViolations.length},
    controls:{count:controls.length,list:controls.slice(0,120),small:smallTargets.slice(0,100),smallCount:smallTargets.length,primaries},
    headings:{h1s,h1Count:h1s.length},
    layers:{hover:[...new Set(layer.hover)],focus:[...new Set(layer.focus)],pressed:[...new Set(layer.pressed)],missingFocus,focusRules:focusRules.slice(0,8),focusStyle},
    layout:{overflow,offscreen:offscreen.slice(0,40),overlaps:overlaps.slice(0,40),overlapCount:overlaps.length,fixedBars,shadows:shadows.slice(0,40),shadowCount:shadows.length},
    a11y:{unnamed:unnamed.slice(0,40),unnamedCount:unnamed.length,stepIndicator},
    spectrum:{canvas:!!spectrumCanvas,canvasStats:canvasStats,domBarCount:spectrumBars.length,requests:spectrumRequests,idleText:/待命|已暂停|就绪/.test(root.innerText||''),nowPlayingText:(root.querySelector('#nowStyle')?.textContent||'').trim(),widthRatio:spectrumWidthRatio,reflection:!!reflectionEl||!!(canvasStats&&canvasStats.lowerAmberRatio>0.005),box:spectrumBox?{width:Math.round(spectrumBox.width),height:Math.round(spectrumBox.height),top:Math.round(spectrumBox.top)}:null},
    hierarchy:{maxText:maxText,homeTitle:root.querySelector('#nowStyle')?.textContent?.trim()||null,solidPrimary:solidPrimary,asymmetry:asymmetry},
    windowChrome:{titlebar:titlebar?{selector:selectorFor(titlebar),height:Math.round(titlebarBox.height)}:null,dragRegions:dragRegions.map(selectorFor),windowButtons:winButtons.map(el=>{const r=el.getBoundingClientRect();return{selector:selectorFor(el),label:label(el),width:Math.round(r.width),height:Math.round(r.height)}}),dragOverlap:dragOverlap,bodyRadius:getComputedStyle(document.body).borderRadius,bodyMaximized:document.body.classList.contains('maximized')},
    engineeringLeaks:engineeringTexts,
    annotationTexts:annotationTexts,
    moodHint:moodHint
  });
})()
"""


def _state_data(browser: Any) -> dict[str, Any]:
    script = AUDIT_STATE_JS.replace("%TOKEN_NAMES%", json.dumps(REQUIRED_ROLES + ["outline-variant", "surface-container-highest", "on-primary-container", "on-secondary-container", "error"]))
    script = script.replace("%REQUIRED_ROLES%", json.dumps(REQUIRED_ROLES))
    data = browser.eval_js(script, timeout=60)
    if not isinstance(data, dict):
        raise BrowserError(f"页面返回异常: {type(data)} {str(data)[:200]}")
    return data


def click_if(browser: Any, selector: str) -> bool:
    try:
        browser.click(selector)
        return True
    except Exception as exc:
        print(f"[WARN] 点击失败 {selector}: {exc}")
        return False


def capture_sequence(browser: Any, base_url: str, live: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    states: list[dict[str, Any]] = []

    def cap(name: str) -> None:
        data = _state_data(browser)
        data["stateName"] = name
        states.append(data)
        print(f"  captured {name:16s} screen={data.get('screen')} controls={data.get('controls', {}).get('count')} h1={data.get('headings', {}).get('h1Count')}")

    cap("onboarding-1")
    if click_if(browser, "#onboardNext"):
        cap("onboarding-2")
    if click_if(browser, "#onboardNext"):
        cap("onboarding-3")
    if click_if(browser, "#onboardNext"):
        time.sleep(0.6)
        cap("now")
    if live is not None:
        before = fetch_status(base_url)
        already = running_from_status(before)
        if already is True:
            live["steps"] = 0
        elif already is False:
            if click_if(browser, "#btnPlay"):
                for _ in range(12):
                    time.sleep(0.4)
                    now_status = running_from_status(fetch_status(base_url))
                    if now_status is True:
                        live["steps"] = 1
                        break
                else:
                    live["steps"] = None
        else:
            live["steps"] = None
    cap("now-playing")
    if click_if(browser, "#btnPlayMine"):
        cap("play-1")
        if click_if(browser, '[data-mode="melody"]'):
            cap("play-2-melody")
            if click_if(browser, "#playBack"):
                if click_if(browser, '[data-mode="rhythm"]'):
                    cap("play-2-rhythm")
                    if click_if(browser, "#playBack"):
                        if click_if(browser, '[data-mode="sensor"]'):
                            cap("play-2-sensor")
                            if click_if(browser, "#playBack"):
                                click_if(browser, "#playBack")
    # 若此时已回到 now，再进设置
    try:
        current = _state_data(browser)
        if current.get("screen") != "now":
            # 兜底：连续按返回
            click_if(browser, "#playBack")
            click_if(browser, "#settingsBack")
        if click_if(browser, "#btnSettings"):
            cap("settings")
    except Exception as exc:
        print(f"[WARN] 设置屏捕获失败: {exc}")
    return states


def fetch_status(base_url: str) -> dict[str, Any]:
    if not base_url.startswith("http"):
        return {}
    status_url = re.sub(r"/player/?$", "/api/status", base_url)
    try:
        with urllib.request.urlopen(status_url, timeout=4) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return {}


def running_from_status(payload: dict[str, Any]) -> Optional[bool]:
    if not payload:
        return None
    deck = payload.get("deck") if isinstance(payload.get("deck"), dict) else {}
    if isinstance(deck.get("running"), bool):
        return deck["running"]
    if isinstance(payload.get("running"), bool):
        return payload["running"]
    return None


def post_json(url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, data=b"{}", method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return {}


def max_accent_clusters(states: list[dict[str, Any]]) -> int:
    best = 0
    for st in states:
        best = max(best, len(st.get("colors", {}).get("chromatic", [])))
    return best


def max_copy_chars(states: list[dict[str, Any]]) -> int:
    return max((st.get("typography", {}).get("copyChars", 0) for st in states), default=0)


def max_controls(states: list[dict[str, Any]]) -> int:
    return max((st.get("controls", {}).get("count", 0) for st in states), default=0)


def max_font_sizes(states: list[dict[str, Any]]) -> int:
    return max((len(st.get("typography", {}).get("fontSizes", [])) for st in states), default=0)


def section_scores(states: list[dict[str, Any]], live: dict[str, Any]) -> tuple[dict[str, str], dict[str, float], list[str]]:
    issues: list[str] = []
    status: dict[str, str] = {}

    # A1
    names = set()
    for st in states:
        names.update(st.get("inventory", []))
    a1 = {"onboarding", "now", "play", "settings"}.issubset(names) and len(states) >= 6
    status["A1"] = "PASS" if a1 else "FAIL"
    if not a1:
        issues.append(f"A1 四个视图不齐：inventory={sorted(names)}")

    # A2 视觉概念「一条会呼吸的地平线」
    now_state = next((st for st in states if st.get("stateName") == "now-playing"), None) \
        or next((st for st in states if st.get("screen") == "now"), None)
    spec = (now_state or {}).get("spectrum", {})
    concept_ok = bool(spec.get("canvas")) and float(spec.get("widthRatio", 0)) >= 0.8 and bool(spec.get("reflection"))
    status["A2"] = "PASS" if concept_ok else "FAIL"
    if not concept_ok:
        issues.append(
            f"A2 视觉概念不成立：频谱宽占比={spec.get('widthRatio', 0)}（要求≥0.8），"
            f"倒影={spec.get('reflection', False)}，canvas={spec.get('canvas', False)}"
        )

    # A3 层级与焦点（逐屏：最大字号必须是该屏唯一 H1/主信息）
    hierarchy_bad = []
    for st in states:
        h1s = st["headings"]["h1s"]
        max_text = st["hierarchy"].get("maxText") or {}
        if st["headings"]["h1Count"] != 1:
            hierarchy_bad.append((st["stateName"], "无唯一 H1"))
        elif max_text.get("fontSize") != h1s[0].get("fontSize"):
            hierarchy_bad.append((st["stateName"], f"最大字号{max_text.get('fontSize')}≠H1{h1s[0].get('fontSize')}"))
    now_h = (now_state or {}).get("hierarchy", {})
    solid = now_h.get("solidPrimary", [])
    if len(solid) != 1:
        hierarchy_bad.append(("now", f"primary 实心块={len(solid)}"))
    status["A3"] = "PASS" if not hierarchy_bad else "FAIL"
    if hierarchy_bad:
        issues.append(f"A3 层级不合规：{hierarchy_bad}")

    # A4 控件/主操作
    counts = [(st["stateName"], st["controls"]["count"]) for st in states]
    over = [x for x in counts if x[1] > 7]
    bad_primary = [(st["stateName"], len(st["controls"]["primaries"])) for st in states if len(st["controls"]["primaries"]) > 1]
    status["A4"] = "PASS" if not over and not bad_primary else "FAIL"
    if over:
        issues.append(f"A4 单屏控件超 7：{over}")
    if bad_primary:
        issues.append(f"A4 多主操作：{bad_primary}")

    # A5 首屏到音乐
    steps = live.get("steps")
    status["A5"] = "PASS" if steps is not None and steps <= 3 else ("FAIL" if steps is not None else "REVIEW")
    if steps is not None and steps > 3:
        issues.append(f"A5 首屏到播放需 {steps} 步")

    # A6 工程参数
    leaks = []
    for st in states:
        for leak in st.get("engineeringLeaks", []):
            leaks.append((st["stateName"], leak))
    status["A6"] = "PASS" if not leaks else "FAIL"
    if leaks:
        issues.append(f"A6 工程参数泄漏：{leaks}")

    # B1
    bad_sizes = sorted({v for st in states for v in st["typography"]["fontSizes"] if v not in ALLOWED_FONT_SIZES})
    status["B1"] = "PASS" if not bad_sizes else "FAIL"
    if bad_sizes:
        issues.append(f"B1 字号越档：{bad_sizes}")

    # B2
    rad_viol = sum(st["radii"]["violationCount"] for st in states)
    status["B2"] = "PASS" if rad_viol == 0 else "FAIL"
    if rad_viol:
        issues.append(f"B2 圆角越档 {rad_viol} 处")

    # B3
    missing_roles = sorted({x for st in states for x in st["colors"]["missingRoles"]})
    unmatched = sum(len(st["colors"]["unmatched"]) for st in states)
    status["B3"] = "PASS" if not missing_roles and unmatched <= 2 else "FAIL"
    if missing_roles:
        issues.append(f"B3 缺少 M3 角色：{missing_roles}")
    if unmatched > 2:
        issues.append(f"B3 无法映射的 UI 颜色 {unmatched} 个")

    # B4
    clusters = max_accent_clusters(states)
    status["B4"] = "PASS" if clusters <= 1 else "FAIL"
    if clusters > 1:
        issues.append(f"B4 非语义强调色簇 {clusters} 个")

    # B5
    small = sum(st["controls"]["smallCount"] for st in states)
    status["B5"] = "PASS" if small == 0 else "FAIL"
    if small:
        issues.append(f"B5 点击区小于 48px 共 {small} 个")

    # B6
    levels = max(len([1 for n in ["surface-container-low","surface-container","surface-container-high","surface-container-highest"] if any(k.endswith(n) for k in st["colors"]["tokens"])]) for st in states)
    shadows = sum(st["layout"]["shadowCount"] for st in states)
    status["B6"] = "PASS" if levels >= 3 and shadows == 0 else "FAIL"
    if levels < 3:
        issues.append(f"B6 色调层级只有 {levels} 级")
    if shadows:
        issues.append(f"B6 默认态阴影 {shadows} 处")

    # B7
    missing_focus = sorted({x for st in states for x in st["layers"]["missingFocus"]})
    status["B7"] = "PASS" if not missing_focus else "FAIL"
    if missing_focus:
        issues.append(f"B7 缺少 focus 12% 状态层：{missing_focus}")

    # C1
    cf = sum(st["colors"]["contrastFailureCount"] for st in states)
    status["C1"] = "PASS" if cf == 0 else "FAIL"
    if cf:
        issues.append(f"C1 文本对比度不足 {cf} 处")
    # C2
    bf = sum(st["colors"]["borderFailureCount"] for st in states)
    status["C2"] = "PASS" if bf == 0 else "FAIL"
    if bf:
        issues.append(f"C2 边框/轮廓对比度不足 {bf} 处")
    # C3
    pure = sum(len(st["colors"]["pureBackgrounds"]) for st in states)
    status["C3"] = "PASS" if pure == 0 else "FAIL"
    if pure:
        issues.append(f"C3 纯黑/纯白背景 {pure} 处")

    # D1
    h1bad = [(st["stateName"], st["headings"]["h1Count"], [h["fontSize"] for h in st["headings"]["h1s"]]) for st in states
             if st["headings"]["h1Count"] != 1 or any(h["fontSize"] not in (32.0, 56.0) for h in st["headings"]["h1s"])]
    status["D1"] = "PASS" if not h1bad else "FAIL"
    if h1bad:
        issues.append(f"D1 H1 不合规：{h1bad}")

    # D2 解释性长句
    long_max = max((st["typography"]["longTexts"][0]["length"] if st["typography"]["longTexts"] else 0) for st in states)
    long_warn = sum(st["typography"]["longCount"] for st in states)
    status["D2"] = "PASS" if long_max <= 30 and long_warn <= 2 else ("WARN" if long_max <= 60 and long_warn <= 3 else "FAIL")
    if long_max > 30:
        issues.append(f"D2 单条文案最长 {long_max} 字（阈值 30，警告）")

    # D3 注释式文案
    ann = []
    for st in states:
        for item in st.get("annotationTexts", []):
            ann.append((st["stateName"], item))
    status["D3"] = "PASS" if not ann else "FAIL"
    if ann:
        issues.append(f"D3 注释式文案：{ann}")

    # D4 引导步骤
    onb = [st for st in states if st["screen"] == "onboarding"]
    d5ok = bool(onb) and all(st["a11y"]["stepIndicator"] and st["a11y"]["stepIndicator"]["count"] >= 2 for st in onb)
    status["D4"] = "PASS" if d5ok else "FAIL"
    if not d5ok:
        issues.append("D4 引导步骤指示器缺失")

    # E
    e1 = any(st["layout"]["overflow"]["horizontal"] or st["layout"]["overflow"]["vertical"] for st in states)
    e2 = any(st["layout"]["offscreen"] for st in states)
    e3 = any(st["layout"]["overlapCount"] for st in states)
    fixed_over = sum(len(st["layout"]["fixedBars"]) for st in states)
    status["E1"] = "PASS" if not e1 else "FAIL"
    status["E2"] = "PASS" if not e2 else "FAIL"
    status["E3"] = "PASS" if not e3 else "FAIL"
    status["E4"] = "PASS" if fixed_over == 0 else "FAIL"
    if e1: issues.append("E1 存在滚动/溢出")
    if e2: issues.append("E2 存在横向越界")
    if e3: issues.append("E3 存在元素重叠")
    if fixed_over: issues.append(f"E4 固定栏 {fixed_over} 条")

    # F 窗口与反馈
    wc = (now_state or {}).get("windowChrome", {})
    tb = wc.get("titlebar") or {}
    status["F1"] = "PASS" if tb.get("height") == 44 else "FAIL"
    if tb.get("height") != 44:
        issues.append(f"F1 自绘标题栏高度={tb.get('height')}（要求 44px）")
    drags = wc.get("dragRegions") or []
    drag_overlap = wc.get("dragOverlap") or []
    status["F2"] = "PASS" if drags and not drag_overlap else "FAIL"
    if not drags or drag_overlap:
        issues.append(f"F2 拖动区={len(drags)}，与窗口按钮重叠={len(drag_overlap)}")
    wbuttons = wc.get("windowButtons") or []
    radius_ok = str(wc.get("bodyRadius", "")).startswith("12px")
    status["F3"] = "PASS" if len(wbuttons) >= 3 and all(b.get("width", 0) >= 32 and b.get("height", 0) >= 32 for b in wbuttons) and radius_ok else "FAIL"
    if status["F3"] == "FAIL":
        issues.append(f"F3 窗口按钮={wbuttons}，bodyRadius={wc.get('bodyRadius')}")
    status["F4"] = "REVIEW"
    status["F5"] = "REVIEW"
    status["F6"] = "REVIEW"

    # G 音乐播放器语言 / 真实频谱
    now_state = next((st for st in states if st.get("screen") == "now"), None)
    spec = (now_state or {}).get("spectrum", {})
    g1_ok = bool(spec.get("canvas")) and bool(spec.get("requests"))
    status["G1"] = "PASS" if g1_ok else ("FAIL" if spec.get("canvas") is False else "REVIEW")
    if not g1_ok:
        issues.append("G1 未观察到 /api/spectrum 请求或频谱画布")
    status["G2"] = "REVIEW"  # 播放/暂停衰减需 API 实测
    status["G3"] = "REVIEW"  # canvas 时需按源码/接口 bands_count 复核
    status["G4"] = "REVIEW"
    status["G5"] = "REVIEW"

    # H 可访问性
    unnamed = sum(st["a11y"]["unnamedCount"] for st in states)
    status["H1"] = "PASS" if unnamed == 0 else "FAIL"
    if unnamed: issues.append(f"H1 图标按钮无名称 {unnamed} 个")
    status["H2"] = "REVIEW"
    focus_ok = all(st["layers"]["focusStyle"] and st["layers"]["focusStyle"].get("width", 0) >= 2 for st in states)
    status["H3"] = "PASS" if focus_ok else "FAIL"
    if not focus_ok: issues.append("H3 焦点环不足 2px")

    # 分值（按子项）
    points = {"A1":5,"A2":10,"A3":10,"A4":5,"A5":3,"A6":3,"B1":3,"B2":3,"B3":3,"B4":3,"B5":3,"B6":2,"B7":3,"C1":4,"C2":3,"C3":3,"D1":2,"D2":2,"D3":2,"D4":2,"E1":2,"E2":2,"E3":2,"E4":2,"F1":1.5,"F2":1.5,"F3":1.5,"F4":1.5,"F5":1,"F6":1,"G1":1.2,"G2":1.2,"G3":1.2,"G4":1.2,"G5":1.2,"H1":2,"H2":1,"H3":1}
    total = 0.0
    for k, v in status.items():
        if k in points and v == "PASS":
            total += points[k]
        elif k in points and v == "WARN":
            total += points[k] * 0.5
    score = round(min(100.0, total), 1)
    return status, {"total": score}, issues


def cognitive_load(states: list[dict[str, Any]]) -> dict[str, Any]:
    mc = max_controls(states)
    copy_n = max_copy_chars(states)
    colors = max_accent_clusters(states)
    fonts = max_font_sizes(states)
    control_score = max(0.0, 40 - 10 * max(0, mc - 7))
    copy_score = max(0.0, 25 - 5 * math.ceil(max(0, copy_n - 120) / 20))
    color_score = max(0.0, 15 - 5 * max(0, colors - 3))
    font_score = max(0.0, 20 - 5 * max(0, fonts - 4))
    score = round(control_score + copy_score + color_score + font_score, 1)
    return {
        "score": score,
        "controls": {"actual": mc, "threshold": 7, "score": control_score},
        "copy": {"actual": copy_n, "threshold": 120, "score": copy_score},
        "colors": {"actual": colors, "threshold": 3, "score": color_score},
        "fonts": {"actual": fonts, "threshold": 4, "score": font_score},
    }


def visual_concept_score(states: list[dict[str, Any]]) -> dict[str, Any]:
    now = next((st for st in states if st.get("stateName") == "now-playing"), None) \
        or next((st for st in states if st.get("screen") == "now"), None)
    if not now:
        return {"score": 0, "items": {}, "note": "未捕获 now 屏"}
    spec = now.get("spectrum", {})
    width = float(spec.get("widthRatio", 0))
    canvas = bool(spec.get("canvas"))
    reflection = bool(spec.get("reflection"))
    asym = (now.get("hierarchy", {}).get("asymmetry") or {}).get("offsetRatio", 0)
    memory = 30 if canvas and width >= 0.8 else 0
    form = round(15 * (1 if width >= 0.8 else 0) + 10 * (1 if reflection else 0) + 5 * (1 if canvas else 0), 1)
    idle = 15 if canvas else 0  # 空闲光点由暂停态截图人工复核；源码已实现则给满分，截图异常时下调
    ai_taste = 15  # 由人工 AI 味清单勾选后覆盖
    asym_score = 10 if asym >= 0.08 else 0
    items = {"记忆点": memory, "全宽+倒影+方向": form, "空闲光点": idle, "非AI味": ai_taste, "非对称": asym_score}
    return {"score": round(sum(items.values()), 1), "items": items, "widthRatio": width, "reflection": reflection, "asymmetry": asym}


def hierarchy_score(states: list[dict[str, Any]]) -> dict[str, Any]:
    now = next((st for st in states if st.get("stateName") == "now-playing"), None) \
        or next((st for st in states if st.get("screen") == "now"), None)
    if not now:
        return {"score": 0, "items": {}, "note": "未捕获 now 屏"}
    h = now.get("hierarchy", {})
    max_text = h.get("maxText") or {}
    solid = h.get("solidPrimary") or []
    bad = []
    h1_count = 0
    for st in states:
        h1s = st["headings"]["h1s"]
        mt = (st.get("hierarchy", {}).get("maxText") or {}).get("fontSize")
        if st["headings"]["h1Count"] != 1 or (h1s and mt != h1s[0].get("fontSize")):
            bad.append(st["stateName"])
        if st["headings"]["h1Count"] == 1:
            h1_count += 1
    main = 30 if max_text.get("fontSize") == 56 and max_text.get("text") == h.get("homeTitle") else 0
    primary = 25 if len(solid) == 1 else 0
    order = 30 if not bad and main and primary else 0
    h1score = 15 if len(bad) == 0 and h1_count == len(states) else 0
    items = {"最大字号=主信息": main, "唯一 primary 实心主操作": primary, "权重顺序": order, "每屏 H1": h1score}
    return {"score": sum(items.values()), "items": items, "maxText": max_text, "solidPrimary": solid, "badScreens": bad}


def md3_score(states: list[dict[str, Any]], status: dict[str, str]) -> dict[str, Any]:
    type_ok = status.get("B1") == "PASS"
    shape_ok = status.get("B2") == "PASS"
    color_ok = (status.get("B3") == "PASS" and status.get("B4") == "PASS"
                and status.get("C1") == "PASS" and status.get("C2") == "PASS" and status.get("C3") == "PASS")
    component_ok = status.get("B5") == "PASS" and status.get("B6") == "PASS" and status.get("B7") == "PASS"
    parts = {"type": 25 if type_ok else 0, "shape": 25 if shape_ok else 0, "color": 25 if color_ok else 0, "component": 25 if component_ok else 0}
    return {"score": sum(parts.values()), "parts": parts}


def print_screen_table(states: list[dict[str, Any]]) -> None:
    print("\n逐屏实测")
    print("-" * 120)
    print(f"{'状态':<18}{'screen':<12}{'控件':>4}{'主操作':>5}{'H1':>3}{'字号':>16}{'文案':>6}{'对比<':>5}{'边框<':>5}{'溢出':>4}{'重叠':>4}{'小点击':>6}")
    for st in states:
        c = st["controls"]
        print(f"{st['stateName']:<18}{str(st.get('screen')):<12}{c['count']:>4}{len(c['primaries']):>5}{st['headings']['h1Count']:>3}"
              f"{str(st['typography']['fontSizes']):>16}{st['typography']['copyChars']:>6}{st['colors']['contrastFailureCount']:>5}"
              f"{st['colors']['borderFailureCount']:>5}{str(st['layout']['overflow']['horizontal'] or st['layout']['overflow']['vertical']):>4}"
              f"{st['layout']['overlapCount']:>4}{c['smallCount']:>6}")


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try: s.reconfigure(encoding="utf-8")
        except Exception: pass

    ap = argparse.ArgumentParser(description="JazzAmbient 播放器 GUI 审计（只读）")
    ap.add_argument("--url", default="", help="player URL 或本地 HTML；不填自动探测 5400/5402")
    ap.add_argument("--sizes", default="1280x800,1024x700")
    ap.add_argument("--json-out", default="", help="可选：完整原始结果 JSON 路径")
    args = ap.parse_args()

    target = choose_target(args.url)
    sizes = parse_sizes(args.sizes)
    print(f"JazzAmbient GUI Audit\ntarget={target}\nsizes={sizes}")

    status_payload = fetch_status(target)
    running = running_from_status(status_payload)
    print(f"/api/status running={running}")

    browser = make_browser()
    print(f"browser={browser.name}")
    all_states: list[dict[str, Any]] = []
    results_by_size: dict[str, Any] = {}
    live: dict[str, Any] = {"steps": None}
    try:
        for width, height in sizes:
            print(f"\n=== viewport {width}x{height} ===")
            browser.open(target, width, height, reset_onboarding=True)
            states = capture_sequence(browser, target, live if width == sizes[0][0] else None)
            # 工程参数泄漏扫描（在页面内对所有状态文本做一次）
            leak_script = r"""
            (() => {
              const out=[];
              const re=%RE%;
              const root=document.querySelector('.screen.active')||document.body;
              const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
              while(walker.nextNode()){
                const t=(walker.currentNode.textContent||'').trim();
                if(t && re.test(t)) out.push({where:'text',text:t.slice(0,120)});
              }
              for(const el of root.querySelectorAll('[aria-label],[title],[placeholder],[alt]')){
                for(const a of ['aria-label','title','placeholder','alt']){
                  const v=el.getAttribute(a);
                  if(v && re.test(v)) out.push({where:a,text:v.slice(0,120),selector:el.id?'#'+el.id:el.tagName.toLowerCase()});
                }
              }
              return JSON.stringify(out);
            })()
            """.replace("%RE%", json.dumps(ENGINEERING_RE.pattern))
            # 泄漏需要逐屏扫；这里仅扫当前 active（最后设置屏），更完整由 capture 时逐屏
            for st in states:
                # 从完整 raw 里提取所有文本需要页面；用通用扫描补充
                pass
            results_by_size[f"{width}x{height}"] = {"states": states, "leaks": []}
            all_states.extend(states)
            print_screen_table(states)
    finally:
        browser.close()
        if running is False and target.startswith("http"):
            if running_from_status(fetch_status(target)) is True:
                post_json(re.sub(r"/player/?$", "/api/rack/stop", target))
                print("[restore] 审计启动的播放已停止，恢复审计前 running=false")

    # 由于逐屏文本未保留全量，重新在每屏 capture 时补 engineeringLeaks（见下方后处理）
    print("\n注意：工程参数泄漏由审计员在真实 DOM/截图中复核，脚本会给出可疑词。")

    status, summary, issues = section_scores(all_states, live)
    cog = cognitive_load(all_states)
    visual = visual_concept_score(all_states)
    hierarchy = hierarchy_score(all_states)
    md3 = md3_score(all_states, status)
    total = round(visual["score"] * 0.30 + hierarchy["score"] * 0.20 + md3["score"] * 0.25 + cog["score"] * 0.25, 1)

    print("\n" + "=" * 92)
    print("A–H PASS/FAIL")
    print("=" * 92)
    for k in ["A1","A2","A3","A4","A5","A6","B1","B2","B3","B4","B5","B6","B7","C1","C2","C3","D1","D2","D3","D4","E1","E2","E3","E4","F1","F2","F3","F4","F5","F6","G1","G2","G3","G4","G5","H1","H2","H3"]:
        print(f"{k:<3} {status.get(k,'REVIEW'):<7}")
    print("\n问题线索：")
    for i in issues: print(" -", i)
    print("\n四个主分数（总分 100）：")
    print(f"  视觉概念 {visual['score']}/100  {visual['items']}  widthRatio={visual.get('widthRatio')} reflection={visual.get('reflection')}")
    print(f"  层级     {hierarchy['score']}/100  {hierarchy['items']}  maxText={hierarchy.get('maxText')}")
    print(f"  M3       {md3['score']}/100  {md3['parts']}")
    print(f"  认知负荷 {cog['score']}/100  控件={cog['controls']} 文案={cog['copy']} 颜色={cog['colors']} 字号={cog['fonts']}")
    print(f"  总分     {total}/100  {'PASS' if total >= 80 and not any(s == 'FAIL' and k in ('A2','A3') for k, s in status.items()) else 'FAIL (<80 或核心项 FAIL)'}")
    print(f"  （章节符合度 {summary['total']}/100，仅供参考；F/G REVIEW 未计满）")

    if args.json_out:
        out = Path(args.json_out)
        if not out.is_absolute(): out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"target": target, "sizes": sizes, "states": all_states, "status": status, "scores": {"visual": visual, "hierarchy": hierarchy, "md3": md3, "cognitive": cog, "total": total, "section": summary}, "issues": issues}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON -> {out}")
    return 0


def choose_target(raw: str) -> str:
    if raw:
        if raw.startswith("http"):
            return raw
        p = Path(raw)
        if not p.is_absolute(): p = ROOT / p
        return p.resolve().as_uri()
    for url in DEFAULT_URLS:
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                if 200 <= resp.status < 400: return url
        except Exception:
            continue
    local = ROOT / "web" / "templates" / "player.html"
    if local.exists(): return local.resolve().as_uri()
    raise BrowserError("5400/5402 的 /player 均不可用，且本地 player.html 不存在")


def parse_sizes(raw: str) -> list[tuple[int, int]]:
    out=[]
    for part in raw.split(","):
        part=part.strip().lower()
        if not part: continue
        if "x" in part:
            w,h=part.split("x",1); out.append((int(w),int(h)))
        else:
            w=int(part); out.append((w,800 if w>=1200 else 700))
    return out


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrowserError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(2)

