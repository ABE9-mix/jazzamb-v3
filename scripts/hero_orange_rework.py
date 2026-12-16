# -*- coding: utf-8 -*-
"""hero 大橙块重构：右侧模型（聚焦旋钮/按钮）、左侧叠加软件 demo、移除试听段与顺流。"""
import re
from pathlib import Path

p = Path(r"F:\Audio\jazzamb-v3\docs\index.html")
s = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global s
    assert old in s, "MISSING: " + old[:120]
    s = s.replace(old, new, count)


# ---------------------------------------------------------------- 1. HTML：hero 新结构
i = s.find('  <section class="hero" style="border-top:0">')
j = s.find("  <!-- ================= DEMOS ================= -->")
assert i != -1 and j > i

new_hero = '''  <section class="hero" id="hero" style="border-top:0">
    <div class="hero-stage">
      <figure class="hero-amp" id="heroAmp" role="img" aria-label="Juke Concept-01 自动合成器功放">
        <canvas id="ampCanvas"></canvas>
        <img class="hero-amp-poster" src="assets/img/hero-amp-poster.webp" alt="" aria-hidden="true">
      </figure>

      <div class="hero-copy">
        <h1>房间里<br>有一支<em>会听的乐队</em></h1>
        <p class="lede">
          Juke 是一台室内氛围音乐源。它不播放歌单，而是根据房间的光线、声音、有没有人，以及你随手弹下的几个音，
          持续生成一整套爵士乐——不重复、可调节、永不打断。
        </p>
        <div class="hero-actions">
          <a class="btn btn-primary" href="#download">下载体验版</a>
          <a class="btn btn-ghost" href="https://github.com/ABE9-mix/jazzamb-v3" target="_blank" rel="noopener">查看源码</a>
        </div>
        <div class="hero-meta">
          <span><b>72</b> 小节完整曲式</span>
          <span><b>5</b> 声部独立通道</span>
          <span><b>150s</b> 内可重新编曲</span>
        </div>
      </div>

      <div class="hero-demo">
        <div class="demo-frame" id="demoFrame">
          <iframe id="demoIframe" src="demo/index.html?screen=now" title="Juke 桌面版界面演示"
                  width="1280" height="800" allow="autoplay"></iframe>
        </div>
      </div>

      <div class="hero-amp-label">
        <span class="k">Concept-01</span>
        <span class="t">自动合成器功放</span>
      </div>
    </div>
  </section>

'''
# 删掉 listen 段（从 DEMOS 注释到 IDEA 注释之前）
k = s.find("  <!-- ================= IDEA ================= -->")
assert k > j
s = s[:i] + new_hero + s[k:]

# 导航「试听」指向 hero
s = s.replace('<a href="#listen">试听</a>', '<a href="#hero">试听</a>', 1)

# 编号 01..08（去掉原 listen 的 01）
for old, new in [("02 / Why jazz", "01 / Why jazz"), ("03 / The loop", "02 / The loop"),
                 ("04 / Scenarios", "03 / Scenarios"), ("05 / Interface", "04 / Interface"),
                 ("06 / Engine", "05 / Engine"), ("07 / Hardware concept", "06 / Hardware concept"),
                 ("08 / Download", "07 / Download"), ("09 / Roadmap", "08 / Roadmap")]:
    assert f'<div class="eyebrow">{old}</div>' in s, old
    s = s.replace(f'<div class="eyebrow">{old}</div>', f'<div class="eyebrow">{new}</div>', 1)

