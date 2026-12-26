/* ==========================================================================
   JazzAmbient 静态演示 · mock 层（后端 + WebSocket + pywebview + 音频）
   --------------------------------------------------------------------------
   桌面 EXE 的 player.html 靠 /api/* 与 ws://127.0.0.1:5401 驱动；GitHub Pages
   是纯静态，这里把这两条链路整条换成本地实现，界面代码一行不改：

     1. fetch 拦截 —— player.html 用到的每个接口都返回与 EXE 同结构的 JSON
        （字段结构对照 web/app.py 的 snapshot()、serve.py 的 build_payload() /
        synthesis_status_payload() / motif_status_payload()，以及
        jazzamb/output/spectrum.py 的 SpectrumTap）
     2. WebSocket 拦截 —— 按 motif_server.py 的协议回 note_on / note_off / mode /
        commit / panic / ping；commit 走「已提交 → 引擎准备中 → 就绪」
     3. pywebview —— 窗口按钮改成提示（网页没有窗口可控制）
     4. 音频 —— 三首预录 mp3 走 <audio>；位置按 currentTime × BPM 推算小节；
        频谱由 Web Audio AnalyserNode 实时分析（48 段对数频带，与 EXE 同算法）

   全部相对路径、零外网资源；file:// 双击也能跑（见 resolveAudioUrl）。
   ========================================================================== */
