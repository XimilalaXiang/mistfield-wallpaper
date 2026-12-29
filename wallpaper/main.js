/*
 * Mistfield 雾域 — 一组低饱和冷灰调的柔光色场，
 * 色彩随真实时间在 24 小时里缓慢流动。
 * WebGL 全屏片元着色器：5 团色光在 OKLab 空间插值出的色板上缓慢漂移。
 */
(() => {
  'use strict';

  /* ------------------------------------------------------------------ *
   *  1. 昼夜色板
   *  每个关键帧：小时 + 5 个颜色（从环境暗色 → 高光色）。
   *  色调统一压得很低，只有清晨/黄昏带一点点暖。
   * ------------------------------------------------------------------ */
  const KEYS = [
    { h: 0.0,  c: ['#101623', '#172032', '#1e2a3e', '#28364e', '#334660'] },
    { h: 2.5,  c: ['#0b1019', '#111a28', '#182336', '#212e45', '#2a3a54'] },
    { h: 4.8,  c: ['#151d2d', '#1f2c44', '#2f415d', '#475d7d', '#7086a6'] },
    { h: 6.6,  c: ['#2b3750', '#4b5a78', '#8791a9', '#bca8a8', '#e2c4ae'] },
    { h: 9.0,  c: ['#7d93ab', '#98adc2', '#b5c8d9', '#d0dfea', '#e8f0f6'] },
    { h: 12.5, c: ['#93a9c0', '#b4c6d7', '#ccdae6', '#dfe9f1', '#eef4f9'] },
    { h: 16.0, c: ['#96a9bc', '#b1bfcc', '#c9ccc9', '#dcd6cc', '#ece4d7'] },
    { h: 18.6, c: ['#3d4860', '#5f647e', '#93858e', '#bf9585', '#dfb08e'] },
    { h: 20.6, c: ['#1a2030', '#282942', '#3d3757', '#544b69', '#77688a'] },
    { h: 24.0, c: ['#101623', '#172032', '#1e2a3e', '#28364e', '#334660'] },
  ];

  /* ------------------------------------------------------------------ *
   *  2. 颜色数学：sRGB ↔ linear ↔ OKLab
   * ------------------------------------------------------------------ */
  const srgbToLinear = (c) => (c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));

  function hexToLinear(hex) {
    const n = parseInt(hex.slice(1), 16);
    return [
      srgbToLinear(((n >> 16) & 255) / 255),
      srgbToLinear(((n >> 8) & 255) / 255),
      srgbToLinear((n & 255) / 255),
    ];
  }

  function linearToOklab(r, g, b) {
    const l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b;
    const m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b;
    const s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b;
    const l_ = Math.cbrt(l), m_ = Math.cbrt(m), s_ = Math.cbrt(s);
    return [
      0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
      1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
      0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    ];
  }

  function oklabToLinear(L, a, b) {
    const l_ = L + 0.3963377774 * a + 0.2158037573 * b;
    const m_ = L - 0.1055613458 * a - 0.0638541728 * b;
    const s_ = L - 0.0894841775 * a - 1.2914855480 * b;
    const l = l_ * l_ * l_, m = m_ * m_ * m_, s = s_ * s_ * s_;
    return [
      4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
      -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
      -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    ];
  }

  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const wrap24 = (h) => ((h % 24) + 24) % 24;

  /** linear RGB → sRGB 字节，精确分段曲线（与着色器输出一致；纯 1/2.2 会把暗部抬亮） */
  function srgbByte(v) {
    v = clamp(v, 0, 1);
    const s = v <= 0.0031308 ? 12.92 * v : 1.055 * Math.pow(v, 1 / 2.4) - 0.055;
    return Math.round(255 * s);
  }

  // 预计算每个关键帧的 OKLab 值
  const PALETTE = KEYS.map((k) => ({
    h: k.h,
    lab: k.c.map((hex) => linearToOklab(...hexToLinear(hex))),
  }));

  /** 返回某一时刻的 5 个颜色（linear RGB 扁平数组）；传入 out 可复用缓冲区避免每帧分配 */
  function paletteAt(hour, out) {
    hour = wrap24(hour);
    let i = 0;
    while (i < PALETTE.length - 2 && hour >= PALETTE[i + 1].h) i++;
    const a = PALETTE[i], b = PALETTE[i + 1];
    let t = (hour - a.h) / Math.max(1e-6, b.h - a.h);
    t = clamp(t, 0, 1);
    t = t * t * (3 - 2 * t); // smoothstep：在关键帧附近多停留一会儿
    out = out || new Float32Array(15);
    for (let k = 0; k < 5; k++) {
      const A = a.lab[k], B = b.lab[k];
      const rgb = oklabToLinear(
        A[0] + (B[0] - A[0]) * t,
        A[1] + (B[1] - A[1]) * t,
        A[2] + (B[2] - A[2]) * t
      );
      out[k * 3 + 0] = clamp(rgb[0], 0, 1);
      out[k * 3 + 1] = clamp(rgb[1], 0, 1);
      out[k * 3 + 2] = clamp(rgb[2], 0, 1);
    }
    return out;
  }

  /* ------------------------------------------------------------------ *
   *  3. 色光团的布局（坐标基于 16:9 的 q 空间：x∈[-0.89,0.89], y∈[-0.5,0.5]）
   * ------------------------------------------------------------------ */
  const BLOBS = [
    { x: -0.62, y:  0.30, r: 0.78, ax: 0.16, ay: 0.12, tx: 71,  ty: 97,  px: 0.3, py: 1.1 },
    { x:  0.54, y: -0.30, r: 0.72, ax: 0.14, ay: 0.15, tx: 89,  ty: 61,  px: 1.7, py: 0.4 },
    { x:  0.02, y:  0.42, r: 0.88, ax: 0.18, ay: 0.10, tx: 113, ty: 79,  px: 2.4, py: 2.0 },
    { x:  0.78, y:  0.34, r: 0.62, ax: 0.12, ay: 0.14, tx: 67,  ty: 103, px: 4.1, py: 1.3 },
    { x: -0.60, y: -0.34, r: 0.74, ax: 0.15, ay: 0.13, tx: 83,  ty: 109, px: 5.0, py: 3.2 },
  ];
  const TAU = Math.PI * 2;
  // 着色器里原来的 pow(w, 1.4)（w = exp(-d²/r²)）等价于 exp(-1.4·d²/r²)，
  // 把 1.4 折进半径：r' = r / √1.4，片元里省掉每像素 5 次 pow()
  const FALLOFF_FOLD = 1 / Math.sqrt(1.4);

  /* ------------------------------------------------------------------ *
   *  4. 状态（键名与 project.json 的属性名保持一致，全部小写）
   * ------------------------------------------------------------------ */
  const DEFAULTS = {
    timemode: 'auto',    // auto | manual
    manualhour: 12,      // 0..24
    speed: 1,            // 昼夜流速倍率
    drift: 40,           // 色光团漂移速度 0..100
    softness: 100,       // 色光团扩散 60..160
    grain: 12,           // 颗粒 0..100
    grainmotion: true,   // 动态颗粒（false 时静态颗粒，更省电）
    vignette: 22,        // 暗角 0..100
    brightness: 100,     // 亮度 50..150
    saturation: 100,     // 饱和度 0..150
  };
  const state = { ...DEFAULTS };

  const CONTROLS = [
    { key: 'manualhour', label: '时间', min: 0,   max: 24,  step: 0.1,  fmt: (v) => Number(v).toFixed(1) + 'h' },
    { key: 'speed',      label: '流速', min: 0.25, max: 4,  step: 0.05, fmt: (v) => Number(v).toFixed(2) + '×' },
    { key: 'drift',      label: '漂移', min: 0,   max: 100, step: 1,    fmt: (v) => Math.round(v) },
    { key: 'softness',   label: '扩散', min: 60,  max: 160, step: 1,    fmt: (v) => Math.round(v) },
    { key: 'grain',      label: '颗粒', min: 0,   max: 100, step: 1,    fmt: (v) => Math.round(v) },
    { key: 'vignette',   label: '暗角', min: 0,   max: 100, step: 1,    fmt: (v) => Math.round(v) },
    { key: 'brightness', label: '亮度', min: 50,  max: 150, step: 1,    fmt: (v) => Math.round(v) },
    { key: 'saturation', label: '饱和', min: 0,   max: 150, step: 1,    fmt: (v) => Math.round(v) },
  ];

  const CHIPS = [
    { label: '现在',  mode: 'auto' },
    { label: '深夜',  hour: 2.4 },
    { label: '日出',  hour: 6.6 },
    { label: '正午',  hour: 12.5 },
    { label: '黄昏',  hour: 18.6 },
    { label: '入夜',  hour: 20.8 },
  ];

  /* ------------------------------------------------------------------ *
   *  5. 运行时
   * ------------------------------------------------------------------ */
  const canvas = document.getElementById('stage');
  const body = document.body;
  let gl = null;
  let prog = null;
  let U = null;
  let aspect = 16 / 9;

  // 自动模式的时间锚点：anchorWallMs 那一刻展示到 anchorHour，之后按 speed 倍率随真实时间展开。
  // 一切都由 Date.now() 推导，所以 rAF 被节流 / 暂停 / 休眠都不会让时钟走慢。
  function wallClockHour() {
    const d = new Date();
    return wrap24(d.getHours() + d.getMinutes() / 60 + d.getSeconds() / 3600);
  }
  function autoHour(nowMs) {
    return wrap24(anchorHour + ((nowMs - anchorWallMs) / 3600000) * state.speed);
  }
  let anchorHour = wallClockHour();
  let anchorWallMs = Date.now();
  let lastSpeed = state.speed;
  let lastTimemode = state.timemode;

  let shownHour = state.timemode === 'manual' ? state.manualhour : anchorHour;
  let driftTime = 0;
  let lastTs = 0;
  let paused = false;
  let stillMode = false;

  /* ---- WebGL ---- */
  const VERT = `
    attribute vec2 aPos;
    void main() { gl_Position = vec4(aPos, 0.0, 1.0); }
  `;

  const FRAG = `
    precision highp float;

    uniform vec2  uRes;
    uniform float uAspect;
    uniform vec3  uCol[5];
    uniform vec2  uPos[5];
    uniform float uRad[5];
    uniform float uSat;
    uniform float uBright;
    uniform float uVig;
    uniform float uGrain;
    uniform float uSeed;

    // Dave Hoskins hash12。旧版 fract(p*vec2(123.34,456.21)) 对整数像素坐标有周期性：
    // 0.34=17/50 让颗粒每 50px 横向重复、0.21=21/100 每 100px 纵向重复；
    // 且种子变大后 float32 精度退化（一行内不同取值从 211 种掉到 32 种）。
    float hash(vec2 p) {
      vec3 p3 = fract(vec3(p.xyx) * 0.1031);
      p3 += dot(p3, p3.yzx + 33.33);
      return fract((p3.x + p3.y) * p3.z);
    }

    void main() {
      vec2 uv = gl_FragCoord.xy / uRes;
      // 竖屏时把设计空间转置 90°（沿用 16:9 的横向构图），避免 5 团色光被挤成一条竖带
      vec2 q  = uAspect < 1.0
        ? vec2((uv.y - 0.5), (uv.x - 0.5) * uAspect) * 1.7777778
        : vec2((uv.x - 0.5) * uAspect, uv.y - 0.5);

      vec3  col  = vec3(0.0);
      float wsum = 0.0;
      for (int i = 0; i < 5; i++) {
        vec2  d = q - uPos[i];
        // 原来这里的 pow(w, 1.4) 已折进 CPU 端半径：exp(-d²/r²)^1.4 = exp(-d²/(r/√1.4)²)
        float w = exp(-dot(d, d) / max(1e-5, uRad[i] * uRad[i]));
        col  += uCol[i] * w;
        wsum += w;
      }
      col /= max(wsum, 1e-6);

      // 饱和度 / 亮度（线性光空间里做）
      float lum = dot(col, vec3(0.2126, 0.7152, 0.0722));
      col = mix(vec3(lum), col, uSat) * uBright;

      // 暗角
      float rn  = length((uv - 0.5) * 2.0) * 0.70710678;
      float vig = smoothstep(0.45, 1.0, rn);
      col *= 1.0 - uVig * vig;

      // 输出到 sRGB（精确分段曲线；纯 1/2.2 近似会把暗部整体抬亮）
      vec3 c = max(col, 0.0);
      vec3 s = mix(12.92 * c, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));

      // 细颗粒（三角分布噪声，能量与旧版均匀噪声对齐）+ 恒开 TPDF dither：
      // 颗粒设为 0 时仍保留 ±1/255 的抖动，防止大面积渐变在 8bit 屏上出色带
      float n1 = hash(gl_FragCoord.xy + uSeed);
      float n2 = hash(gl_FragCoord.xy + uSeed + vec2(19.19, 7.31));
      s += (n1 + n2 - 1.0) * max(uGrain * 0.70710678, 1.0 / 255.0);

      gl_FragColor = vec4(clamp(s, 0.0, 1.0), 1.0);
    }
  `;

  function compile(type, src) {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      console.error('shader error:', gl.getShaderInfoLog(sh));
      return null;
    }
    return sh;
  }

  function initGL() {
    gl = canvas.getContext('webgl', {
      alpha: false,
      antialias: false,
      depth: false,
      stencil: false,
      preserveDrawingBuffer: false,
      powerPreference: 'low-power',
    }) || canvas.getContext('experimental-webgl');

    if (!gl) return false;

    const vs = compile(gl.VERTEX_SHADER, VERT);
    const fs = compile(gl.FRAGMENT_SHADER, FRAG);
    // 失败时必须把 gl 清回 null，否则 draw() 会继续用半初始化的上下文，CSS 兜底也不会生效
    if (!vs || !fs) { gl = null; return false; }

    prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      console.error('link error:', gl.getProgramInfoLog(prog));
      gl = null;
      return false;
    }
    gl.useProgram(prog);

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, 'aPos');
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

    U = {
      uRes:      gl.getUniformLocation(prog, 'uRes'),
      uAspect:   gl.getUniformLocation(prog, 'uAspect'),
      uCol:      gl.getUniformLocation(prog, 'uCol[0]'),
      uPos:      gl.getUniformLocation(prog, 'uPos[0]'),
      uRad:      gl.getUniformLocation(prog, 'uRad[0]'),
      uSat:      gl.getUniformLocation(prog, 'uSat'),
      uBright:   gl.getUniformLocation(prog, 'uBright'),
      uVig:      gl.getUniformLocation(prog, 'uVig'),
      uGrain:    gl.getUniformLocation(prog, 'uGrain'),
      uSeed:     gl.getUniformLocation(prog, 'uSeed'),
    };
    return true;
  }

  function resize() {
    const w = Math.max(1, window.innerWidth);
    const h = Math.max(1, window.innerHeight);
    aspect = w / h;

    if (gl) {
      // 渐变是低频的，没必要按原生分辨率渲染：最长边压到 1600，省一多半 GPU
      const scale = Math.min(1, 1600 / Math.max(w, h));
      const cw = Math.max(2, Math.round(w * scale));
      const ch = Math.max(2, Math.round(h * scale));
      if (canvas.width !== cw || canvas.height !== ch) {
        canvas.width = cw;
        canvas.height = ch;
        gl.viewport(0, 0, cw, ch);
      }
    }
  }

  /* ---- 每帧渲染 ---- */
  const colBuf = new Float32Array(15);
  const cssPal = new Float32Array(15);
  const posBuf = new Float32Array(10);
  const radBuf = new Float32Array(5);
  let grainTick = 0;

  function draw(ts) {
    const dt = Math.min(0.1, Math.max(0, (ts - lastTs) / 1000 || 0));
    lastTs = ts;

    // ---- 时间 ----
    const nowMs = Date.now();
    // 手动 → 自动：重新对齐系统时钟
    if (state.timemode !== lastTimemode) {
      if (state.timemode === 'auto') {
        anchorHour = wallClockHour();
        anchorWallMs = nowMs;
      }
      lastTimemode = state.timemode;
    }
    // 倍率变了：从当前展开到的时刻接着走，保持连续
    if (state.speed !== lastSpeed) {
      if (state.timemode === 'auto') anchorHour = autoHour(nowMs);
      anchorWallMs = nowMs;
      lastSpeed = state.speed;
    }

    const target = state.timemode === 'manual' ? state.manualhour : autoHour(nowMs);
    let delta = ((target - shownHour + 36) % 24) - 12;
    shownHour = wrap24(shownHour + delta * (1 - Math.exp(-dt * 3.5)));
    lastDelta = Math.abs(delta);

    // ---- 漂移 ----
    const driftFactor = state.drift / 40;
    driftTime += dt * driftFactor;

    if (!gl || !U) {
      // CSS 兜底：由 setInterval 低频驱动
      const p = paletteAt(shownHour, cssPal);
      const css = (i) => `rgb(${srgbByte(p[i * 3])},${srgbByte(p[i * 3 + 1])},${srgbByte(p[i * 3 + 2])})`;
      body.style.background = `linear-gradient(160deg, ${css(3)} 0%, ${css(2)} 42%, ${css(0)} 100%)`;
      return;
    }

    // ---- 色板 ----
    paletteAt(shownHour, colBuf);

    // ---- 色光团位置 ----
    // 竖屏时着色器已把设计空间转置，JS 侧不再缩放（sx = 1）
    const sx = aspect < 1 ? 1 : aspect / (16 / 9);
    const soft = state.softness / 100;
    for (let i = 0; i < BLOBS.length; i++) {
      const b = BLOBS[i];
      const x = (b.x + b.ax * Math.sin((driftTime * TAU) / b.tx + b.px)) * sx;
      const y = b.y + b.ay * Math.cos((driftTime * TAU) / b.ty + b.py);
      posBuf[i * 2] = x;
      posBuf[i * 2 + 1] = y;
      const breathe = 1 + 0.06 * Math.sin((driftTime * TAU) / (b.tx * 1.7) + b.px * 2.0);
      radBuf[i] = b.r * soft * breathe * Math.sqrt(sx) * FALLOFF_FOLD;
    }

    // ---- uniforms ----
    gl.uniform2f(U.uRes, canvas.width, canvas.height);
    gl.uniform1f(U.uAspect, aspect);
    gl.uniform3fv(U.uCol, colBuf);
    gl.uniform2fv(U.uPos, posBuf);
    gl.uniform1fv(U.uRad, radBuf);
    gl.uniform1f(U.uSat, state.saturation / 100);
    gl.uniform1f(U.uBright, state.brightness / 100);
    gl.uniform1f(U.uVig, (state.vignette / 100) * 0.55);
    gl.uniform1f(U.uGrain, (state.grain / 100) * 0.25);

    // 颗粒每 2 帧换一次种子：与帧率无关的均匀节拍（12fps 下 6Hz）；
    // 取模防止长时间运行后种子数值过大、float32 精度退化；
    // 关闭动态颗粒或颗粒强度为 0 时固定种子，保持静止抖动并允许降帧省电。
    if (state.grainmotion && state.grain > 0) {
      const seedIdx = Math.floor(grainTick / 2) % 240;
      grainTick++;
      gl.uniform1f(U.uSeed, seedIdx * 17.13);
    } else {
      gl.uniform1f(U.uSeed, 0.0);
    }

    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  // 画面变化是分钟级的，只有颗粒每秒变 6 次，12fps 足够；WE 的 FPS 限制更小时跟随它
  const MAX_FPS = 12;
  let weFps = 0;
  let lastDraw = 0;
  let lastDelta = 1;
  let rafId = 0;
  let cssTimer = 0;
  let contextLost = false;
  let wakeAtNext = false;

  function wakeRender() {
    wakeAtNext = true;
    lastDraw = 0;
  }

  function frameIntervalMs() {
    const isStatic = (!state.grainmotion || state.grain <= 0) && state.drift <= 0 && lastDelta < 0.0005;
    if (isStatic && !wakeAtNext) return 1000;
    const cap = weFps > 0 ? Math.min(weFps, MAX_FPS) : MAX_FPS;
    return 1000 / Math.max(1, cap);
  }

  function loop(ts) {
    rafId = requestAnimationFrame(loop);
    if (contextLost) return;
    if (!wakeAtNext && ts - lastDraw < frameIntervalMs() - 0.5) return;
    wakeAtNext = false;
    lastDraw = ts;
    draw(ts);
  }

  function startLoop() {
    if (paused || document.hidden || contextLost) return;
    if (!gl || !U) {
      if (cssTimer) return;
      draw(performance.now());
      cssTimer = setInterval(() => draw(performance.now()), 1000);
      return;
    }
    if (rafId) return;
    lastTs = performance.now();
    lastDraw = 0;
    rafId = requestAnimationFrame(loop);
  }

  function stopLoop() {
    if (rafId) cancelAnimationFrame(rafId);
    rafId = 0;
    if (cssTimer) clearInterval(cssTimer);
    cssTimer = 0;
  }

  /* ------------------------------------------------------------------ *
   *  6. 开发面板（只在浏览器里生效；WE 一接管就藏起来）
   * ------------------------------------------------------------------ */
  const panel = document.getElementById('panel');
  const rowsEl = document.getElementById('rows');
  const chipsEl = document.getElementById('chips');
  const inputs = {};
  let weMode = false;
  let wePropsSnapped = false;

  function buildPanel() {
    if (!panel) return;
    // 读数条
    for (const c of CONTROLS) {
      const row = document.createElement('label');
      row.className = 'row';
      const name = document.createElement('span');
      name.textContent = c.label;
      const input = document.createElement('input');
      input.type = 'range';
      input.min = c.min; input.max = c.max; input.step = c.step;
      input.value = state[c.key];
      const out = document.createElement('output');
      out.textContent = c.fmt(state[c.key]);
      input.addEventListener('input', () => {
        if (c.key === 'manualhour') state.timemode = 'manual';
        state[c.key] = Number(input.value);
        out.textContent = c.fmt(state[c.key]);
        syncChips();
        wakeRender();
      });
      inputs[c.key] = { input, out };
      row.append(name, input, out);
      rowsEl.appendChild(row);
    }
    // 动态颗粒开关
    const gmRow = document.createElement('label');
    gmRow.className = 'row-toggle';
    const gmName = document.createElement('span');
    gmName.textContent = '动态颗粒';
    const gmInput = document.createElement('input');
    gmInput.type = 'checkbox';
    gmInput.checked = !!state.grainmotion;
    gmInput.addEventListener('change', () => {
      state.grainmotion = gmInput.checked;
      wakeRender();
    });
    inputs.grainmotion = { input: gmInput };
    gmRow.append(gmName, gmInput);
    rowsEl.appendChild(gmRow);
    // 时段快捷
    for (const chip of CHIPS) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = chip.label;
      b.addEventListener('click', () => {
        if (chip.mode === 'auto') {
          state.timemode = 'auto'; // 渲染循环会检测到模式变化并重新锚定系统时钟
        } else {
          state.timemode = 'manual';
          state.manualhour = chip.hour;
        }
        syncPanel();
        syncChips();
        wakeRender();
      });
      chip._el = b;
      chipsEl.appendChild(b);
    }
    document.getElementById('panel-hide').addEventListener('click', () => body.classList.add('hide-panel'));
    window.addEventListener('keydown', (e) => {
      if (weMode) return;
      if (e.key === 'h' || e.key === 'H') body.classList.toggle('hide-panel');
    });
  }

  function syncPanel() {
    for (const c of CONTROLS) {
      const el = inputs[c.key];
      if (!el) continue;
      el.input.value = state[c.key];
      el.out.textContent = c.fmt(state[c.key]);
    }
    if (inputs.grainmotion) {
      inputs.grainmotion.input.checked = !!state.grainmotion;
    }
  }

  function syncChips() {
    for (const chip of CHIPS) {
      if (!chip._el) continue;
      const active = chip.mode === 'auto'
        ? state.timemode === 'auto'
        : state.timemode === 'manual' && Math.abs(wrap24(state.manualhour - chip.hour + 12) - 12) < 0.05;
      chip._el.style.background = active ? 'rgba(255,255,255,0.18)' : '';
    }
  }

  /* ---- Wallpaper Engine 属性回调 ---- */
  function applyProp(key, raw) {
    if (key === 'timemode') {
      const v = String(raw);
      if (v === 'auto' || v === 'manual') state.timemode = v;
      return;
    }
    if (key === 'grainmotion') {
      if (typeof raw === 'boolean') state.grainmotion = raw;
      else {
        const s = String(raw).toLowerCase();
        if (s === '1' || s === 'true') state.grainmotion = true;
        else if (s === '0' || s === 'false') state.grainmotion = false;
      }
      return;
    }
    const n = Number(raw);
    if (!Number.isFinite(n)) return;
    const c = CONTROLS.find((x) => x.key === key);
    if (!c) return;
    state[key] = clamp(n, c.min, c.max);
  }

  function enterWeMode() {
    if (weMode) return;
    weMode = true;
    body.classList.add('we-mode', 'hide-panel');
  }

  window.wallpaperPropertyListener = {
    applyUserProperties(props) {
      enterWeMode();
      for (const key of Object.keys(props)) {
        if (props[key] && props[key].value !== undefined) applyProp(key, props[key].value);
      }
      // WE 的用户属性是启动后异步到达的：第一次收到时若为手动模式，直接跳到目标时刻，
      // 避免每次开机都先按系统时间画几帧、再花 1~2 秒扫过整天的色板
      if (!wePropsSnapped) {
        wePropsSnapped = true;
        if (state.timemode === 'manual') shownHour = state.manualhour;
      }
      syncPanel();
      syncChips();
      wakeRender();
    },
    applyGeneralProperties(props) {
      enterWeMode();
      // WE 下发用户的全局限帧设置；比我们的上限更小时跟随它
      const fps = props && Number(props.fps);
      if (fps > 0) weFps = fps;
    },
    setPaused(isPaused) {
      paused = !!isPaused;
      if (paused) stopLoop();
      else startLoop();
    },
  };

  /* ---- URL 参数（便于截图/预览：?t=6.6&panel=0&grain=40&grainmotion=0） ---- */
  function readQuery() {
    const q = new URLSearchParams(location.search);
    for (const c of CONTROLS) {
      if (q.has(c.key)) applyProp(c.key, q.get(c.key));
    }
    if (q.has('grainmotion')) applyProp('grainmotion', q.get('grainmotion'));
    if (q.has('t')) {
      const tVal = Number(q.get('t'));
      if (Number.isFinite(tVal)) {
        state.timemode = 'manual';
        state.manualhour = wrap24(tVal);
      }
    }
    if (q.has('timemode')) applyProp('timemode', q.get('timemode'));
    if (q.get('panel') === '0' && panel) panel.style.display = 'none';
    if (q.get('still') === '1') stillMode = true;
  }

  /* ------------------------------------------------------------------ *
   *  7. 启动
   * ------------------------------------------------------------------ */
  function boot() {
    readQuery();
    buildPanel();
    syncPanel();
    syncChips();

    const qPanelHidden = new URLSearchParams(location.search).get('panel') === '0';
    if (!weMode && !qPanelHidden && !stillMode) {
      setTimeout(() => {
        if (!weMode) body.classList.remove('hide-panel');
      }, 250);
    }

    canvas.addEventListener('webglcontextlost', (e) => {
      e.preventDefault();
      contextLost = true;
      stopLoop();
    });
    canvas.addEventListener('webglcontextrestored', () => {
      contextLost = false;
      if (initGL()) {
        resize();
        wakeRender();
        startLoop();
      }
    });

    if (initGL()) {
      resize();
      window.addEventListener('resize', resize);
    } else {
      body.classList.add('no-webgl');
      canvas.style.display = 'none';
    }

    // 以当前系统时钟重新锚定（readQuery 可能已把模式改成手动）
    anchorHour = wallClockHour();
    anchorWallMs = Date.now();
    lastSpeed = state.speed;
    lastTimemode = state.timemode;
    shownHour = state.timemode === 'manual' ? state.manualhour : anchorHour;

    if (stillMode) {
      // ?still=1：画一帧后停止，不常驻循环 —— 供无头截图 / 生成预览图使用
      const frame = () => { lastTs = performance.now(); draw(lastTs); };
      frame();
      let left = 3; // 再补几帧，确保合成器拿到画面（无头截图依赖）
      const again = () => { frame(); if (--left > 0) requestAnimationFrame(again); };
      requestAnimationFrame(again);
      return;
    }

    // 页面不可见时停掉循环，回来再续上
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) stopLoop();
      else startLoop();
    });
    startLoop();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