# ---------------------------------------------------------------- 2. CSS：hero 大橙块
i = s.find("  /* ---------- hero ---------- */")
j = s.find("  .device{position:relative;", i)
assert i != -1 and j > i
new_hero_css = """  /* ---------- hero：大橙块 + 右侧模型主体 + 左侧叠加软件 demo ---------- */
  .hero{position:relative;padding:0;background:var(--hero-bg);color:var(--hero-ink)}
  .hero-stage{position:relative;height:calc(100vh - 76px);min-height:640px;overflow:hidden}
  .hero h1{font-size:clamp(42px,4.53vw,64px);line-height:1.1;letter-spacing:-.028em;font-weight:600;max-width:12em;color:var(--hero-ink);white-space:nowrap}
  .hero h1 em{font-style:normal;color:inherit}
  .hero .lede{margin-top:16px;font-size:16px;line-height:1.85;color:rgba(26,18,6,.76);max-width:31em}
  .hero-actions{margin-top:22px;display:flex;gap:14px;flex-wrap:wrap}
  .btn{display:inline-flex;align-items:center;justify-content:center;gap:10px;height:54px;padding:0 30px;border-radius:999px;font-weight:500;font-size:16px;transition:.18s}
  .btn-primary{background:var(--accent);color:var(--mark-fg)}
  .btn-primary:hover{filter:brightness(1.08);transform:translateY(-1px)}
  .btn-ghost{background:var(--surface-2);color:var(--text)}
  .btn-ghost:hover{background:var(--surface-3)}
  /* 橙底上的按钮：深色主按钮 / 深色半透明次按钮 */
  .hero .btn-primary{background:var(--hero-ink);color:#F6E7CF}
  .hero .btn-primary:hover{filter:brightness(1.18)}
  .hero .btn-ghost{background:rgba(26,18,6,.10);color:var(--hero-ink)}
  .hero .btn-ghost:hover{background:rgba(26,18,6,.18)}
  .hero-meta{margin-top:18px;display:flex;gap:26px;font-size:14px;color:rgba(26,18,6,.66);flex-wrap:wrap}
  .hero-meta b{color:var(--hero-ink);font-weight:600}

  /* 文案（左上）与软件 demo（左下叠加） */
  .hero-copy{position:absolute;left:56px;top:36px;z-index:4;width:min(540px,44vw)}
  .hero-demo{position:absolute;left:56px;bottom:28px;z-index:5;width:min(440px,38vw)}
  .hero-demo .demo-frame{box-shadow:0 6px 12px -4px rgba(60,30,0,.45),0 30px 60px -24px rgba(40,20,0,.55)}

  /* 模型主体（右侧，出血压边），相机轻拉远并聚焦旋钮/按键 */
  .hero-amp{position:absolute;right:-90px;top:50%;z-index:2;margin:0;pointer-events:none;
    transform:translateY(-50%);width:min(1080px,78vw);aspect-ratio:16/6.4}
  .hero-amp canvas{display:block;width:100%;height:auto;aspect-ratio:16/6.4}
  .hero-amp-poster{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;transition:opacity .6s ease}
  .hero-amp.live .hero-amp-poster{opacity:0}
  .hero-amp-label{position:absolute;right:56px;bottom:40px;z-index:4;display:flex;flex-direction:column;align-items:flex-end;gap:6px;text-align:right}
  .hero-amp-label .k{font-family:var(--mono);font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:rgba(26,18,6,.64)}
  .hero-amp-label .t{font-size:16px;color:var(--hero-ink);letter-spacing:.02em}

"""
s = s[:i] + new_hero_css + s[j:]

# 变量
rep("    --device-shadow:0 40px 90px -30px rgba(0,0,0,.85);",
    "    --device-shadow:0 40px 90px -30px rgba(0,0,0,.85);\n    --hero-bg:#E8A33D;\n    --hero-ink:#1A1206;")

# 横幅背景字：暗墨低透明度
rep("    color:var(--text);opacity:.038;pointer-events:none;\n  }",
    "    color:var(--hero-ink);opacity:.055;pointer-events:none;\n  }")
rep("    .hero-stage::after{top:20px;opacity:.034}",
    "    .hero-stage::after{top:20px;opacity:.05}")

# 删除 hero 3D 旧块（hero-amp 定义等）
i = s.find("  /* ===================== Hero 3D 功放 ===================== */")
j = s.find("  /* ===================== 复刻 EXE 界面的演示框 ===================== */", i)
assert i != -1 and j > i
s = s[:i] + s[j:]