(() => {
  'use strict';

  /* ---------- 0. 小工具 ---------- */
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const round = (v, digits = 3) => {
    const p = Math.pow(10, digits);
    return Math.round((Number(v) || 0) * p) / p;
  };
  const nowMs = () => Date.now();
  const nowIso = () => new Date().toISOString().slice(0, 19);
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const safeInt = (v, fallback) => { const n = parseInt(v, 10); return Number.isFinite(n) ? n : fallback; };
  const safeFloat = (v, fallback) => { const n = parseFloat(v); return Number.isFinite(n) ? n : fallback; };
  const toast = (message, duration = 3600) => {
    window.dispatchEvent(new CustomEvent('jc-toast', { detail: { message, duration } }));
  };

  const APP_VERSION = '3.0.0';
  const ROLES = ['lead', 'comp', 'bass', 'drums', 'pad'];          // jazzamb/core/stem_rack.py
  const TIMBRES = { lead: 'tenor sax', comp: 'piano', bass: 'upright bass', drums: 'brush kit', pad: 'electric piano' };
  const STEM_COUNT = 23;                                            // 整曲 stem 数（player.html 默认 0/23）
  const COOLDOWN_SEC = 150;                                         // motif_server.py 的确认冷却
  const PROTOCOL_VERSION = '1.0';
  const SCHEMA_VERSION = 2;

  /* ---------- 1. 曲目表 ---------- */
  /* bpm 是按 mp3 实测的：三首都满足「小节数 × 4 拍 × 60 / bpm + 1.8s 尾音 = ffprobe 时长」
     （jp 32 小节 114BPM → 67.368+1.8 = 69.168s；us 32 小节 138BPM → 55.652+1.8 = 57.452s；
       peak 18 小节 114BPM → 37.895+1.8 = 39.695s），起音包络自相关也落在 114 / 138。
     发布页 docs/index.html 标注的 108 / 132 与音频对不上，只留档在 label_bpm。 */
  const TRACKS = {
    jp_club_jazz: { style: 'jp_club_jazz', file: 'demo-jp-club.mp3', bpm: 114, label_bpm: 108, bars: 32,
                    swing: 0.0, density: 0.52, airiness: 0.62, warmth: 0.68, tension: 0.28 },
    us_swing:     { style: 'us_swing', file: 'demo-us-swing.mp3', bpm: 138, label_bpm: 132, bars: 32,
                    swing: 0.66, density: 0.64, airiness: 0.45, warmth: 0.55, tension: 0.42 },
    peak_section: { style: 'peak_section', file: 'demo-peak.mp3', bpm: 114, label_bpm: 108, bars: 18,
                    swing: 0.0, density: 0.86, airiness: 0.40, warmth: 0.60, tension: 0.62 }
  };
  /* 位置推算用哪套 BPM：'audio' = 实测（与听到的拍子对齐）；'label' = 发布页标注的 108/132 */
  const BPM_SOURCE = 'audio';
  const trackBpm = (track) => (BPM_SOURCE === 'label' ? track.label_bpm : track.bpm);

  /* 气氛 chip（5 个）→ 预录曲目（3 首）。相邻 chip 一定换曲，方向键循环也不会原地踏步。 */
  const MOOD_TRACK = { morning: 'jp_club_jazz', day: 'us_swing', evening: 'peak_section', night: 'jp_club_jazz', empty: 'us_swing' };

  /* web/app.py 的 SENSOR_PRESETS / MOOD_PRESETS，serve.py 的场景反查 */
  const SENSOR_PRESETS = {
    morning: { lux: 120.0, color_temp_kelvin: 3800.0, temperature: 20.5, occupancy: true, time_of_day: 'morning' },
    day:     { lux: 800.0, color_temp_kelvin: 5600.0, temperature: 23.0, occupancy: true, time_of_day: 'day' },
    evening: { lux: 90.0,  color_temp_kelvin: 3000.0, temperature: 22.0, occupancy: true, time_of_day: 'evening' },
    night:   { lux: 4.0,   color_temp_kelvin: 2600.0, temperature: 21.0, occupancy: true, time_of_day: 'night' },
    empty:   { lux: 12.0,  color_temp_kelvin: 4000.0, temperature: 21.5, occupancy: false, time_of_day: 'night' }
  };
  const MOOD_PRESETS = {
    chill:   { energy: 0.30, airiness: 0.62, warmth: 0.55, tension: 0.25 },
    warm:    { energy: 0.42, airiness: 0.48, warmth: 0.78, tension: 0.30 },
    bright:  { energy: 0.65, airiness: 0.45, warmth: 0.50, tension: 0.35 },
    focused: { energy: 0.55, airiness: 0.30, warmth: 0.45, tension: 0.40 },
    air:     { energy: 0.25, airiness: 0.85, warmth: 0.40, tension: 0.22 }
  };
  const SCENARIO_BY_PRESET = {
    morning: 'morning_light', day: 'gathering_lively', evening: 'evening_dining',
    night: 'late_night_unwinding', empty: 'rainy_focus'
  };

  /* ---------- 2. 曲式（SongArc + ArrangementSection） ---------- */
  /* jazzamb/engine/song_arc.py 的 _STAGE_DEFS：比例 + 密度包络 */
  const STAGE_DEFS = [
    ['intro', 0.10, 0.30, 0.42], ['build', 0.22, 0.48, 0.72], ['peak', 0.25, 0.85, 0.78],
    ['breath', 0.12, 0.26, 0.32], ['build2', 0.18, 0.60, 0.80], ['outro', 0.13, 0.34, 0.18]
  ];
  /* jazzamb/engine/arrangement.py 的 _STAGE_ROLES：声部配置 + lead 延迟引入 + 高光 */
  const STAGE_ROLES = {
    intro:  { roles: ['pad', 'comp'], leadIntro: 0, spot: null },
    build:  { roles: ['lead', 'pad', 'comp', 'bass', 'drums'], leadIntro: 2, spot: null },
    peak:   { roles: ['lead', 'comp', 'bass', 'drums', 'pad'], leadIntro: 0, spot: 'lead' },
    breath: { roles: ['pad', 'comp'], leadIntro: 0, spot: null },
    build2: { roles: ['lead', 'comp', 'bass', 'drums', 'pad'], leadIntro: 0, spot: null },
    outro:  { roles: ['lead', 'pad', 'comp', 'bass'], leadIntro: 2, spot: null }
  };
  const sectionsCache = {};
  function sectionsOf(track) {
    if (sectionsCache[track.style]) return sectionsCache[track.style];
    const total = track.bars;
    const list = [];
    if (track.style === 'peak_section') {
      /* 高潮段：整段都是 peak（发布页的「高潮段 · B · 18 小节」） */
      list.push(makeSection(0, 'peak', 1, total, 0.85, 0.78));
    } else {
      let cursor = 0;
      STAGE_DEFS.forEach((def, i) => {
        const bars = i === STAGE_DEFS.length - 1 ? total - cursor : Math.max(1, Math.round(total * def[1]));
        if (bars <= 0) return;
        list.push(makeSection(list.length, def[0], cursor + 1, cursor + bars, def[2], def[3]));
        cursor += bars;
      });
      if (list.length && list[list.length - 1].bar_end !== total) list[list.length - 1].bar_end = total;
    }
    sectionsCache[track.style] = list;
    return list;
  }
  function makeSection(index, stage, barStart, barEnd, densityStart, densityEnd) {
    const conf = STAGE_ROLES[stage] || STAGE_ROLES.intro;
    const bars = barEnd - barStart + 1;
    const densityAt = (bar) => {
      const t = bars <= 1 ? 1 : clamp((bar - barStart) / Math.max(1, bars - 1), 0, 1);
      return round(densityStart + (densityEnd - densityStart) * t, 3);
    };
    return {
      index, stage, bar_start: barStart, bar_end: barEnd, bars, count: bars,
      active_roles: conf.roles.slice(), spotlight_role: conf.spot, lead_intro_bars: conf.leadIntro,
      density: densityAt(barStart), density_at: densityAt
    };
  }
  function sectionAt(track, bar) {
    const list = sectionsOf(track);
    const b = ((Math.max(1, bar) - 1) % track.bars) + 1;
    for (const sec of list) if (sec.bar_start <= b && b <= sec.bar_end) return sec;
    return list[list.length - 1];
  }
  const sectionDict = (sec) => ({
    index: sec.index, stage: sec.stage, bars: sec.bar_start + '-' + sec.bar_end, count: sec.count,
    active_roles: sec.active_roles.slice(), spotlight: sec.spotlight_role,
    density: round(sec.density, 2), lead_intro_bars: sec.lead_intro_bars
  });

  /* ---------- 3. 状态 ---------- */
  const state = {
    startedAt: nowMs(),
    running: false,            // 机架是否在演奏（/api/rack/start|stop 决定）
    volume: 0.72,              // 全部通道共用的 gain
    trackKey: 'us_swing',
    versionId: 1, switchCount: 0, lastSwitch: {},
    loop: 0, lastCt: 0,
    wallAccum: 0, wallT0: 0,   // wall_clock_sec：自会话开始只增不减
    preset: 'day',
    mood: Object.assign({ style: 'us_swing', mood: 'bright', energy: 0.78, airiness: 0.32, warmth: 0.55, tension: 0.46 },
      SENSOR_PRESETS.day),
    synth: {
      state: 'ready', reason: '', startedAt: 0, lastReadyAt: nowIso(),
      rebuildCount: 0, skipCount: 0, motifSource: 'none', motifEmpty: true, motifSummary: {},
      lastSkipReason: ''
    },
    logs: []
  };
  function log(event, message, data) {
    const entry = { ts: nowIso().replace('T', ' '), epoch: round(nowMs() / 1000, 3), event, message };
    if (data) entry.data = data;
    state.logs.unshift(entry);
    if (state.logs.length > 200) state.logs.length = 200;
  }
  const currentTrack = () => TRACKS[state.trackKey];
  const scenarioName = () => {
    if (!state.mood.occupancy) return 'rainy_focus';
    return SCENARIO_BY_PRESET[state.mood.time_of_day] || 'gathering_lively';
  };

  /* ---------- 4. 音频（<audio> + Web Audio） ---------- */
  const audioEl = document.getElementById('demoAudio');
  const IS_FILE = location.protocol === 'file:';
  const urlCache = {};
  let actx = null, analyser = null, gainNode = null, sourceNode = null;

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = src;
      s.onload = () => { s.remove(); resolve(); };
      s.onerror = () => { s.remove(); reject(new Error('脚本加载失败: ' + src)); };
      document.head.appendChild(s);
    });
  }
  /* file:// 下 fetch/XHR 都被禁，而且 <audio> 指向 file:// 时 createMediaElementSource
     会因跨源输出静音（实测 analyser 全 0）。所以 file:// 走 audio/<name>.mp3.js 里的
     base64 → Blob URL（同源，Web Audio 可分析）；http(s) 直接用相对路径的 mp3。 */
  function resolveAudioUrl(file, forceBlob) {
    if (!IS_FILE && !forceBlob) return Promise.resolve('audio/' + file);
    if (urlCache[file]) return Promise.resolve(urlCache[file]);
    return loadScript('audio/' + file + '.js').then(() => {
      const bag = window.__JC_AUDIO_B64 || {};
      const b64 = bag[file];
      if (!b64) throw new Error('缺少 file:// 兜底音频数据: ' + file);
      bag[file] = null;
      const bin = atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const url = URL.createObjectURL(new Blob([bytes], { type: 'audio/mpeg' }));
      urlCache[file] = url;
      return url;
    });
  }

  function ensureContext() {
    if (actx || !audioEl) return actx;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    try {
      actx = new AC();
      analyser = actx.createAnalyser();
      analyser.fftSize = spec.fftSize;
      analyser.smoothingTimeConstant = 0;         // 包络自己做（快起慢落），不要组件自带平滑
      gainNode = actx.createGain();
      gainNode.gain.value = state.volume;
      sourceNode = actx.createMediaElementSource(audioEl);
      sourceNode.connect(analyser);
      analyser.connect(gainNode);
      gainNode.connect(actx.destination);
      audioEl.volume = 1;                         // 音量只由 gainNode 控制，避免和元素音量相乘两次
      spec.setup(actx.sampleRate, analyser.frequencyBinCount);
    } catch (err) {
      actx = null; analyser = null; gainNode = null; sourceNode = null;
    }
    return actx;
  }
  function applyVolume() {
    if (gainNode && actx) gainNode.gain.setTargetAtTime(state.volume, actx.currentTime, 0.03);
    else if (audioEl) audioEl.volume = clamp(state.volume, 0, 1);
  }
  function fadeTo(value, seconds) {
    if (gainNode && actx) {
      gainNode.gain.cancelScheduledValues(actx.currentTime);
      gainNode.gain.setTargetAtTime(value, actx.currentTime, Math.max(0.01, seconds / 3));
    } else if (audioEl) {
      audioEl.volume = clamp(value, 0, 1);
    }
  }
  function wallClock() {
    return state.wallAccum + (state.running ? (performance.now() - state.wallT0) / 1000 : 0);
  }
  /* 串行队列：换曲与启停不打架 */
  let opChain = Promise.resolve();
  const enqueue = (fn) => { opChain = opChain.then(fn).catch(() => {}); return opChain; };
  let preload = null;           // 首曲地址就绪（file:// 下要等 base64 脚本）

  /* 真正起播：等地址就绪 → play() */
  async function startPlaybackNow() {
    if (!audioEl) return;
    if (!audioEl.src && preload) { try { await preload; } catch (err) { /* 忽略 */ } }
    if (!state.running) return;
    try {
      await audioEl.play();
    } catch (err) {
      /* 自动播放策略或换源打断：下一次点击再试 */
    }
  }
  /* 跨源兜底：被跨域 iframe 嵌入时，同源相对路径的 mp3 也会被 Web Audio 判成跨源
     （createMediaElementSource 输出全 0）。播放中连续 2 秒「元素在走、分析器却是
     数字静音」就改用 audio/<name>.mp3.js 里的 Blob URL，位置接着放。 */
  let silentChecks = 0;
  async function swapToBlob() {
    const track = currentTrack();
    const at = audioEl ? audioEl.currentTime : 0;
    const wasRunning = state.running;
    let url;
    try { url = await resolveAudioUrl(track.file, true); } catch (err) { return; }
    if (!audioEl) return;
    audioEl.src = url;
    audioEl.loop = true;
    audioEl.load();
    await new Promise((resolve) => {
      let done = false;
      const finish = () => { if (!done) { done = true; resolve(); } };
      audioEl.addEventListener('loadedmetadata', finish, { once: true });
      audioEl.addEventListener('error', finish, { once: true });
      setTimeout(finish, 4000);
    });
    try { audioEl.currentTime = at; } catch (err) { /* 忽略 */ }
    if (wasRunning && state.running) await startPlaybackNow();
  }
  if (!IS_FILE) {
    let probe = null;
    setInterval(() => {
      if (!analyser || !audioEl || !state.running || audioEl.paused || audioEl.currentTime < 0.3) { silentChecks = 0; return; }
      if (!probe || probe.length !== analyser.fftSize) probe = new Float32Array(analyser.fftSize);
      analyser.getFloatTimeDomainData(probe);      // 自己探一次（页面不在「现在」屏时不会轮询 /api/spectrum）
      let peak = 0;
      for (let i = 0; i < probe.length; i++) { const abs = probe[i] < 0 ? -probe[i] : probe[i]; if (abs > peak) peak = abs; }
      silentChecks = peak === 0 ? silentChecks + 1 : 0;
      if (silentChecks >= 2 && audioEl.src.indexOf('blob:') !== 0) {
        silentChecks = 0;
        enqueue(swapToBlob);
      }
    }, 1000);
  }
  /* /api/rack/start：立刻置 running（UI 不等音频），实际起播排进队列 */
  function requestStart() {
    if (!state.running) { state.running = true; state.wallT0 = performance.now(); }
    const ctx = ensureContext();                  // 趁用户手势刚发生，把 AudioContext 建好并解锁
    if (ctx && ctx.state === 'suspended') { try { ctx.resume(); } catch (err) { /* 忽略 */ } }
    applyVolume();
    enqueue(startPlaybackNow);
    return true;
  }
  /* /api/rack/stop：位置冻结在停下那一刻 */
  function requestStop() {
    if (state.running) { state.wallAccum = wallClock(); state.running = false; }
    enqueue(() => { if (audioEl) audioEl.pause(); });
    return false;
  }

  function setTrack(key) {
    if (!TRACKS[key] || key === state.trackKey) return Promise.resolve(false);
    return enqueue(async () => {
      const track = TRACKS[key];
      const wasRunning = state.running;
      const oldBar = position().bar;
      if (audioEl && !audioEl.paused) {
        fadeTo(0, 0.16);
        await sleep(170);
        audioEl.pause();
      }
      const url = await resolveAudioUrl(track.file);
      const prev = state.trackKey;
      state.trackKey = key;
      state.loop = 0;
      state.lastCt = 0;
      state.versionId += 1;
      state.switchCount += 1;
      state.lastSwitch = {
        seq: state.switchCount, old_version: state.versionId - 1, new_version: state.versionId,
        old_bar: oldBar, new_bpm: trackBpm(track), new_total_bars: track.bars,
        crossfade_ms: 160, at: round((nowMs() - state.startedAt) / 1000, 3)
      };
      log('track_switch', '整曲换版（气氛切换）', { from: prev, to: key, file: track.file });
      if (audioEl) {
        audioEl.src = url;
        audioEl.loop = true;                       // 「它会一直演奏」
        audioEl.load();
        await new Promise((resolve) => {
          let done = false;
          const finish = () => { if (!done) { done = true; resolve(); } };
          audioEl.addEventListener('loadedmetadata', finish, { once: true });
          audioEl.addEventListener('error', finish, { once: true });
          setTimeout(finish, 4000);
        });
        try { audioEl.currentTime = 0; } catch (err) { /* 忽略 */ }
      }
      if (wasRunning && state.running) {
        await startPlaybackNow();
        fadeTo(state.volume, 0.2);
      }
      return true;
    });
  }

  /* 位置：bar 从 1 计，beat 是小节内 1.0~5.0（与 continuous_player.position() 一致） */
  function position() {
    const track = currentTrack();
    const bpm = trackBpm(track);
    const ct = Math.max(0, audioEl ? audioEl.currentTime || 0 : 0);
    if (ct < state.lastCt - 0.5) state.loop += 1;          // loop=true 回卷
    state.lastCt = ct;
    const barSec = 240 / bpm;
    const bar = clamp(Math.floor(ct / barSec) + 1, 1, track.bars);
    const beat = 1 + 4 * (ct - (bar - 1) * barSec) / barSec;
    return {
      bar, beat: round(beat, 3), pos_sec: round(ct, 3), pos_samples: Math.round(ct * 44100),
      version_id: state.versionId, total_bars: track.bars, bpm: round(bpm, 2), loop: state.loop,
      nominal_sec: round(track.bars * barSec, 3), wall_clock_sec: round(wallClock(), 3),
      playing: state.running, pending: false, pending_commit: false, in_crossfade: false
    };
  }
  function barSeconds() { return 240 / trackBpm(currentTrack()); }
  function nextBarIn() {
    const ct = audioEl ? audioEl.currentTime || 0 : 0;
    const barSec = barSeconds();
    return round(barSec - (ct % barSec), 3);
  }

  /* ---------- 4b. 软件渲染兜底（headless / 无 GPU） ---------- */
  /* player.html 画频谱倒影时用 ctx.filter = 'blur(6px)'。有 GPU 时无感；但无 GPU
     （headless --disable-gpu）下它会把主线程拖到 ~8fps，点击 / 定时器全部跟着迟滞。
     这里只在「帧间隔连续超标」时屏蔽这一处模糊：倒影 alpha ≤ 0.12，肉眼看不出差别，
     频谱柱、基线、刻度一律不动；有 GPU 的机器不会触发。 */
  (function guardCanvasBlur() {
    const proto = window.CanvasRenderingContext2D && window.CanvasRenderingContext2D.prototype;
    const desc = proto && Object.getOwnPropertyDescriptor(proto, 'filter');
    if (!desc || typeof desc.set !== 'function' || typeof requestAnimationFrame !== 'function') return;
    let enabled = true, slowFrames = 0, last = 0;
    const tick = (now) => {
      const dt = last ? now - last : 16;
      last = now;
      slowFrames = dt > 45 ? slowFrames + 1 : Math.max(0, slowFrames - 2);
      if (slowFrames >= 12) enabled = false;          // 约 1 秒的持续掉帧才判定为软件渲染
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    try {
      Object.defineProperty(proto, 'filter', {
        configurable: true, enumerable: desc.enumerable, get: desc.get,
        set(value) { if (!enabled && /blur/.test(String(value))) return; desc.set.call(this, value); }
      });
    } catch (err) { /* 改不了就照原样画 */ }
  })();

  /* ---------- 5. 频谱（SpectrumTap 的 JS 版，数据来自 AnalyserNode） ---------- */
  const spec = {
    fftSize: 2048, bands: 48, fps: 30,
    fMin: 40, fMax: 16000, dbFloor: -78, dbCeil: -22,
    attack: 0.55, release: 0.12, agcRelease: 0.995, agcFloor: 0.015, gamma: 1.7,
    values: new Float32Array(48), agc: 0.05, rms: 0, peak: 0, ts: 0, frames: 0, last: 0,
    edges: null, freq: null, time: null, history: [], dbPeak: -200, rawSilent: true,
    setup(sampleRate, bins) {
      this.freq = new Float32Array(bins);
      this.time = new Float32Array(this.fftSize);
      const fMax = Math.min(this.fMax, sampleRate / 2 - 100);
      const edges = [];
      for (let i = 0; i <= this.bands; i++) {
        const f = Math.pow(10, Math.log10(this.fMin) + (Math.log10(fMax) - Math.log10(this.fMin)) * i / this.bands);
        edges.push(Math.ceil(f * this.fftSize / sampleRate));      // searchsorted(freqs, f)
      }
      for (let i = 1; i < edges.length; i++) if (edges[i] <= edges[i - 1]) edges[i] = edges[i - 1] + 1;
      this.edges = edges.map((e) => clamp(e, 0, bins - 1));
    },
    analyse() {
      const now = performance.now();
      const dt = this.last ? Math.min(1, (now - this.last) / 1000) : 1 / this.fps;
      this.last = now;
      const frames = clamp(dt * this.fps, 0.2, 15);
      const out = new Float32Array(this.bands);
      if (analyser && this.edges) {
        analyser.getFloatFrequencyData(this.freq);
        analyser.getFloatTimeDomainData(this.time);
        let dbPeak = -200;
        for (let i = 0; i < this.bands; i++) {
          const a = this.edges[i];
          const b = Math.max(a + 1, this.edges[i + 1]);
          let best = 0;
          for (let k = a; k < b && k < this.freq.length; k++) {
            const db = this.freq[k];
            if (db > dbPeak) dbPeak = db;
            const norm = clamp((db - this.dbFloor) / (this.dbCeil - this.dbFloor), 0, 1);
            if (norm > best) best = norm;
          }
          out[i] = best;
        }
        this.dbPeak = dbPeak;
        let sum = 0, peak = 0;
        for (let i = 0; i < this.time.length; i++) {
          const v = this.time[i];
          sum += v * v;
          const abs = v < 0 ? -v : v;
          if (abs > peak) peak = abs;
        }
        this.rms = Math.sqrt(sum / this.time.length);
        this.peak = peak;
        this.rawSilent = peak === 0;              // 元素在播却是数字静音 = 被判成跨源
      } else {
        this.rms = 0; this.peak = 0; this.dbPeak = -200; this.rawSilent = true;
      }
      /* 逐帧 AGC：跟踪本帧最强频段，慢速回落，保证弱信号也有起伏 */
      let framePeak = 0;
      for (let i = 0; i < this.bands; i++) if (out[i] > framePeak) framePeak = out[i];
      this.agc = Math.max(framePeak, this.agc * Math.pow(this.agcRelease, frames), this.agcFloor);
      const up = 1 - Math.pow(1 - this.attack, frames);
      const down = 1 - Math.pow(1 - this.release, frames);
      for (let i = 0; i < this.bands; i++) {
        const target = Math.pow(clamp(out[i] / this.agc, 0, 1), this.gamma);
        const prev = this.values[i];
        this.values[i] = prev + (target - prev) * (target > prev ? up : down);
      }
      this.ts = nowMs();
      this.frames += 1;
      this.history.push(Array.from(this.values, (v) => round(v, 3)));
      if (this.history.length > 72) this.history.shift();
    },
    snapshot(withHistory, n) {
      this.analyse();
      const payload = {
        bands: Array.from(this.values, (v) => round(v, 4)), rms: round(this.rms, 4), peak: round(this.peak, 4),
        ts: this.ts, frames: this.frames, bands_count: this.bands, fps: this.fps, ok: true
      };
      if (withHistory) payload.history = this.history.slice(-clamp(n || 72, 1, 72));
      return payload;
    }
  };

  /* ---------- 6. 动机存储（motif_server.MotifStore 的 JS 版） ---------- */
  const DRUM_TRACK_MAP = { 36: 'kick', 35: 'kick', 38: 'snare', 40: 'snare', 37: 'snare', 42: 'hat', 44: 'hat',
                          46: 'open_hat', 49: 'clap', 39: 'clap', 37: 'rim' };
  const trackOf = (note) => DRUM_TRACK_MAP[note] || 'perc';
  const motif = {
    inputMode: 'melody', bpm: 112, quantize: '1/16', bars: 1, transportT0: null,
    active: new Map(),            // `${channel}:${note}` → 按住的音
    notes: [],                    // 已收尾的旋律音
    hits: new Map(),              // `${note}:${step}` → 鼓点
    cc: {}, sensor: {}, motion: {},
    stats: { messages: 0, clients: 0, melody_notes: 0, rhythm_hits: 0, started_at: nowIso() },
    version: 0, commitSeq: 0, commitAck: {}, lastCommitEpoch: 0, committedAt: '', committed: null,
    updatedAt: nowIso(), lastMessage: {}
  };
  const sockets = new Set();
  const touch = () => { motif.version += 1; motif.updatedAt = nowIso(); };

  function beatFromMsg(msg) {
    if (msg.beat !== undefined && msg.beat !== null) return Math.max(0, safeFloat(msg.beat, 0));
    const ts = safeFloat(msg.ts, nowMs());
    if (motif.transportT0 === null || Math.abs(ts - motif.transportT0) > 3600000) motif.transportT0 = ts;
    return Math.max(0, (ts - motif.transportT0) * motif.bpm / 60000);
  }
  function stepFromMsg(msg) {
    const bars = clamp(safeInt(msg.bars, motif.bars || 1), 1, 4);
    const total = bars * 16;
    const step = msg.step !== undefined && msg.step !== null ? safeInt(msg.step, 0) : Math.round(beatFromMsg(msg) / 0.25);
    return ((step % total) + total) % total;
  }
  function closeNote(key, endBeat, short) {
    const act = motif.active.get(key);
    if (!act) return false;
    motif.active.delete(key);
    const q = 0.25;
    const dur = short ? q : Math.max(q, Math.round((endBeat - act.startBeat) / q) * q);
    motif.notes.push({
      pitch: act.pitch, velocity: act.velocity, start_beat: round(act.startBeat, 4),
      duration_beats: round(clamp(dur, 0.05, 8), 4), channel: act.channel, source: act.source
    });
    if (motif.notes.length > 512) motif.notes = motif.notes.slice(-512);
    return true;
  }
  function noteOn(msg) {
    const note = safeInt(msg.note, -1);
    if (!(note >= 0 && note <= 127)) throw new TypeError('note 必须在 0-127: ' + msg.note);
    const velocity = clamp(safeInt(msg.velocity, 96), 1, 127);
    const channel = safeInt(msg.channel, 1);
    if (channel === 10) {
      const step = stepFromMsg(msg);
      motif.hits.set(note + ':' + step, { note, step, velocity, track: trackOf(note) });
      if (motif.hits.size > 512) {
        const ordered = Array.from(motif.hits.values()).sort((a, b) => (a.step - b.step) || (a.note - b.note)).slice(-512);
        motif.hits = new Map(ordered.map((ev) => [ev.note + ':' + ev.step, ev]));
      }
      let maxStep = 0;
      motif.hits.forEach((ev) => { if (ev.step > maxStep) maxStep = ev.step; });
      motif.bars = motif.hits.size ? clamp(Math.floor(maxStep / 16) + 1, 1, 4) : Math.max(1, motif.bars);
      return;
    }
    const ch = channel >= 1 && channel <= 16 && channel !== 10 ? channel : 1;
    const start = Math.max(0, Math.round(beatFromMsg(msg) / 0.25) * 0.25);
    const key = ch + ':' + note;
    if (motif.active.has(key)) closeNote(key, start, false);
    motif.active.set(key, {
      pitch: note, velocity, startBeat: round(start, 4), channel: ch,
      ts: safeFloat(msg.ts, nowMs()), source: String(msg.source || 'keyboard')
    });
  }
  function noteOff(msg) {
    const note = safeInt(msg.note, -1);
    const channel = safeInt(msg.channel, 1);
    if (channel === 10) {
      if (msg.remove) motif.hits.delete(note + ':' + stepFromMsg(msg));
      return;
    }
    const key = channel + ':' + note;
    if (!motif.active.has(key)) return;
    closeNote(key, beatFromMsg(msg), false);
  }
  function flushActive(short) {
    let count = 0;
    Array.from(motif.active.keys()).forEach((key) => { if (closeNote(key, beatFromMsg({}), short)) count += 1; });
    if (count) touch();
    return count;
  }
  function flushStale(maxAgeMs) {
    const cutoff = nowMs() - maxAgeMs;
    let count = 0;
    Array.from(motif.active.entries()).forEach(([key, act]) => {
      if (act.ts < cutoff) { closeNote(key, act.startBeat + 0.25, true); count += 1; }
    });
    if (count) touch();
    return count;
  }
  function contourOf(pitches) {
    if (!pitches.length) return 'wave';
    const first = pitches[0], last = pitches[pitches.length - 1];
    let peakIdx = 0, valleyIdx = 0;
    pitches.forEach((p, i) => { if (p > pitches[peakIdx]) peakIdx = i; if (p < pitches[valleyIdx]) valleyIdx = i; });
    if (last - first >= 3 && peakIdx >= pitches.length - 2) return 'asc';
    if (first - last >= 3 && valleyIdx <= 1) return 'desc';
    if (peakIdx > 0 && peakIdx < pitches.length - 1 && pitches[peakIdx] - Math.min(first, last) >= 2) return 'arch';
    return 'wave';
  }
  function melodyDict() {
    const sorted = motif.notes.slice().sort((a, b) => (a.start_beat - b.start_beat) || (a.pitch - b.pitch));
    const pitches = sorted.map((n) => n.pitch);
    const base = sorted.length ? sorted[0].start_beat : 0;
    const maxEnd = sorted.reduce((m, n) => Math.max(m, n.start_beat + n.duration_beats), 0);
    const bars = sorted.length ? Math.floor(maxEnd / 4) + (maxEnd % 4 > 1e-9 ? 1 : 0) : 0;
    return {
      notes: sorted, pitch_sequence: pitches,
      intervals: pitches.slice(1).map((p, i) => p - pitches[i]),
      rhythm: sorted.map((n) => round(n.start_beat - base, 4)),
      contour: contourOf(pitches), note_count: pitches.length, bars,
      range: pitches.length ? [Math.min.apply(null, pitches), Math.max.apply(null, pitches)] : [0, 0],
      velocity_mean: sorted.length ? round(sorted.reduce((s, n) => s + n.velocity, 0) / sorted.length, 1) : 0
    };
  }
  function rhythmDict() {
    const events = Array.from(motif.hits.values()).sort((a, b) => (a.step - b.step) || (a.note - b.note));
    const tracks = {};
    events.forEach((ev) => {
      const name = ev.track || trackOf(ev.note);
      if (!tracks[name]) tracks[name] = [];
      if (!tracks[name].includes(ev.step)) tracks[name].push(ev.step);
    });
    Object.keys(tracks).forEach((name) => { tracks[name].sort((a, b) => a - b); });
    const totalSteps = Math.max(1, motif.bars * 16);
    const stepPattern = [];
    for (let step = 0; step < totalSteps; step++) {
      stepPattern.push(['kick', 'snare', 'hat', 'open_hat'].map((name) => ((tracks[name] || []).includes(step) ? 1 : 0)));
    }
    return { bpm: motif.bpm, bars: motif.bars, steps_per_bar: 16, events, tracks, step_pattern: stepPattern, note_count: events.length };
  }
  function rebuildStats() {
    motif.stats.melody_notes = motif.notes.length;
    motif.stats.rhythm_hits = motif.hits.size;
  }
  function stateMessage() {
    rebuildStats();
    return {
      type: 'state', stats: Object.assign({}, motif.stats, { clients: sockets.size }),
      melody_notes: motif.notes.length, rhythm_hits: motif.hits.size, input_mode: motif.inputMode,
      committed_at: motif.committedAt || null, commit: Object.assign({}, motif.commitAck),
      motion: Object.assign({}, motif.motion), updated_at: motif.updatedAt
    };
  }
  function commitMotif(msg) {
    flushActive(false);
    rebuildStats();
    const melodyCount = motif.notes.length;
    const rhythmCount = motif.hits.size;
    const now = nowMs() / 1000;
    const sinceLast = motif.lastCommitEpoch ? now - motif.lastCommitEpoch : null;
    const queued = sinceLast !== null && sinceLast < COOLDOWN_SEC;
    const waitSec = queued ? Math.ceil(COOLDOWN_SEC - sinceLast) : 0;
    const force = !!msg.force;
    motif.commitSeq += 1;
    if (melodyCount === 0 && rhythmCount === 0 && !force) {
      motif.commitAck = {
        seq: motif.commitSeq, input_mode: motif.inputMode, accepted: false, reason: 'empty',
        message: '当前没有可确认的内容', at: nowIso(), melody_notes: 0, rhythm_hits: 0, queued: false, wait_sec: 0,
        forced: false, cooldown_sec: COOLDOWN_SEC, cooldown_remaining_sec: queued ? round(Math.max(0, waitSec), 1) : 0,
        has_committed: !!motif.committed
      };
      log('motif_commit', '确认跳过（空动机）', { input_mode: motif.inputMode });
    } else {
      motif.committedAt = nowIso();
      motif.committed = { committed_at: motif.committedAt, input_mode: motif.inputMode, melody: melodyDict(), rhythm: rhythmDict() };
      if (!queued) motif.lastCommitEpoch = now;
      motif.commitAck = {
        seq: motif.commitSeq, input_mode: motif.inputMode, accepted: true, reason: queued ? 'queued' : 'ok',
        message: queued ? '已排队，将在 ' + waitSec + ' 秒后开始准备' : '已提交', at: motif.committedAt,
        melody_notes: melodyCount, rhythm_hits: rhythmCount, queued, wait_sec: waitSec, forced: force,
        cooldown_sec: COOLDOWN_SEC,
        cooldown_remaining_sec: sinceLast === null ? 0 : round(Math.max(0, COOLDOWN_SEC - sinceLast), 1),
        has_committed: true
      };
      log('motif_commit', '确认: ' + (queued ? '已排队' : '已提交'), { input_mode: motif.inputMode, melody: melodyCount, rhythm: rhythmCount });
      beginRebuild(melodyCount, rhythmCount);
    }
    touch();
    return {
      type: 'state', commit: Object.assign({}, motif.commitAck), melody_notes: melodyCount, rhythm_hits: rhythmCount,
      committed_at: motif.committedAt || '', cooldown_remaining_sec: motif.commitAck.cooldown_remaining_sec || 0,
      stats: Object.assign({}, motif.stats, { clients: sockets.size })
    };
  }
  function panic() {
    flushActive(true);
    motif.notes = [];
    motif.hits = new Map();
    motif.bars = 1;
    motif.sensor = {};
    motif.motion = {};
    motif.cc = {};
    rebuildStats();
  }
  function handleMotif(msg) {
    if (!msg || typeof msg !== 'object') return { type: 'error', message: '消息必须是 JSON 对象' };
    const type = String(msg.type || '').trim().toLowerCase();
    motif.stats.messages += 1;
    motif.lastMessage = { type, ts: safeInt(msg.ts, nowMs()), at: nowIso() };
    try {
      if (type === 'ping') return { type: 'pong', ts: msg.ts, server_ts: nowMs() };
      if (type === 'hello') return null;
      if (type === 'note_on') noteOn(msg);
      else if (type === 'note_off') noteOff(msg);
      else if (type === 'cc') {
        const controller = safeInt(msg.controller, -1);
        if (!(controller >= 0 && controller <= 127)) throw new TypeError('controller 必须在 0-127');
        const value = clamp(safeInt(msg.value, 0), 0, 127);
        motif.cc[String(controller)] = value;
        if (controller === 1) motif.sensor.density = round(value / 127, 3);
        else if (controller === 2) motif.sensor.tension = round(value / 127, 3);
        motif.sensor.updated_at = nowIso();
      } else if (type === 'sensor') {
        ['alpha', 'beta', 'gamma', 'ax', 'ay', 'az', 'gx', 'gy', 'gz'].forEach((key) => {
          if (key in msg) motif.sensor[key] = round(safeFloat(msg[key], 0), 3);
        });
        const mapped = msg.mapped || {};
        if ('density' in mapped) motif.sensor.density = round(clamp(safeFloat(mapped.density, 0.5), 0, 1), 3);
        if ('tension' in mapped) motif.sensor.tension = round(clamp(safeFloat(mapped.tension, 0.3), 0, 1), 3);
        motif.sensor.updated_at = nowIso();
      } else if (type === 'motion' || type === 'motion_sample') {
        const samples = type === 'motion' ? (Array.isArray(msg.samples) ? msg.samples : []) : [[msg.t, msg.x, msg.y]];
        const buf = [];
        samples.forEach((sample) => {
          const t = safeFloat(sample && sample.t !== undefined ? sample.t : sample && sample[0], NaN);
          const x = safeFloat(sample && sample.x !== undefined ? sample.x : sample && sample[1], NaN);
          const y = safeFloat(sample && sample.y !== undefined ? sample.y : sample && sample[2], NaN);
          if (Number.isFinite(t) && Number.isFinite(x) && Number.isFinite(y)) buf.push([t, clamp(x, -1, 1), clamp(y, -1, 1)]);
        });
        if (buf.length) {
          const xs = buf.map((s) => s[1]), ys = buf.map((s) => s[2]);
          const mean = (a) => a.reduce((s, v) => s + v, 0) / a.length;
          const mx = mean(xs), my = mean(ys);
          const energy = Math.sqrt(mean(xs.map((v) => (v - mx) * (v - mx)) + ys.map((v) => (v - my) * (v - my))) / 2);
          motif.motion = { samples: buf.length, density: round(clamp(energy * 3, 0, 1), 3), tension: round(clamp(Math.abs(mx) + Math.abs(my), 0, 1), 3), updated_at: nowIso() };
          motif.sensor.density = motif.motion.density;
          motif.sensor.tension = motif.motion.tension;
        }
        return null;                                   // 高频消息：不触发广播
      } else if (type === 'transport') {
        if (msg.bpm !== undefined) motif.bpm = clamp(safeInt(msg.bpm, motif.bpm), 40, 220);
        if (msg.quantize) motif.quantize = String(msg.quantize);
      } else if (type === 'mode') {
        const mode = String(msg.mode || '').trim().toLowerCase();
        if (!['melody', 'rhythm', 'sensor'].includes(mode)) throw new TypeError('未知输入模式: ' + msg.mode);
        motif.inputMode = mode;
      } else if (type === 'panic') {
        panic();
      } else if (type === 'commit') {
        return commitMotif(msg);
      } else {
        return { type: 'error', message: '未知消息类型: ' + type };
      }
    } catch (err) {
      return { type: 'error', message: '字段校验失败', detail: String((err && err.message) || err) };
    }
    touch();
    return null;
  }
  /* 4 秒未收到 note_off 的挂音自动收尾（stale_loop） */
  setInterval(() => flushStale(4000), 500);
  /* 状态广播（≤ 5Hz，版本变化才发） */
  let lastBroadcastVersion = -1;
  setInterval(() => {
    if (motif.version === lastBroadcastVersion) return;
    lastBroadcastVersion = motif.version;
    if (!sockets.size) return;
    const payload = stateMessage();
    sockets.forEach((sock) => sock._deliver(payload));
  }, 250);

  /* WebSocket 替身：接口与原生一致（onopen/onmessage/onclose/readyState/send/close） */
  class MockWebSocket {
    constructor(url, protocols) {
      this.url = String(url);
      this.protocol = Array.isArray(protocols) ? String(protocols[0] || '') : String(protocols || '');
      this.extensions = '';
      this.binaryType = 'blob';
      this.bufferedAmount = 0;
      this.CONNECTING = 0; this.OPEN = 1; this.CLOSING = 2; this.CLOSED = 3;
      this.readyState = 0;
      this.onopen = null; this.onmessage = null; this.onerror = null; this.onclose = null;
      this._listeners = { open: [], message: [], error: [], close: [] };
      this.sent = [];
      sockets.add(this);
      setTimeout(() => this._open(), 40 + Math.floor(Math.random() * 60));
    }
    addEventListener(type, fn) { if (this._listeners[type]) this._listeners[type].push(fn); }
    removeEventListener(type, fn) {
      if (!this._listeners[type]) return;
      this._listeners[type] = this._listeners[type].filter((f) => f !== fn);
    }
    _fire(type, event) {
      const handler = this['on' + type];
      if (typeof handler === 'function') { try { handler.call(this, event); } catch (err) { /* 页面自己的错 */ } }
      (this._listeners[type] || []).slice().forEach((fn) => { try { fn.call(this, event); } catch (err) { /* 忽略 */ } });
    }
    _open() {
      if (this.readyState !== 0) return;
      this.readyState = 1;
      motif.stats.clients = sockets.size;
      this._fire('open', { type: 'open', target: this });
      this._deliver({ type: 'hello', server: 'jazzamb-motif', version: PROTOCOL_VERSION, schema: SCHEMA_VERSION,
                      motif_url: '/motifs', stats: Object.assign({}, motif.stats, { clients: sockets.size }) });
      touch();
    }
    _deliver(payload) {
      if (this.readyState !== 1) return;
      const event = { type: 'message', data: typeof payload === 'string' ? payload : JSON.stringify(payload), target: this };
      this._fire('message', event);
    }
    send(data) {
      if (this.readyState !== 1) throw new DOMException('Still in CONNECTING state.', 'InvalidStateError');
      const text = typeof data === 'string' ? data : String(data);
      this.sent.push(text);
      let msg;
      try { msg = JSON.parse(text); } catch (err) {
        this._deliver({ type: 'error', message: 'JSON 解析失败', detail: String(err.message || err) });
        return;
      }
      const reply = handleMotif(msg);
      if (reply) this._deliver(reply);
    }
    close(code, reason) {
      if (this.readyState === 2 || this.readyState === 3) return;
      this.readyState = 2;
      sockets.delete(this);
      motif.stats.clients = sockets.size;
      flushActive(true);
      this.readyState = 3;
      this._fire('close', { type: 'close', code: code || 1000, reason: reason || '', wasClean: true, target: this });
    }
  }
  MockWebSocket.CONNECTING = 0;
  MockWebSocket.OPEN = 1;
  MockWebSocket.CLOSING = 2;
  MockWebSocket.CLOSED = 3;
  window.WebSocket = MockWebSocket;

  /* ---------- 7. HTTP 路由 + fetch 拦截 ---------- */
  function rackStatus(pos) {
    const out = {};
    const duration = audioEl && Number.isFinite(audioEl.duration) ? audioEl.duration : 0;
    ROLES.forEach((role) => {
      out[role] = {
        loaded: !!audioEl && !!audioEl.src, gain: round(state.volume, 2), mute: false,
        pos_sec: round(pos.pos_sec, 2), duration: round(duration, 2), timbre: TIMBRES[role]
      };
    });
    return out;
  }
  function arrangementSummary() {
    const track = currentTrack();
    return {
      total_bars: track.bars, style: track.style,
      sections: sectionsOf(track).map(sectionDict), stem_count: STEM_COUNT,
      bpm: trackBpm(track), swing: track.swing, scenario: scenarioName()
    };
  }
  function targetParams() {
    const track = TRACKS[MOOD_TRACK[state.preset] || state.trackKey];
    return { style: track.style, bpm: trackBpm(track), swing: track.swing, density: track.density,
             airiness: track.airiness, warmth: track.warmth, tension: track.tension };
  }
  /* serve.py build_payload()：机架侧快照（player.html 的 deck.* 全部从这里来） */
  function deckPayload() {
    const track = currentTrack();
    const pos = position();
    const sec = sectionAt(track, pos.bar);
    const active = ROLES.filter((role) => {
      if (!sec.active_roles.includes(role)) return false;
      if (role === 'lead' && pos.bar < sec.bar_start + sec.lead_intro_bars) return false;
      return true;
    });
    const spot = sec.spotlight_role && active.includes(sec.spotlight_role) ? sec.spotlight_role : null;
    const playback = {
      version_id: pos.version_id, pending_version: 0, bar: pos.bar, beat: pos.beat, pos_sec: pos.pos_sec,
      nominal_sec: pos.nominal_sec, wall_clock_sec: pos.wall_clock_sec, loop: pos.loop, total_bars: pos.total_bars,
      switch_count: state.switchCount, last_switch: Object.assign({}, state.lastSwitch),
      crossfade_ms: 160.0, errors: 0, mode: state.running ? 'playing' : 'idle'
    };
    const params = { style: track.style, bpm: trackBpm(track), swing: track.swing, density: track.density,
                     airiness: track.airiness, warmth: track.warmth, tension: track.tension };
    const activeParams = Object.assign({}, params, { stage: sec.stage, bar_start: sec.bar_start, bar_end: sec.bar_end });
    const duration = audioEl && Number.isFinite(audioEl.duration) ? audioEl.duration : 0;
    const card = (name) => ({
      name, loaded: !!audioEl && !!audioEl.src, meta: { source: track.style, bpm: trackBpm(track), bars: track.bars },
      pos_sec: round(pos.pos_sec, 2), duration: round(duration, 2), gain: state.running ? 1 : 0, frozen: !state.running
    });
    const rack = rackStatus(pos);
    return {
      running: state.running, active: 'A', fading: false, crossfader: 0.0, crossfader_mode: 'auto',
      rhythm_on: true, lead_on: true, rhythm_gain: 1.0, lead_gain: 1.0,
      stems_pending: false, stems_pending_fields: [], stems_revision: 0, next_switch: null,
      A: card('A'), B: card('B'),
      rack, arrangement: arrangementSummary(),
      current_bar: pos.bar, current_section: sec.index, current_stage: sec.stage,
      active_roles: active, spotlight: spot,
      current_beat: pos.beat, pos_sec: pos.pos_sec, wall_clock_sec: pos.wall_clock_sec,
      playback, active_params: activeParams, target_params: targetParams(),
      guardrails: {
        scenario: scenarioName(), adjustments: [], before: {}, after: {},
        applied: 1, adjusted: 0, previous_bpm: trackBpm(track)
      },
      engine: { mode: 'stem_rack', connected: true, import_ok: true, raw: { bar: pos.bar, total_bars: track.bars }, error: null }
    };
  }
  /* web/app.py snapshot()：/api/status 的完整返回 */
  function statusPayload() {
    const track = currentTrack();
    const deck = deckPayload();
    const mood = state.mood;
    const params = {
      style: track.style, bpm: trackBpm(track), swing: track.swing, density: track.density,
      airiness: track.airiness, warmth: track.warmth, tension: track.tension, bars_per_segment: 8
    };
    return {
      ok: true, app: 'jazzamb-webui', version: APP_VERSION,
      server_time: nowIso().replace('T', ' '), uptime_sec: round((nowMs() - state.startedAt) / 1000, 1),
      running: state.running, style: track.style, mood: mood.mood,
      energy: round(mood.energy, 3), airiness: round(mood.airiness, 3), warmth: round(mood.warmth, 3), tension: round(mood.tension, 3),
      mood_state: Object.assign({}, mood),
      params, mapped: params, target_params: deck.target_params, pending_params: null,
      smoothing: { alpha: 0.25, updates: 0, last_update: null },
      bar: { bpm: trackBpm(track), bar_seconds: round(barSeconds(), 3), next_bar_in_sec: nextBarIn(), boundary_count: state.switchCount },
      sensors: {
        lux: round(mood.lux, 1), color_temp_kelvin: round(mood.color_temp_kelvin, 1), temperature: round(mood.temperature, 1),
        occupancy: !!mood.occupancy, time_of_day: mood.time_of_day
      },
      deck,
      active: deck.active, crossfader: deck.crossfader, crossfader_mode: deck.crossfader_mode, fading: false,
      stems_pending: false, stems_pending_fields: [], A: deck.A, B: deck.B,
      rhythm_on: true, lead_on: true, rhythm_gain: 1.0, lead_gain: 1.0,
      engine: { mapper: 'real', mapper_error: null, deck: 'stem_rack', deck_import_ok: true, deck_error: null },
      logs: state.logs.slice(0, 3)
    };
  }
  function applySensors(payload, source) {
    const body = payload || {};
    const values = {};
    if (typeof body.preset === 'string' && SENSOR_PRESETS[body.preset]) Object.assign(values, SENSOR_PRESETS[body.preset]);
    const mapping = { lux: 'lux', color_temp_kelvin: 'color_temp_kelvin', temperature: 'temperature',
                      occupancy: 'occupancy', time_of_day: 'time_of_day' };
    Object.keys(mapping).forEach((key) => {
      if (!(key in body)) return;
      const attr = mapping[key];
      if (attr === 'occupancy') values[attr] = !!body[key];
      else if (attr === 'time_of_day') values[attr] = String(body[key]);
      else values[attr] = safeFloat(body[key], state.mood[attr]);
    });
    const changed = {};
    Object.keys(values).forEach((key) => {
      if (state.mood[key] !== values[key]) { state.mood[key] = values[key]; changed[key] = values[key]; }
    });
    if (typeof body.preset === 'string' && MOOD_TRACK[body.preset]) {
      state.preset = body.preset;
      const track = TRACKS[MOOD_TRACK[body.preset]];
      const scenario = SCENARIO_BY_PRESET[body.preset];
      const moodPreset = { morning_light: 'bright', gathering_lively: 'bright', evening_dining: 'warm',
                           late_night_unwinding: 'air', rainy_focus: 'focused' }[scenario];
      if (moodPreset && MOOD_PRESETS[moodPreset]) {
        state.mood.mood = moodPreset;
        Object.assign(state.mood, MOOD_PRESETS[moodPreset]);
        state.mood.style = track.style;
      }
      setTrack(MOOD_TRACK[body.preset]);               // 换气氛 = 换曲（真正换音频）
    }
    log(source || 'simulator', '环境遥测已更新', { preset: body.preset, changed });
    const snap = statusPayload();
    snap.changed = changed;
    return snap;
  }
  function applyMood(payload) {
    const body = payload || {};
    const changed = {};
    if (typeof body.mood === 'string' && MOOD_PRESETS[body.mood] &&
        !['energy', 'airiness', 'warmth', 'tension'].some((key) => key in body)) {
      Object.entries(MOOD_PRESETS[body.mood]).forEach(([key, value]) => { state.mood[key] = value; changed[key] = value; });
    }
    if (body.style && TRACKS[body.style]) {
      state.mood.style = body.style;
      changed.style = body.style;
      setTrack(body.style);
    }
    if (typeof body.mood === 'string' && body.mood) { state.mood.mood = body.mood; changed.mood = body.mood; }
    ['energy', 'airiness', 'warmth', 'tension'].forEach((key) => {
      if (key in body) { state.mood[key] = clamp(safeFloat(body[key], state.mood[key]), 0, 1); changed[key] = round(state.mood[key], 3); }
    });
    log('mood_update', '情绪/风格参数已更新', { changed, target: targetParams() });
    const snap = statusPayload();
    snap.changed = changed;
    snap.pending_params = null;
    return snap;
  }
  /* serve.py synthesis_status_payload()：commit 之后走 rebuilding → ready */
  function beginRebuild(melodyCount, rhythmCount) {
    state.synth.state = 'rebuilding';
    state.synth.reason = 'motif_commit';
    state.synth.startedAt = nowMs();
    state.synth.rebuildCount += 1;
    state.synth.motifSource = 'committed';
    state.synth.motifEmpty = false;
    state.synth.motifSummary = { melody_notes: melodyCount, rhythm_hits: rhythmCount };
    setTimeout(() => {
      if (state.synth.state !== 'rebuilding') return;
      state.synth.state = 'ready';
      state.synth.lastReadyAt = nowIso();
      state.versionId += 1;                          // 新一版编曲在小节线接管
      state.switchCount += 1;
      state.lastSwitch = {
        seq: state.switchCount, old_version: state.versionId - 1, new_version: state.versionId,
        old_bar: position().bar, new_bpm: trackBpm(currentTrack()), new_total_bars: currentTrack().bars,
        crossfade_ms: 5, at: round((nowMs() - state.startedAt) / 1000, 3)
      };
      log('synthesis_ready', '整曲重建完成', { version: state.versionId, motif: state.synth.motifSummary });
    }, 3600);
  }
  function synthPayload() {
    const track = currentTrack();
    const pos = position();
    const rebuilding = state.synth.state === 'rebuilding';
    const elapsed = rebuilding ? Math.max(0, (nowMs() - state.synth.startedAt) / 1000) : 0;
    const display = rebuilding ? 'rebuilding' : (state.running ? 'ready' : 'paused');
    const done = rebuilding ? clamp(Math.floor(elapsed * 7), 0, STEM_COUNT) : STEM_COUNT;
    return {
      state: display, reason: state.synth.reason,
      started_at: rebuilding ? nowIso() : null, elapsed_sec: round(elapsed, 1),
      last_ready_at: state.synth.lastReadyAt, cooldown_remaining_sec: 0, pending: rebuilding,
      version: rebuilding ? state.versionId + 1 : state.versionId, stems_total: STEM_COUNT, stems_done: done,
      params: { style: track.style, bpm: trackBpm(track) },
      message: { rebuilding: '正在把这一段编进下一小节', ready: '就绪', paused: '播放已暂停', warming: '首次构建中' }[display] || '',
      playing_version: state.versionId, current_bar: pos.bar, wall_clock_sec: pos.wall_clock_sec,
      pending_version: rebuilding ? state.versionId + 1 : 0, last_switch: Object.assign({}, state.lastSwitch),
      crossfade_ms: 5.0, pending_expressive: false, last_skip_reason: state.synth.lastSkipReason, error: '',
      rebuild_count: state.synth.rebuildCount, skip_count: state.synth.skipCount, recent_decisions: [],
      motif_source: state.synth.motifSource, motif_empty: state.synth.motifEmpty,
      motif_summary: Object.assign({}, state.synth.motifSummary)
    };
  }
  /* serve.py motif_status_payload() */
  function motifStatusPayload() {
    const melody = melodyDict();
    const rhythm = rhythmDict();
    const tracks = {};
    Object.entries(rhythm.tracks).forEach(([name, steps]) => { tracks[name] = steps.length; });
    const sensor = motif.sensor;
    return {
      ok: true, server_online: true, connected_clients: sockets.size,
      input_mode: motif.inputMode, input_mode_valid: true,
      mobile_url: 'https://example.invalid/remote',      // 演示不提供手机遥控器
      bpm: motif.bpm,
      melody: {
        notes: melody.note_count, has_data: melody.note_count > 0, pitch_range: melody.range,
        contour: melody.contour, bars: melody.bars, updated_at: motif.updatedAt
      },
      rhythm: {
        hits: rhythm.note_count, has_data: rhythm.note_count > 0, tracks,
        bars: motif.bars, steps_per_bar: 16
      },
      sensor: {
        density: safeFloat(sensor.density, 0), tension: safeFloat(sensor.tension, 0),
        alpha: safeFloat(sensor.alpha, 0), beta: safeFloat(sensor.beta, 0), gamma: safeFloat(sensor.gamma, 0),
        has_data: ['density', 'tension', 'alpha', 'beta', 'gamma'].some((key) => sensor[key] !== undefined && sensor[key] !== null)
      },
      motion: Object.keys(motif.motion).length ? Object.assign({}, motif.motion) : null,
      committed_at: motif.committedAt || '', updated_at: motif.updatedAt,
      stats: { clients: sockets.size }
    };
  }
  function logPayload(query) {
    const limit = clamp(safeInt((query && query.get('limit')) || 10, 10), 1, 200);
    const entries = state.logs.slice(0, limit);
    return { ok: true, count: entries.length, log: entries };
  }

  /* ---------- 6b. 哼唱 → 音符（POST /api/motif/from-audio） ---------- */
  /* serve.py 的 audio_to_melody(basic-pitch) + motif_server._audio_melody 的静态演示版：
     一次识别 = 整条 melody_notes 整体替换（不是追加），input_mode 落 "melody"。
     数值来自 data/verify/audio_motif_verify/report.json 的 melody8 结果
     （同一份也写在 docs/demo/basic_pitch_demo.json，音频 audio/basic_pitch_demo.wav）。
     fetch 拦截里 FormData body 读不到（init.body 不是 string → body={}），handler 不读 body。 */
  const BASIC_PITCH_DEMO = {
    engine: 'basic_pitch', model: 'icassp_2022/nmp.onnx', bpm: 120, note_count: 8,
    pitch_sequence: [60, 64, 67, 72, 71, 67, 64, 60],
    intervals: [4, 3, 5, -1, -4, -3, -4],
    contour: 'arch', bars: 2,
    notes: [
      { pitch: 60, velocity: 94, start_beat: 0.0, duration_beats: 0.5, channel: 1, source: 'basic-pitch' },
      { pitch: 64, velocity: 100, start_beat: 0.5, duration_beats: 0.5, channel: 1, source: 'basic-pitch' },
      { pitch: 67, velocity: 99, start_beat: 1.0, duration_beats: 0.5, channel: 1, source: 'basic-pitch' },
      { pitch: 72, velocity: 105, start_beat: 1.5, duration_beats: 0.5, channel: 1, source: 'basic-pitch' },
      { pitch: 71, velocity: 101, start_beat: 2.0, duration_beats: 0.5, channel: 1, source: 'basic-pitch' },
      { pitch: 67, velocity: 98, start_beat: 2.5, duration_beats: 0.5, channel: 1, source: 'basic-pitch' },
      { pitch: 64, velocity: 97, start_beat: 3.0, duration_beats: 0.5, channel: 1, source: 'basic-pitch' },
      { pitch: 60, velocity: 85, start_beat: 3.5, duration_beats: 2.5, channel: 1, source: 'basic-pitch' }
    ],
    audio: 'audio/basic_pitch_demo.wav'
  };
  function audioMotifFromDemo() {
    motif.notes = BASIC_PITCH_DEMO.notes.map((n) => Object.assign({}, n));
    motif.inputMode = 'melody';
    rebuildStats();
    touch();
    log('audio_motif', '哼唱识别（demo）：已听出 8 个音', { note_count: motif.notes.length, bpm: 112 });
    return {
      ok: true, note_count: BASIC_PITCH_DEMO.note_count,
      pitch_sequence: BASIC_PITCH_DEMO.pitch_sequence.slice(),
      intervals: BASIC_PITCH_DEMO.intervals.slice(),
      contour: BASIC_PITCH_DEMO.contour, bars: BASIC_PITCH_DEMO.bars, bpm: 112,
      message: '已听出 ' + BASIC_PITCH_DEMO.note_count + ' 个音'
    };
  }

  const ROUTES = [
    ['GET', '/api/status', () => statusPayload()],
    ['POST', '/api/mood', (body) => applyMood(body)],
    ['POST', '/api/simulator', (body) => applySensors(body, 'simulator')],
    ['POST', '/api/ha/webhook', (body) => applySensors(body, 'ha_webhook')],
    ['GET', '/api/rack', () => ({ ok: true, rack: rackStatus(position()), arrangement: arrangementSummary(), current: deckPayload() })],
    ['POST', '/api/rack/start', () => {
      const was = state.running;
      requestStart();
      if (!was) log('deck_start', '多通道机架已启动', { track: state.trackKey, version: state.versionId });
      return { ok: true, running: true };
    }],
    ['POST', '/api/rack/stop', () => {
      const was = state.running;
      const frozen = position().pos_sec;
      requestStop();
      if (was) log('deck_stop', '多通道机架已停止（位置冻结）', { pos_sec: frozen });
      return { ok: true, running: false };
    }],
    ['POST', '/api/rack/channel', (body) => {
      const role = (body || {}).role;
      if (!ROLES.includes(role)) return [400, { error: 'unknown role: ' + role }];
      if ('gain' in body) state.volume = clamp(safeFloat(body.gain, state.volume), 0, 1);
      applyVolume();
      return { ok: true, role, gain: round(state.volume, 3), mute: false };
    }],
    ['GET', '/api/spectrum', (body, query) => spec.snapshot(query && ['1', 'true', 'yes'].includes(query.get('history')),
                                                                query ? safeInt(query.get('n'), 72) : 72)],
    ['GET', '/api/synthesis/status', () => synthPayload()],
    ['GET', '/api/motif/status', () => motifStatusPayload()],
    ['POST', '/api/motif/from-audio', () => audioMotifFromDemo()],
    ['POST', '/api/motif/commit', () => { commitMotif({}); return { ok: true }; }],
    ['POST', '/api/motif/clear', () => { panic(); touch(); return { ok: true }; }],
    ['GET', '/api/health', () => ({ ok: true, app: 'jazzamb-webui', version: APP_VERSION })],
    ['GET', '/api/log', (body, query) => logPayload(query)]
  ];

  const jsonResponse = (payload, status) => {
    const body = Array.isArray(payload) ? payload[1] : payload;
    const code = Array.isArray(payload) ? payload[0] : status;
    return new Response(JSON.stringify(body), { status: code, headers: { 'Content-Type': 'application/json; charset=utf-8' } });
  };
  const realFetch = window.fetch ? window.fetch.bind(window) : null;
  window.fetch = function (input, init) {
    const raw = typeof input === 'string' ? input : (input && input.url) || String(input);
    const noOrigin = raw.replace(/^[a-z][a-z0-9+.-]*:\/\/[^/]*/i, '');
    const qIndex = noOrigin.indexOf('?');
    const pathname = (qIndex >= 0 ? noOrigin.slice(0, qIndex) : noOrigin).replace(/^\.\//, '');
    const query = new URLSearchParams(qIndex >= 0 ? noOrigin.slice(qIndex + 1) : '');
    if (!/^\/?api\//.test(pathname) || !realFetch) return realFetch ? realFetch(input, init) : Promise.reject(new Error('fetch 不可用'));
    const method = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    let body = {};
    if (init && typeof init.body === 'string' && init.body) { try { body = JSON.parse(init.body); } catch (err) { body = {}; } }
    const path = '/' + pathname.replace(/^\/+/, '');
    return sleep(2).then(() => {
      for (const [verb, route, handler] of ROUTES) {
        if (verb === method && route === path) return jsonResponse(handler(body, query), 200);
      }
      return jsonResponse({ ok: false, error: 'not found: ' + method + ' ' + path }, 404);
    });
  };

  /* ---------- 8. pywebview：窗口按钮（网页没有窗口可控制） ---------- */
  const WEB_DEMO_NOTE = '这是网页演示，窗口控制仅在桌面版可用';
  window.pywebview = {
    api: {
      minimize() { toast(WEB_DEMO_NOTE); return Promise.resolve(true); },
      toggle_max() {
        const maximized = !document.body.classList.contains('maximized');
        toast(WEB_DEMO_NOTE);
        return Promise.resolve({ maximized });
      },
      close() { toast(WEB_DEMO_NOTE); return Promise.resolve(true); },
      open_debug() { toast('这是网页演示，调试台仅在桌面版可用'); return Promise.resolve(true); }
    }
  };

  /* ---------- 9. 启动：按预览参数定初始曲目 / 气氛 ---------- */
  const params = new URLSearchParams(location.search);
  const wantTrack = params.get('track');
  const wantMood = params.get('mood');
  if (wantMood && SENSOR_PRESETS[wantMood]) {
    state.preset = wantMood;
    Object.assign(state.mood, SENSOR_PRESETS[wantMood]);
  }
  const startKey = (wantTrack && TRACKS[wantTrack]) ? wantTrack : MOOD_TRACK[state.preset];
  if (startKey && startKey !== state.trackKey) { state.trackKey = startKey; state.mood.style = startKey; }
  if (audioEl) {
    audioEl.loop = true;
    audioEl.volume = clamp(state.volume, 0, 1);
    audioEl.preload = 'auto';
    /* 预载首曲：file:// 走 Blob URL，http(s) 直接用相对路径 */
    preload = resolveAudioUrl(currentTrack().file).then((url) => {
      if (audioEl && !audioEl.getAttribute('src')) audioEl.src = url;
    });
    preload.catch(() => {});
  }

  /* 调试 / 验收用：window.__jcMock */
  window.__jcMock = {
    state, motif, spec, TRACKS, MOOD_TRACK, BPM_SOURCE, audio: audioEl,
    get context() { return actx; }, get analyser() { return analyser; },
    routes: ROUTES.map((r) => r[0] + ' ' + r[1]), position, setTrack,
    basicPitchDemo: BASIC_PITCH_DEMO, audioMotifFromDemo
  };
})();