# 删除 listen 布局 CSS 与全局 fixed canvas 规则
i = s.find("  /* ---------- 试听区：左软件 UI，右侧是模型落位（hero 同一枚模型顺流下来） ---------- */")
j = s.find("  /* ---------- Hero 横幅背景大字（装饰性，低透明度） ---------- */", i)
assert i != -1 and j > i
s = s[:i] + s[j:]

# 响应式：删掉 listen-grid 引用，更新 hero
rep("    .hero-copy{width:min(520px,60vw)}\n    .listen-grid{grid-template-columns:1fr;gap:40px}\n",
    "    .hero-copy{width:min(460px,46vw)}\n    .hero-demo{width:min(400px,40vw)}\n    .hero-amp{width:min(900px,84vw);right:-120px}\n")

rep("""    /* 小屏退回普通文档流：模型在横幅处，文案在下面 */
    .hero{height:auto;padding:150px 0 64px}
    .hero-stage{position:static;height:auto;min-height:0;overflow:visible}
    .hero-amp{position:absolute;top:calc(20px + 1.04 * 13.4vw);width:94vw}
    .hero-copy{position:static;width:auto;opacity:1}
    .hero-copy::before{display:none}
    .hero-amp-label{position:static;margin:28px 0 0;align-items:flex-end}
    .hero h1{font-size:42px}""",
"""    /* 小屏：hero 改回文档流（文案 → 模型 → demo 纵向） */
    .hero{height:auto}
    .hero-stage{height:auto;min-height:0;overflow:visible;padding:30px 22px 40px;display:flex;flex-direction:column}
    .hero-copy{position:static;width:auto;order:1}
    .hero-copy h1{white-space:normal}
    .hero-amp{position:relative;right:auto;top:auto;transform:none;width:100%;order:2;margin:22px 0 6px}
    .hero-demo{position:static;width:100%;order:3;margin-top:8px}
    .hero-amp-label{position:static;order:4;align-items:flex-start;text-align:left;margin-top:10px}
    .hero h1{font-size:42px}""")

# ---------------------------------------------------------------- 3. JS：删掉 flow
i = s.find("/* 模型顺流：hero 落位 → 试听落位（同一画布 + 变换插值 + 时间平滑） */")
j = s.find("/* 试听区：左侧软件 UI 的音量 / 播放 / 气氛 → 同一枚模型的旋钮、灯条、按键 */", i)
assert i != -1 and j > i
s = s[:i] + s[j:]
s = s.replace("/* 试听区：左侧软件 UI 的音量 / 播放 / 气氛 → 同一枚模型的旋钮、灯条、按键 */",
              "/* hero 左侧 demo UI 的音量 / 播放 / 气氛 → 右侧模型的旋钮、灯条、按键 */", 1)
s = s.replace("/* ---------- Hero 3D 功放（同一枚模型：hero 居中放大 → 试听右侧落位） ---------- */",
              "/* ---------- Hero 3D 功放（右侧主体模型） ---------- */", 1)

p.write_text(s, encoding="utf-8")
print("index.html restructured: orange hero + model right + demo overlay; listen removed")

# ---------------------------------------------------------------- 4. hero3d-entry：滚动 → 旋转；聚焦；部件挂到 pivot
h = Path(r"F:\Audio\jazzamb-v3\web\hero3d-build\hero3d-entry.js")
t = h.read_text(encoding="utf-8")


def hrep(old, new, count=1):
    global t
    assert old in t, "MISSING(hero3d): " + old[:120]
    t = t.replace(old, new, count)


# buildParts：pv 挂到 pivot（随模型一起旋转）
t = t.replace("""      const pv = new THREE.Group();
      pv.position.copy(kc);
      scene.add(pv);
      pv.attach(knob);""",
"""      const pv = new THREE.Group();
      pv.position.copy(kc);
      pivot.add(pv);
      pv.attach(knob);""", 1)
t = t.replace("""      const pv = new THREE.Group();
      pv.position.copy(c);
      scene.add(pv);
      pv.attach(b);""",
"""      const pv = new THREE.Group();
      pv.position.copy(c);
      pivot.add(pv);
      pv.attach(b);""", 1)

# 相机：lookAt 目标 + 轻拉远
t = t.replace("const ELEV = 27 * Math.PI / 180;   /* 俯视角：正面偏高 */",
              "const ELEV = 27 * Math.PI / 180;   /* 俯视角：正面偏高 */\nconst LOOK = new THREE.Vector3(0.06, 0.0, 0.10);   /* 看向旋钮/按键一带 */")
t = t.replace("    baseDist = d;\n", "    baseDist = d * 1.07;\n", 1)

# 滚动：不改变俯视角，改为模型绕竖轴转动
old_scroll = """  /* ---------------- 滚动 → 相机高度（取代鼠标响应） ---------------- */
  let scrollTarget = 0, scrollCur = 0, hpShown = -1;
  const heroEl = canvas.closest('.hero') || document.querySelector('.hero');
  const ELEV_SCROLL = 14 * Math.PI / 180;   /* 滚出一屏，俯视角抬升 14° */
  function readScroll() {
    if (!heroEl) return;
    scrollTarget = Math.max(0, Math.min(1, window.scrollY / Math.max(1, window.innerHeight)));
  }"""
new_scroll = """  /* ---------------- 滚动 → 模型绕竖轴转动（无缩放；相机固定） ---------------- */
  let scrollTarget = 0, scrollCur = 0;
  const YAW_SCROLL = 30 * Math.PI / 180;   /* 滚出一屏，模型转 30° */
  function readScroll() {
    scrollTarget = Math.max(0, Math.min(1, window.scrollY / Math.max(1, window.innerHeight)));
  }"""
hrep(old_scroll, new_scroll)

old_frame = """  function frame(now) {
    if (!running) return;
    const dt = lastFrame ? Math.min(0.5, (now - lastFrame) / 1000) : 0.016;
    lastFrame = now;
    /* 时间常数 ~0.29s 的指数平滑 + easeOutCubic 距离曲线：稳定、非线性的过渡，没有摆动 */
    scrollCur += (scrollTarget - scrollCur) * (1 - Math.exp(-dt * 3.5));
    if (heroEl && Math.abs(scrollCur - hpShown) > 0.002) {
      hpShown = scrollCur;
      heroEl.style.setProperty('--hp', scrollCur.toFixed(3));
    }

    if (model) {
      const sc = Math.max(0, Math.min(1, scrollCur));
      const eased = 1 - Math.pow(1 - sc, 3);
      const elev = ELEV + eased * ELEV_SCROLL;
      camera.position.set(0, Math.sin(elev) * baseDist, Math.cos(elev) * baseDist);
      camera.lookAt(0, 0, 0);
      updateParts(dt);
      renderMask();
      composer.render();
    }
    raf = requestAnimationFrame(frame);
  }"""
new_frame = """  function frame(now) {
    if (!running) return;
    const dt = lastFrame ? Math.min(0.5, (now - lastFrame) / 1000) : 0.016;
    lastFrame = now;
    /* 时间常数 ~0.29s 的指数平滑 + easeOutCubic：稳定的非线性过渡，无呼吸摆动、无缩放 */
    scrollCur += (scrollTarget - scrollCur) * (1 - Math.exp(-dt * 3.5));

    if (model) {
      const sc = Math.max(0, Math.min(1, scrollCur));
      const eased = 1 - Math.pow(1 - sc, 3);
      pivot.rotation.y = eased * YAW_SCROLL;
      camera.position.set(0, Math.sin(ELEV) * baseDist, Math.cos(ELEV) * baseDist);
      camera.lookAt(LOOK);
      updateParts(dt);
      renderMask();
      composer.render();
    }
    raf = requestAnimationFrame(frame);
  }"""
hrep(old_frame, new_frame)

h.write_text(t, encoding="utf-8")
print("hero3d-entry: scroll->yaw rotation, LOOK target, dist 1.07, parts under pivot")
