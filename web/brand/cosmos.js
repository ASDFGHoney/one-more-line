/*!
 * One More Line · cosmos.js
 * 맥 속에 숨겨진 우주: 떠 있던 먼지가 별 하나로 모여드는 오프닝 로딩.
 * Canvas 2D, 외부 의존성 없음, 네트워크 없음.
 *
 *   const c = OneMoreLineCosmos.mount(element, { mode: 'first-run' | 'open' });
 *   c.addSource({ id, label, role });      // 먼지 무리 하나가 떠오른다
 *   c.resolveSource(id, { big, sub });     // 그 무리가 별에 감겨 붙고 숫자가 뜬다
 *   c.skipSource(id, { sub });             // 찾지 못한 출처: 무리가 흩어진다
 *   c.setStatus(text);                     // 수평선 아래 한 줄 상태 글
 *   c.finish({ status, exit });            // 별이 가장 밝아진다 → Promise
 *   c.setAction({ label, onClick });       // 다 찾은 뒤 다음으로 넘어가는 단추
 *   c.exit();                              // 장면을 걷어 낸다 → Promise
 *   c.destroy();
 *
 * 옵션: { mode, status, brand, seed, dprMax, reducedMotion, hud: 'full'|'brand'|false, grain: false,
 *         manual: true }  manual이면 스스로 돌지 않고 c.advance(dt)로 한 프레임씩 넘긴다(녹화용).
 */
(function (root) {
  'use strict';

  var TAU = Math.PI * 2;
  var STYLE_ID = 'omlc-style';

  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
  function easeOutCubic(t) { t = 1 - t; return 1 - t * t * t; }
  function easeOutExpo(t) { return t >= 1 ? 1 : 1 - Math.pow(2, -10 * t); }
  function mulberry(seed) {
    var s = seed >>> 0;
    return function () {
      s = (s + 0x6D2B79F5) | 0;
      var t = Math.imul(s ^ (s >>> 15), 1 | s);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function gauss(r) { return (r() + r() + r() + r() - 2) * 0.866; }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  // 먼지 색 세 가지: 흰빛, 얼음빛, 강철빛. 네온·무지개는 쓰지 않는다.
  var COLORS = ['236,242,255', '172,196,242', '124,146,190'];
  var LEVELS = 6;
  var NBUCKET = COLORS.length * LEVELS;
  var FILL = [];
  (function () {
    for (var c = 0; c < COLORS.length; c++)
      for (var l = 0; l < LEVELS; l++)
        FILL.push('rgba(' + COLORS[c] + ',' + ((l + 0.7) / LEVELS).toFixed(3) + ')');
  })();

  // 무리마다 다른 기울기의 궤도. 모두 같은 방향으로 돈다.
  var ORBITS = [
    { R: 0.300, c: 0.34, phi: -0.38, th: 2.55 },
    { R: 0.215, c: 0.44, phi: 0.24, th: 5.35 },
    { R: 0.385, c: 0.27, phi: -0.15, th: 0.55 },
    { R: 0.255, c: 0.52, phi: -0.66, th: 4.05 },
    { R: 0.340, c: 0.31, phi: 0.36, th: 1.45 },
    { R: 0.185, c: 0.38, phi: -0.04, th: 3.35 },
    { R: 0.420, c: 0.22, phi: 0.10, th: 5.95 }
  ];

  var CSS = [
    '.omlc{position:absolute;inset:0;overflow:hidden;isolation:isolate;contain:strict;',
    'background:radial-gradient(120% 85% at 50% 28%,#080d1a 0%,#04060d 44%,#010206 100%);',
    'color:#e9eefb;font-family:var(--oml-font-sans,"IBM Plex Sans KR",-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard",system-ui,sans-serif);',
    '-webkit-font-smoothing:antialiased;opacity:1;transition:opacity .5s cubic-bezier(.4,0,.2,1)}',
    '.omlc.is-fixed{position:fixed;z-index:2147483000}',
    '.omlc.is-exit{opacity:0;pointer-events:none}',
    '.omlc[data-mode="open"]{transition-duration:.42s}',
    '.omlc canvas{position:absolute;inset:0;width:100%;height:100%;display:block}',
    '.omlc-grain{position:absolute;inset:0;pointer-events:none;opacity:.05;background-size:128px 128px}',
    '.omlc-vig{position:absolute;inset:0;pointer-events:none;background:radial-gradient(130% 100% at 50% 40%,transparent 55%,rgba(0,0,0,.55) 100%)}',
    '.omlc-brand{position:absolute;display:flex;align-items:center;gap:10px;white-space:nowrap;',
    'font-family:var(--oml-font-display,"Instrument Serif","Noto Serif KR","Nanum Myeongjo",Georgia,serif);',
    'font-weight:600;letter-spacing:-.01em;color:#f3f6ff;opacity:0;transition:opacity 1.2s ease .15s}',
    '.omlc.is-on .omlc-brand{opacity:1}',
    '.omlc-brand svg{width:16px;height:16px;flex:none}',
    '.omlc[data-mode="first-run"] .omlc-brand{top:26px;left:30px;font-size:19px}',
    '.omlc[data-mode="open"] .omlc-brand{left:0;right:0;top:calc(var(--omlc-hy) + 40px);justify-content:center;font-size:28px;letter-spacing:-.015em;transition-duration:.7s}',
    '.omlc[data-mode="open"] .omlc-brand svg{display:none}',
    '.omlc-status{position:absolute;left:24px;right:24px;text-align:center;font-size:13.5px;line-height:1.5;letter-spacing:0;color:#9aa7c2;',
    'opacity:0;transition:opacity .35s ease}',
    '.omlc.is-on .omlc-status{opacity:1}',
    '.omlc.is-on .omlc-status.is-swap{opacity:0}',
    '.omlc[data-mode="first-run"] .omlc-status{top:calc(var(--omlc-hy) + 30px)}',
    '.omlc[data-mode="open"] .omlc-status{top:calc(var(--omlc-hy) + 88px);transition-delay:.25s}',
    '.omlc.is-done .omlc-status{color:#dfe7fb}',
    '.omlc-sources{position:absolute;left:28px;right:28px;top:calc(var(--omlc-hy) + 72px);display:flex;flex-wrap:wrap;justify-content:center;gap:14px 36px}',
    '.omlc-src{position:relative;width:min(196px,calc((100% - (var(--omlc-n,4) - 1)*36px)/var(--omlc-n,4)));min-width:0;padding-top:13px;text-align:left;opacity:0;transform:translateY(10px);',
    'transition:opacity .7s ease,transform .9s cubic-bezier(.2,.7,.1,1)}',
    '.omlc-src.is-in{opacity:1;transform:none}',
    '.omlc-rule{position:absolute;left:0;top:0;height:1px;width:100%;transform-origin:left center;transform:scaleX(.14);',
    'background:linear-gradient(90deg,rgba(214,228,255,.95),rgba(214,228,255,.16));transition:transform 1.1s cubic-bezier(.2,.7,.1,1),opacity .6s ease;opacity:.55}',
    '.omlc-src[data-state="pending"] .omlc-rule{animation:omlc-seek 1.8s ease-in-out infinite}',
    '.omlc-src[data-state="found"] .omlc-rule{transform:scaleX(1);opacity:1}',
    '.omlc-src[data-state="none"] .omlc-rule{transform:scaleX(.14);opacity:.25}',
    '@keyframes omlc-seek{0%,100%{transform:scaleX(.10);opacity:.35}50%{transform:scaleX(.34);opacity:.8}}',
    '.omlc-role{display:block;font-size:11.5px;letter-spacing:0;color:#8fb0ee;font-weight:500}',
    '.omlc-label{display:block;margin-top:3px;font-size:13px;color:#b9c4dc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.omlc-role{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.omlc-big{display:block;margin-top:8px;min-height:34px;font-size:24px;line-height:34px;font-weight:600;letter-spacing:-.015em;color:#f6f8ff;',
    'font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:0;transition:opacity .5s ease;text-shadow:0 0 22px rgba(150,185,255,.35)}',
    '.omlc-src[data-state="found"] .omlc-big,.omlc-src[data-state="none"] .omlc-big{opacity:1}',
    '.omlc-src[data-state="none"] .omlc-big{color:#6f7b95;text-shadow:none}',
    '.omlc-sub{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;margin-top:4px;min-height:17px;font-size:11.5px;line-height:1.45;color:#8793ad;font-variant-numeric:tabular-nums;opacity:0;transition:opacity .6s ease .35s}',
    '.omlc-src[data-state="found"] .omlc-sub,.omlc-src[data-state="none"] .omlc-sub{opacity:1}',
    '.omlc.is-tight .omlc-sources{top:calc(var(--omlc-hy) + 50px);left:20px;right:20px;gap:10px 16px}',
    '.omlc.is-tight .omlc-status{top:calc(var(--omlc-hy) + 17px);font-size:13px}',
    '.omlc.is-tight .omlc-src{width:min(170px,calc((100% - (var(--omlc-n,4) - 1)*16px)/var(--omlc-n,4)));padding-top:10px}',
    '.omlc.is-tight .omlc-big{font-size:18px;line-height:27px;min-height:27px;margin-top:5px}',
    '.omlc.is-tight .omlc-brand{font-size:17px}',
    '.omlc.is-tight[data-mode="open"] .omlc-brand{font-size:25px;top:calc(var(--omlc-hy) + 28px)}',
    '.omlc.is-tight[data-mode="open"] .omlc-status{top:calc(var(--omlc-hy) + 66px)}',
    '.omlc-action{position:absolute;left:0;right:0;bottom:20px;display:flex;justify-content:center;opacity:0;transform:translateY(8px);pointer-events:none;',
    'transition:opacity .6s ease,transform .8s cubic-bezier(.2,.7,.1,1)}',
    '.omlc-action.is-in{opacity:1;transform:none;pointer-events:auto}',
    '.omlc-action button{min-height:42px;padding:0 26px;border:0;border-radius:8px;background:#a9c4ff;color:#060a14;font:inherit;font-size:15px;font-weight:600;letter-spacing:.01em;cursor:pointer;',
    'box-shadow:0 0 0 1px rgba(214,228,255,.5),0 0 34px rgba(120,160,255,.28);transition:box-shadow .2s ease,background .2s ease}',
    '.omlc-action button:hover{background:#d6e4ff;box-shadow:0 0 0 1px rgba(214,228,255,.8),0 0 48px rgba(120,160,255,.45)}',
    '.omlc-action button:focus-visible{outline:2px solid #d6e4ff;outline-offset:3px}',
    '.omlc.has-action .omlc-sources{top:calc(var(--omlc-hy) + 60px)}',
    '.omlc.has-action .omlc-status{top:calc(var(--omlc-hy) + 22px)}',
    '.omlc.is-tight .omlc-action{left:auto;right:24px;top:18px;bottom:auto}',
    '.omlc.is-tight .omlc-action button{min-height:36px;padding:0 18px;font-size:14px}',
    '.omlc[data-hud="none"] .omlc-brand,.omlc[data-hud="none"] .omlc-status,.omlc[data-hud="none"] .omlc-sources,',
    '.omlc[data-hud="brand"] .omlc-status,.omlc[data-hud="brand"] .omlc-sources{display:none}',
    '.omlc[data-hud="brand"] .omlc-brand{left:0;right:0;top:calc(var(--omlc-hy) + 44px);justify-content:center;font-size:30px;letter-spacing:-.015em}',
    '.omlc[data-hud="brand"] .omlc-brand svg{display:none}',
    '.omlc[data-grain="off"] .omlc-grain{display:none}',
    '.omlc.is-manual,.omlc.is-manual *{transition:none!important;animation:none!important}',
    '@media (prefers-reduced-motion:reduce){.omlc,.omlc *{animation:none!important;transition-duration:.2s!important;transition-delay:0s!important}.omlc-src{transform:none}}'
  ].join('');

  function injectStyle() {
    if (document.getElementById(STYLE_ID)) return;
    var s = document.createElement('style');
    s.id = STYLE_ID;
    s.textContent = CSS;
    document.head.appendChild(s);
  }

  var grainURL = null;
  function grain() {
    if (grainURL) return grainURL;
    var c = document.createElement('canvas');
    c.width = c.height = 128;
    var x = c.getContext('2d');
    var d = x.createImageData(128, 128);
    var r = mulberry(7);
    for (var i = 0; i < d.data.length; i += 4) {
      var v = (r() * 255) | 0;
      d.data[i] = d.data[i + 1] = d.data[i + 2] = v;
      d.data[i + 3] = 255;
    }
    x.putImageData(d, 0, 0);
    grainURL = c.toDataURL('image/png');
    return grainURL;
  }

  var spriteCache = null;
  function sprite() {
    if (spriteCache) return spriteCache;
    var c = document.createElement('canvas');
    c.width = c.height = 64;
    var x = c.getContext('2d');
    var g = x.createRadialGradient(32, 32, 0, 32, 32, 32);
    g.addColorStop(0, 'rgba(240,246,255,1)');
    g.addColorStop(0.18, 'rgba(214,228,255,.75)');
    g.addColorStop(0.5, 'rgba(160,190,245,.18)');
    g.addColorStop(1, 'rgba(160,190,245,0)');
    x.fillStyle = g;
    x.fillRect(0, 0, 64, 64);
    spriteCache = c;
    return c;
  }

  var GLYPH = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#eaf1ff" d="M12 1c.7 6.2 4.8 10.3 11 11-6.2.7-10.3 4.8-11 11-.7-6.200-4.800-10.300-11-11 6.200-.7 10.300-4.800 11-11z"/></svg>';

  // ───────────────────────────────────────── 먼지 무리
  function Swarm(index, n, rand, quick) {
    var o = ORBITS[index % ORBITS.length];
    var lap = Math.floor(index / ORBITS.length);
    this.R = o.R * (1 + lap * 0.07) * (quick ? 0.82 : 1);
    this.c = o.c;
    this.s = Math.sqrt(1 - o.c * o.c);
    this.cosP = Math.cos(o.phi + lap * 0.2);
    this.sinP = Math.sin(o.phi + lap * 0.2);
    this.n = n;
    this.state = 'pending';       // pending → infall → done | fade
    this.t0 = 0;                  // 떠오르기 시작한 때
    this.tR = -1;                 // 별로 끌리기 시작한 때
    this.speed = quick ? 2.5 : 1.25;
    this.spread = quick ? 0.3 : 1.15;
    this.emergeDur = quick ? 0.3 : 1.7;
    this.lift = quick ? 0 : 1;
    this.wind = quick ? 0.75 : 1;
    this.absorbed = 0;
    this.fade = 1;
    this.shown = false;           // 숫자를 이미 띄웠는지
    this.rr = new Float32Array(n);
    this.th = new Float32Array(n);
    this.hh = new Float32Array(n);
    this.sz = new Float32Array(n);
    this.al = new Float32Array(n);
    this.dl = new Float32Array(n);
    this.bo = new Float32Array(n);
    this.px = new Float32Array(n);
    this.py = new Float32Array(n);
    this.col = new Uint8Array(n);
    this.dead = new Uint8Array(n);
    var arc = quick ? 2.2 : 0.62;
    for (var i = 0; i < n; i++) {
      var g = gauss(rand);
      var core = rand() < 0.72;   // 촘촘한 띠와 그 둘레의 성긴 먼지
      this.rr[i] = this.R * (1 + gauss(rand) * (core ? 0.045 : 0.16));
      var ua = rand();
      // 평소 실행: 이미 고리를 이룬 먼지가 한 바퀴 감기며 들어온다
      this.th[i] = quick ? o.th + ua * TAU : o.th + g * arc;
      this.hh[i] = gauss(rand) * (core ? 0.006 : 0.022);
      var big = rand();
      this.sz[i] = big > 0.985 ? 3.2 + rand() * 3.5 : big > 0.9 ? 1.6 + rand() * 0.9 : 0.7 + rand() * 0.7;
      this.al[i] = (core ? 0.5 : 0.3) + rand() * 0.5;
      // 앞머리부터 풀려 들어가도록 각도 순서로 늦춘다
      this.dl[i] = (quick ? 1 - ua : clamp(0.5 - g / 1.6, 0, 1)) * 0.75 + rand() * 0.25;
      this.bo[i] = rand();
      var cr = rand();
      this.col[i] = cr < 0.3 ? 0 : cr < 0.72 ? 1 : 2;
      this.px[i] = NaN;
    }
    // 길게 꼬리를 남기는 길잡이 먼지
    this.NT = quick ? 5 : 7;
    this.HL = 110;
    this.hist = new Float32Array(this.NT * this.HL * 2);
    this.hn = 0;
    this.tick = 0;
    for (var k = 0; k < this.NT; k++) {
      var f = this.NT === 1 ? 0 : k / (this.NT - 1) - 0.5;
      this.rr[k] = this.R * (1 + f * 0.2);
      this.th[k] = quick ? o.th + (k / this.NT) * TAU : o.th + f * 0.5;
      this.hh[k] = 0;
      this.sz[k] = 2.1;
      this.al[k] = 0.95;
      this.col[k] = 0;
      this.dl[k] = quick ? 1 - k / this.NT : 0.1 + (k / this.NT) * 0.8;
    }
  }

  // ───────────────────────────────────────── 장면
  function Cosmos(host, opts) {
    opts = opts || {};
    this.host = host;
    this.mode = opts.mode === 'open' ? 'open' : 'first-run';
    this.opts = opts;
    this.rand = mulberry(opts.seed || 20261210);
    var mq = root.matchMedia ? root.matchMedia('(prefers-reduced-motion: reduce)') : null;
    this.reduced = opts.reducedMotion === true || (opts.reducedMotion !== false && !!(mq && mq.matches));
    this.manual = !!opts.manual;            // 바깥에서 advance(dt)로 한 프레임씩 넘긴다 (녹화용)
    if (this.manual) this.reduced = false;
    this.hud = opts.hud === false ? 'none' : (opts.hud || 'full');   // 'full' | 'brand' | 'none'
    this.dprMax = opts.dprMax || 2;
    this.quality = 1;
    this.t = 0;
    this.last = 0;
    this.raf = 0;
    this.alive = true;
    this.energy = this.mode === 'open' ? 0.16 : 0.1;
    this.flash = 0;
    this.finishReq = false;
    this.finished = false;
    this.tFinishReq = 0;
    this.tClimax = -1;
    this.exitOnFinish = false;
    this.settled = false;
    this.swarms = [];
    this.byId = {};
    this.glints = [];
    this.counters = [];
    this.timers = [];
    this.slow = 0;
    this.frames = 0;
    this.wall0 = performance.now();
    this.wall = 0;

    injectStyle();
    this.build();
    this.seedAmbient();
    this.resize();
    this.bind();

    var self = this;
    this.donePromise = new Promise(function (res) { self.doneResolve = res; });
    this.later(function () { self.rootEl.classList.add('is-on'); }, 30);

    if (this.mode === 'open' && !this.manual) this.playOpen();
    if (this.manual) { this.rootEl.classList.add('is-on', 'is-manual'); this.draw(0, false); }
    else if (this.reduced) this.renderStatic();
    else this.start();
  }

  Cosmos.prototype.later = function (fn, ms) {
    var self = this;
    var id = setTimeout(function () { if (self.alive) fn(); }, ms);
    this.timers.push(id);
    return id;
  };

  Cosmos.prototype.build = function () {
    var host = this.host;
    var r = el('div', 'omlc');
    r.setAttribute('data-mode', this.mode);
    r.setAttribute('data-hud', this.hud);
    if (this.opts.grain === false) r.setAttribute('data-grain', 'off');
    r.setAttribute('role', 'status');
    r.setAttribute('aria-live', 'polite');
    if (host === document.body || host === document.documentElement) {
      r.classList.add('is-fixed');
      host = this.host = document.body;
    } else if (getComputedStyle(host).position === 'static') {
      this.restorePos = host.style.position;
      host.style.position = 'relative';
      this.patchedPos = true;
    }
    this.canvas = document.createElement('canvas');
    this.canvas.setAttribute('aria-hidden', 'true');
    this.ctx = this.canvas.getContext('2d');
    var g = el('div', 'omlc-grain');
    g.style.backgroundImage = 'url(' + grain() + ')';
    this.brandEl = el('div', 'omlc-brand');
    this.brandEl.innerHTML = GLYPH;
    this.brandEl.appendChild(el('span', '', this.opts.brand || 'One More Line'));
    var defStatus = this.mode === 'open'
      ? '쌓이는 줄도 몰랐던 기록에서, 이력서에 한 줄 더.'
      : '이 맥에 쌓여 있던 기록을 찾는 중입니다';
    this.statusEl = el('div', 'omlc-status', this.opts.status != null ? this.opts.status : defStatus);
    this.sourcesEl = el('div', 'omlc-sources');
    r.appendChild(this.canvas);
    r.appendChild(el('div', 'omlc-vig'));
    r.appendChild(g);
    r.appendChild(this.brandEl);
    r.appendChild(this.statusEl);
    r.appendChild(this.sourcesEl);
    host.appendChild(r);
    this.rootEl = r;
  };

  Cosmos.prototype.bind = function () {
    var self = this;
    this.onVis = function () {
      if (document.hidden) self.stop();
      else if (!self.reduced) self.start();
    };
    document.addEventListener('visibilitychange', this.onVis);
    this.onResize = function () {
      self.resize();
      if (self.manual) self.draw(0, false);
      else if (self.reduced || !self.raf) self.renderStatic();
    };
    if (root.ResizeObserver) {
      this.ro = new ResizeObserver(this.onResize);
      this.ro.observe(this.rootEl);
    } else {
      root.addEventListener('resize', this.onResize);
    }
  };

  Cosmos.prototype.resize = function () {
    var w = this.rootEl.clientWidth || 1;
    var h = this.rootEl.clientHeight || 1;
    var dpr = Math.min(root.devicePixelRatio || 1, this.dprMax) * this.quality;
    // 아주 큰 화면에서는 그리는 픽셀 수를 묶어 60fps를 지킨다
    var cap = Math.sqrt(6.5e6 / (w * h * dpr * dpr));
    if (cap < 1) dpr *= cap;
    dpr = Math.max(1, dpr);
    this.W = w; this.H = h; this.dpr = dpr;
    var cw = Math.round(w * dpr), ch = Math.round(h * dpr);
    if (this.canvas.width !== cw || this.canvas.height !== ch) {
      this.canvas.width = cw;
      this.canvas.height = ch;
    }
    var first = this.mode === 'first-run';
    this.U = Math.min(w, h * 1.5);
    this.sx = w * 0.5;
    this.sy = h * (first ? 0.305 : 0.36);
    this.hy = Math.round(h * (first ? 0.655 : 0.715));
    this.bh = Math.max(7, Math.round(this.U * 0.02));
    this.rootEl.style.setProperty('--omlc-hy', (this.hy + this.bh) + 'px');
    this.rootEl.classList.toggle('is-tight', w < 760 || h - this.hy < 270);
  };

  Cosmos.prototype.seedAmbient = function () {
    var r = this.rand;
    var n = this.na = 1500;
    this.ar = new Float32Array(n); this.ath = new Float32Array(n);
    this.asz = new Float32Array(n); this.aal = new Float32Array(n);
    this.aph = new Float32Array(n); this.afq = new Float32Array(n);
    this.acol = new Uint8Array(n); this.aw = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var depth = r();
      this.ar[i] = 0.05 + Math.sqrt(r()) * 1.3;
      this.ath[i] = r() * TAU;
      this.asz[i] = 0.6 + depth * depth * 1.5;
      this.aal[i] = 0.14 + depth * 0.5;
      this.aph[i] = r() * TAU;
      this.afq[i] = 0.3 + r() * 1.4;
      this.aw[i] = 0.004 + depth * 0.012;
      this.acol[i] = r() < 0.2 ? 0 : r() < 0.6 ? 1 : 2;
    }
    // 금속 수평선 위에 낮게 깔린 먼지
    var m = this.ng = 420;
    this.gx = new Float32Array(m); this.gy = new Float32Array(m);
    this.gs = new Float32Array(m); this.ga = new Float32Array(m);
    this.gp = new Float32Array(m); this.gv = new Float32Array(m);
    for (var j = 0; j < m; j++) {
      this.gx[j] = gauss(r) * 0.55;
      this.gy[j] = -Math.log(1 - r() * 0.98) * 0.03;
      this.gs[j] = 0.5 + r() * 1.1;
      this.ga[j] = 0.12 + r() * 0.5;
      this.gp[j] = r() * TAU;
      this.gv[j] = (r() - 0.5) * 0.004;
    }
    this.brush = [];
    for (var b = 0; b < 9; b++) this.brush.push([r(), 0.03 + r() * 0.07]);
  };

  // ───────────────────────────────────────── 바깥에서 쓰는 것
  Cosmos.prototype.addSource = function (src) {
    if (!this.alive || !src || src.id == null || this.byId[src.id]) return this;
    var quick = !!src._quick;
    var count = quick ? 360 : (this.swarms.length < 4 ? 560 : 420);
    var sw = new Swarm(this.swarms.length, count, this.rand, quick);
    sw.t0 = this.t;
    sw.id = src.id;
    if (src.speed > 0) sw.speed = src.speed;          // 끌려 드는 빠르기(기본 1.25)
    if (src.spread >= 0) sw.spread = src.spread;      // 무리가 풀려 들어가는 시간차(초)
    this.swarms.push(sw);
    this.byId[src.id] = sw;
    if (!quick && this.hud === 'full') {
      var box = el('div', 'omlc-src');
      box.setAttribute('data-state', 'pending');
      box.appendChild(el('i', 'omlc-rule'));
      sw.roleEl = el('span', 'omlc-role', src.role || '\u00a0');
      sw.labelEl = el('span', 'omlc-label', src.label || '');
      box.appendChild(sw.roleEl);
      box.appendChild(sw.labelEl);
      sw.bigEl = el('strong', 'omlc-big', ' ');
      sw.subEl = el('span', 'omlc-sub', '');
      box.appendChild(sw.bigEl);
      box.appendChild(sw.subEl);
      this.sourcesEl.appendChild(box);
      this.sourcesEl.style.setProperty('--omlc-n', Math.min(6, this.sourcesEl.children.length));
      sw.box = box;
      this.later(function () { box.classList.add('is-in'); }, 40);
    }
    if (this.reduced) this.renderStatic();
    return this;
  };

  Cosmos.prototype.resolveSource = function (id, data) {
    var sw = this.byId[id];
    if (!this.alive || !sw || sw.state !== 'pending') return this;
    sw.data = data || {};
    sw.state = 'infall';
    // 막 떠오른 무리는 궤도에 한 번 자리를 잡은 뒤 끌려 든다
    sw.tR = Math.max(this.t, sw.t0 + sw.emergeDur * 0.7);
    if (this.reduced) {
      for (var i = 0; i < sw.n; i++) sw.dead[i] = 1;
      sw.absorbed = sw.n;
      sw.state = 'done';
      this.showNumbers(sw, true);
      this.renderStatic();
    }
    return this;
  };

  Cosmos.prototype.skipSource = function (id, data) {
    var sw = this.byId[id];
    if (!this.alive || !sw || sw.state !== 'pending') return this;
    sw.state = 'fade';
    if (sw.box) {
      sw.box.setAttribute('data-state', 'none');
      if (data && data.label) sw.labelEl.textContent = data.label;
      sw.bigEl.textContent = (data && data.big) || '없음';
      sw.subEl.textContent = (data && data.sub) || '';
    }
    if (this.reduced) { sw.fade = 0; this.renderStatic(); }
    return this;
  };

  Cosmos.prototype.setStatus = function (text) {
    var n = this.statusEl, self = this;
    if (!this.alive || n.textContent === text) return this;
    n.classList.add('is-swap');
    this.later(function () {
      n.textContent = text;
      n.classList.remove('is-swap');
    }, self.reduced ? 0 : 260);
    return this;
  };

  // 다 찾은 뒤 다음으로 넘어가는 단추 하나
  Cosmos.prototype.setAction = function (a) {
    if (!this.alive) return this;
    if (this.actionEl) { this.rootEl.removeChild(this.actionEl); this.actionEl = null; }
    this.rootEl.classList.toggle('has-action', !!a);
    if (!a) return this;
    var wrap = el('div', 'omlc-action');
    var b = el('button', '', a.label || '계속');
    b.type = 'button';
    if (a.onClick) b.addEventListener('click', a.onClick);
    wrap.appendChild(b);
    this.rootEl.appendChild(wrap);
    this.actionEl = wrap;
    this.later(function () { wrap.classList.add('is-in'); }, 40);
    return this;
  };

  Cosmos.prototype.finish = function (o) {
    o = o || {};
    if (!this.alive) return Promise.resolve();
    if (!this.finishReq) {
      this.finishReq = true;
      this.tFinishReq = this.t;
      this.finishStatus = o.status;
      this.exitOnFinish = o.exit != null ? !!o.exit : this.mode === 'open';
      // 화면이 가려져 프레임이 돌지 않아도 Promise는 반드시 풀린다
      if (!this.manual && !this.reduced) {
        var me = this;
        this.later(function () { if (!me.settled) { me.climax(); me.energy = 1; me.settle(); } }, this.mode === 'open' ? 2600 : 6500);
      }
      if (this.reduced) {
        var self = this;
        this.climax();
        this.energy = 1;
        this.renderStatic();
        this.later(function () { self.settle(); }, 500);
      }
    }
    return this.donePromise;
  };

  Cosmos.prototype.exit = function () {
    var self = this;
    if (!this.alive) return Promise.resolve();
    if (!this.exitPromise) {
      this.exitPromise = new Promise(function (res) {
        self.rootEl.classList.add('is-exit');
        self.later(function () { self.stop(); res(); }, self.reduced ? 220 : self.mode === 'open' ? 440 : 540);
      });
    }
    return this.exitPromise;
  };

  Cosmos.prototype.destroy = function () {
    if (!this.alive) return;
    this.alive = false;
    this.stop();
    for (var i = 0; i < this.timers.length; i++) clearTimeout(this.timers[i]);
    document.removeEventListener('visibilitychange', this.onVis);
    if (this.ro) this.ro.disconnect(); else root.removeEventListener('resize', this.onResize);
    if (this.rootEl.parentNode) this.rootEl.parentNode.removeChild(this.rootEl);
    if (this.patchedPos) this.host.style.position = this.restorePos;
    this.canvas.width = this.canvas.height = 0;   // 캔버스 메모리를 바로 놓는다
    this.swarms = []; this.byId = {}; this.counters = []; this.glints = [];
    if (this.doneResolve) this.doneResolve();
  };

  // ───────────────────────────────────────── 안쪽 흐름
  Cosmos.prototype.playOpen = function () {
    var self = this;
    var ids = ['_a', '_b', '_c'];
    ids.forEach(function (id) { self.addSource({ id: id, _quick: true }); });
    if (this.reduced) {
      ids.forEach(function (id) { self.resolveSource(id); });
      this.later(function () { self.finish(); }, 700);
      return;
    }
    [60, 230, 400].forEach(function (ms, i) {
      self.later(function () { self.resolveSource(ids[i]); }, ms);
    });
    this.finish();
  };

  Cosmos.prototype.climax = function () {
    if (this.finished) return;
    this.finished = true;
    this.tClimax = this.t;
    this.flash = 1.5;
    this.rootEl.classList.add('is-done');
    if (this.finishStatus) this.setStatus(this.finishStatus);
    for (var i = 0; i < this.swarms.length; i++) {
      var sw = this.swarms[i];
      if (sw.state === 'pending') this.skipSource(sw.id);
    }
  };

  Cosmos.prototype.settle = function () {
    if (this.settled) return;
    this.settled = true;
    var self = this;
    if (this.exitOnFinish) this.exit().then(function () { self.doneResolve(); });
    else this.doneResolve();
  };

  Cosmos.prototype.showNumbers = function (sw, instant) {
    if (sw.shown) return;
    sw.shown = true;
    if (!sw.box) return;
    var d = sw.data || {};
    if (d.role) sw.roleEl.textContent = d.role;
    if (d.label) sw.labelEl.textContent = d.label;
    sw.box.setAttribute('data-state', 'found');
    sw.subEl.textContent = d.sub || '';
    var big = d.big != null ? String(d.big) : '';
    if (instant || !/\d/.test(big)) { sw.bigEl.textContent = big || ' '; return; }
    var parts = big.split(/(\d[\d,]*)/);
    var nums = [];
    for (var i = 0; i < parts.length; i++) {
      if (/^\d/.test(parts[i]) && !(parts[i].length > 1 && parts[i][0] === '0')) {
        nums.push({ i: i, v: parseInt(parts[i].replace(/,/g, ''), 10), comma: parts[i].indexOf(',') >= 0 });
      }
    }
    this.counters.push({ node: sw.bigEl, parts: parts, nums: nums, t0: this.t, dur: 1.25 });
  };

  Cosmos.prototype.tickCounters = function () {
    for (var k = this.counters.length - 1; k >= 0; k--) {
      var c = this.counters[k];
      var p = clamp((this.t - c.t0) / c.dur, 0, 1);
      var e = easeOutExpo(p);
      var out = c.parts.slice();
      for (var j = 0; j < c.nums.length; j++) {
        var nm = c.nums[j];
        var v = Math.round(nm.v * e);
        out[nm.i] = nm.comma ? v.toLocaleString('en-US') : String(v);
      }
      c.node.textContent = out.join('');
      if (p >= 1) this.counters.splice(k, 1);
    }
  };

  // 녹화·검증용: 정해진 시간만큼 한 프레임 넘기고 그린다
  Cosmos.prototype.advance = function (dt) {
    if (!this.alive) return;
    dt = dt > 0 ? dt : 1 / 60;
    this.t += dt;
    this.step(dt);
    this.draw(dt, false);
  };

  Cosmos.prototype.start = function () {
    if (this.raf || !this.alive || this.manual || document.hidden) return;
    var self = this;
    this.last = 0;
    this.loop = this.loop || function (now) {
      self.raf = 0;
      if (!self.alive) return;
      var dt = self.last ? (now - self.last) / 1000 : 1 / 60;
      self.last = now;
      self.adapt(dt);
      if (dt > 0.066) dt = 0.066;   // 가려졌다 돌아온 뒤 튀지 않게
      self.wall = (performance.now() - self.wall0) / 1000;
      self.t += dt;
      self.step(dt);
      self.draw(dt, false);
      self.raf = requestAnimationFrame(self.loop);
    };
    this.raf = requestAnimationFrame(this.loop);
  };

  Cosmos.prototype.stop = function () {
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
  };

  // 프레임이 밀리면 해상도를 한 단계 낮춘다
  Cosmos.prototype.adapt = function (dt) {
    this.frames++;
    if (this.frames < 30) return;
    this.slow = this.slow * 0.94 + (dt > 0.021 ? 1 : 0) * 0.06;
    if (this.slow > 0.55 && this.quality > 0.5) {
      this.quality = this.quality > 0.8 ? 0.75 : 0.5;
      this.slow = 0;
      this.frames = 0;
      this.resize();
    }
  };

  Cosmos.prototype.step = function (dt) {
    var i, sw, A = 0, busy = false;
    for (i = 0; i < this.swarms.length; i++) {
      sw = this.swarms[i];
      A += sw.absorbed / sw.n;
      if (sw.state === 'infall') {
        if (!sw.shown && sw.absorbed > sw.n * 0.02) this.showNumbers(sw, false);   // 첫 먼지가 닿을 때 숫자가 뜬다
        if (sw.absorbed >= sw.n * 0.97 || this.t - sw.tR > 5 / sw.speed + sw.spread) sw.state = 'done';
        else busy = true;
      } else if (sw.state === 'fade') {
        sw.fade = Math.max(0, sw.fade - dt * 0.7);
      } else if (sw.state === 'done' && !sw.shown) {
        this.showNumbers(sw, false);
      }
    }
    var target;
    if (this.finished) target = 1;
    else if (this.mode === 'open') target = 0.18 + 0.5 * clamp(A / 3, 0, 1);
    else target = 0.1 + 0.6 * (1 - Math.exp(-0.62 * A));
    this.energy += (target - this.energy) * (1 - Math.exp(-dt * (this.finished ? 3.2 : 2.2)));
    this.flash *= Math.exp(-dt * (this.finished ? 1.5 : 5));

    if (this.finishReq && !this.finished) {
      var waited = this.t - this.tFinishReq;
      var cap = this.mode === 'open' ? 1.25 : 3.4;
      if ((!busy && (this.mode !== 'open' || this.t > 1.1)) || waited > cap) this.climax();
    }
    // 평소 실행은 기계가 바빠 프레임이 밀려도 벽시계로 2초 남짓에 끝낸다
    if (this.mode === 'open' && !this.manual && this.finishReq && this.wall > 1.2 && !this.finished) this.climax();
    if (this.finished && !this.settled) {
      var hold = this.mode === 'open' ? 0.42 : 1.9;
      if (this.t - this.tClimax > hold || (this.mode === 'open' && !this.manual && this.wall > 1.62)) this.settle();
    }
    if (this.counters.length) this.tickCounters();
  };

  // ───────────────────────────────────────── 그리기
  Cosmos.prototype.renderStatic = function () {
    if (!this.alive) return;
    this.draw(0, true);
  };

  function spike(ctx, len, wid, a) {
    var g = ctx.createLinearGradient(0, 0, len, 0);
    g.addColorStop(0, 'rgba(236,243,255,' + a.toFixed(3) + ')');
    g.addColorStop(0.22, 'rgba(190,212,255,' + (a * 0.38).toFixed(3) + ')');
    g.addColorStop(1, 'rgba(150,185,255,0)');
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(0, -wid);
    ctx.quadraticCurveTo(len * 0.22, -wid * 0.16, len, 0);
    ctx.quadraticCurveTo(len * 0.22, wid * 0.16, 0, wid);
    ctx.closePath();
    ctx.fill();
  }

  // 가운데가 뜨겁고 가장자리가 보이지 않게 사라지는 빛
  function glow(ctx, x, y, r, rgb, a) {
    var g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, 'rgba(' + rgb + ',' + a.toFixed(3) + ')');
    g.addColorStop(0.08, 'rgba(' + rgb + ',' + (a * 0.62).toFixed(3) + ')');
    g.addColorStop(0.2, 'rgba(' + rgb + ',' + (a * 0.3).toFixed(3) + ')');
    g.addColorStop(0.42, 'rgba(' + rgb + ',' + (a * 0.1).toFixed(3) + ')');
    g.addColorStop(0.7, 'rgba(' + rgb + ',' + (a * 0.022).toFixed(3) + ')');
    g.addColorStop(1, 'rgba(' + rgb + ',0)');
    ctx.fillStyle = g;
    ctx.fillRect(x - r, y - r, r * 2, r * 2);
  }

  Cosmos.prototype.draw = function (dt, still) {
    var ctx = this.ctx, W = this.W, H = this.H, U = this.U, t = this.t;
    var sx = this.sx, sy = this.sy, hy = this.hy, bh = this.bh;
    var e = this.energy, fl = this.flash;
    var i, k, b, x, y, a;
    var spr = sprite();

    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    var dots = new Array(NBUCKET), streaks = new Array(NBUCKET);
    for (b = 0; b < NBUCKET; b++) { dots[b] = null; streaks[b] = null; }
    var refl = new Path2D();
    var bigs = [];

    // 별이 가장 밝아질 때 번져 나가는 빛의 고리
    var tc = this.finished ? t - this.tClimax : -1;
    var waveR = tc >= 0 ? 0.03 + tc * 0.62 : -1;
    var waveA = tc >= 0 ? Math.exp(-tc * 1.1) : 0;

    // ── 하늘 (수평선 위만)
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, W, hy);
    ctx.clip();
    ctx.globalCompositeOperation = 'lighter';

    // 1) 끝없이 떠 있던 먼지
    var lit = 0.55 + e * 0.6;
    for (i = 0; i < this.na; i++) {
      if (!still) this.ath[i] += this.aw[i] * dt;
      var r0 = this.ar[i];
      x = sx + Math.cos(this.ath[i]) * r0 * U;
      y = sy + Math.sin(this.ath[i]) * r0 * U * 0.58;
      if (x < -4 || x > W + 4 || y < -4 || y > hy) continue;
      a = this.aal[i] * lit * (still ? 0.85 : 0.62 + 0.38 * Math.sin(t * this.afq[i] + this.aph[i]));
      if (waveR > 0) {
        var dw = (r0 - waveR) / 0.07;
        a += waveA * 0.9 * Math.exp(-dw * dw);
      }
      if (a < 0.03) continue;
      b = this.acol[i] * LEVELS + Math.min(LEVELS - 1, (a * LEVELS) | 0);
      var s0 = this.asz[i];
      (dots[b] || (dots[b] = new Path2D())).rect(x - s0 * 0.5, y - s0 * 0.5, s0, s0);
    }

    // 2) 수평선 위에 깔린 먼지
    for (i = 0; i < this.ng; i++) {
      if (!still) {
        this.gx[i] += this.gv[i] * dt;
        if (this.gx[i] > 1.2) this.gx[i] = -1.2; else if (this.gx[i] < -1.2) this.gx[i] = 1.2;
      }
      x = sx + this.gx[i] * U;
      y = hy - 1 - this.gy[i] * U * (1 + 0.25 * Math.sin(t * 0.3 + this.gp[i]));
      var nearC = Math.exp(-this.gx[i] * this.gx[i] / (0.02 + e * 0.3));
      a = this.ga[i] * (0.25 + e * 0.9) * (0.35 + 0.65 * nearC) * (still ? 0.8 : 0.6 + 0.4 * Math.sin(t * 0.9 + this.gp[i]));
      if (a < 0.03) continue;
      b = 1 * LEVELS + Math.min(LEVELS - 1, (a * LEVELS) | 0);
      (dots[b] || (dots[b] = new Path2D())).rect(x, y, this.gs[i], this.gs[i]);
    }

    // 3) 먼지 무리
    for (k = 0; k < this.swarms.length; k++) {
      var sw = this.swarms[k];
      if (sw.state === 'done' && sw.absorbed >= sw.n) continue;
      if (sw.fade <= 0) continue;
      var em = still ? 1 : clamp((t - sw.t0) / sw.emergeDur, 0, 1);
      var inf = sw.state === 'infall' || sw.state === 'done';
      var ti = inf ? t - sw.tR : -1;
      var w0 = 0.2 * Math.pow(0.3 / sw.R, 1.5);
      var R = sw.R, cI = sw.c, sI = sw.s, cP = sw.cosP, sP = sw.sinP;
      var drift = sw.state === 'fade' ? 0.12 : 0;
      var rr = sw.rr, th = sw.th, dead = sw.dead;
      var sample = false;
      if (!still && em >= 1) { sw.tick += dt; if (sw.tick >= 0.032) { sw.tick = 0; sample = true; } }   // 궤적은 화면 주사율과 무관하게 초당 약 30점
      for (i = 0; i < sw.n; i++) {
        if (dead[i]) {
          if (i < sw.NT && sample) {
            var hd = (i * sw.HL + (sw.hn % sw.HL)) * 2;
            sw.hist[hd] = 0; sw.hist[hd + 1] = 0;
          }
          continue;
        }
        var r = rr[i], heat = 0;
        if (!still) {
          var w = w0;
          if (ti > 0) {
            var age = ti - sw.dl[i] * sw.spread;
            if (age > 0) {
              var ramp = Math.min(1, age * sw.speed / 1.2);
              ramp = ramp * ramp * (3 - 2 * ramp);
              r -= r * (0.1 + 1.55 * ramp) * sw.speed * dt;
              w = w0 * (1 + 8.5 * ramp * sw.wind);
            }
          }
          if (drift) r += r * drift * dt;
          var q = R / r;
          w *= q > 1 ? q * Math.pow(q, 0.12) : q * Math.sqrt(q);
          if (w > 11) w = 11;
          th[i] += w * dt;
          rr[i] = r;
          if (r < 0.0075) {
            // 별에 닿는 순간
            dead[i] = 1;
            sw.absorbed++;
            if (i < sw.NT && sample) {
              var hz0 = (i * sw.HL + (sw.hn % sw.HL)) * 2;
              sw.hist[hz0] = 0; sw.hist[hz0 + 1] = 0;
            }
            this.flash = Math.min(1.1, this.flash + 0.007);
            if (this.glints.length < 6 && (i < sw.NT || this.rand() < 0.035)) {
              var ga = th[i] + 1.2, gr = 0.006 + this.rand() * 0.012 + 0.01 * e;
              this.glints.push({ x: Math.cos(ga) * gr, y: Math.sin(ga) * gr * 0.7, t0: t, life: 0.25 + this.rand() * 0.3, s: 0.004 + this.rand() * 0.006, rot: this.rand() * 0.6 - 0.3 });
            }
            continue;
          }
        }
        heat = 1 - Math.min(1, r / R);
        var ct = Math.cos(th[i]), st = Math.sin(th[i]);
        var X = r * ct;
        var Y = r * st * cI - sw.hh[i] * (r / R);
        var depth = st * sI;                       // 앞(+)과 뒤(-)
        var ei = clamp(em * 1.7 - sw.bo[i] * 0.7, 0, 1);
        var eo = easeOutCubic(ei);
        x = sx + (X * cP - Y * sP) * U;
        y = sy + (X * sP + Y * cP) * U + (1 - eo) * sw.lift * U * (0.05 + sw.bo[i] * 0.09);
        a = sw.al[i] * eo * sw.fade * (0.74 + 0.26 * depth) * (1 + heat * 0.9);
        if (!still) a *= 0.8 + 0.2 * Math.sin(t * 2.1 + sw.bo[i] * 40);
        var size = sw.sz[i] * (1 + 0.42 * depth) * (1 - heat * 0.35);
        var ppx = sw.px[i], ppy = sw.py[i];
        sw.px[i] = x; sw.py[i] = y;

        if (i < sw.NT && sample) {
          // 길잡이 먼지의 지나온 길(별 기준 좌표)을 남긴다
          var hp = (i * sw.HL + (sw.hn % sw.HL)) * 2;
          sw.hist[hp] = (x - sx) / U;
          sw.hist[hp + 1] = (y - sy) / U;
        }
        if (y > hy + 2 || x < -20 || x > W + 20) continue;
        if (a > 1) a = 1;
        if (a < 0.03) continue;
        var lvl = Math.min(LEVELS - 1, (a * LEVELS) | 0);
        b = (heat > 0.55 ? 0 : sw.col[i]) * LEVELS + lvl;
        if (size > 2.6) {
          bigs.push(x, y, size * 2.6, a * 0.55);
        } else {
          var dp = dots[b] || (dots[b] = new Path2D());
          if (size > 1.35) { dp.moveTo(x + size * 0.5, y); dp.arc(x, y, size * 0.5, 0, TAU); }
          else dp.rect(x - size * 0.5, y - size * 0.5, size, size);
        }
        if (!still && ei >= 1 && ppx === ppx) {
          var dx = x - ppx, dy = y - ppy, d2 = dx * dx + dy * dy;
          if (d2 > 0.5 && d2 < 6400) {
            var sp = streaks[b] || (streaks[b] = new Path2D());
            sp.moveTo(x, y);
            var sm = 0.036 / (dt || 0.0167);                // 주사율이 달라도 꼬리 길이는 같게
            sp.lineTo(x - dx * sm, y - dy * sm);
          }
        }
        // 금속 면에 비친 먼지
        if (a > 0.3 && y < hy) refl.rect(x, hy + 2 + (hy - y) / hy * (bh - 5), 1, 2);
      }
      if (sample) sw.hn++;

      // 길잡이 먼지의 궤적: 가늘고 긴 호
      if (!still && sw.hn > 2) {
        var len = Math.min(sw.hn, sw.HL);
        var SEG = 5;
        ctx.lineCap = 'round';
        for (var tr = 0; tr < sw.NT; tr++) {
          var base = tr * sw.HL;
          var headDead = dead[tr];
          var trA = sw.fade * Math.min(1, em * 1.5) * (headDead ? Math.max(0, 1 - (sw.absorbed / sw.n - 0.45) * 2) : 1) * (0.16 + 0.13 * (tr % 3));
          if (trA <= 0.01) continue;
          for (var sg = 0; sg < SEG; sg++) {
            var from = Math.floor(len * sg / SEG), to = Math.min(len - 1, Math.floor(len * (sg + 1) / SEG));
            if (to <= from) continue;
            ctx.beginPath();
            for (var p = from; p <= to; p++) {
              var hi = (base + ((sw.hn - 1 - p) % sw.HL + sw.HL) % sw.HL) * 2;
              var hx = sx + sw.hist[hi] * U, hyy = sy + sw.hist[hi + 1] * U;
              if (p === from) ctx.moveTo(hx, hyy); else ctx.lineTo(hx, hyy);
            }
            var fa = trA * Math.pow(1 - sg / SEG, 1.6);
            ctx.strokeStyle = 'rgba(196,216,255,' + fa.toFixed(3) + ')';
            ctx.lineWidth = 0.95 - sg * 0.1;
            ctx.stroke();
          }
        }
      }
    }

    // 4) 모아 둔 점과 꼬리를 한 번에 칠한다
    ctx.lineWidth = 1;
    ctx.lineCap = 'round';
    for (b = 0; b < NBUCKET; b++) {
      if (dots[b]) { ctx.fillStyle = FILL[b]; ctx.fill(dots[b]); }
    }
    // 꼬리는 점보다 가늘고 옅게: 겹쳐도 하얗게 뭉치지 않는다
    ctx.lineWidth = 0.85;
    ctx.globalAlpha = 0.62;
    for (b = 0; b < NBUCKET; b++) {
      if (streaks[b]) { ctx.strokeStyle = FILL[b]; ctx.stroke(streaks[b]); }
    }
    ctx.globalAlpha = 1;
    for (i = 0; i < bigs.length; i += 4) {
      ctx.globalAlpha = Math.min(1, bigs[i + 3]);
      ctx.drawImage(spr, bigs[i] - bigs[i + 2], bigs[i + 1] - bigs[i + 2], bigs[i + 2] * 2, bigs[i + 2] * 2);
    }
    ctx.globalAlpha = 1;

    // 5) 수평선 위로 번지는 빛
    ctx.save();
    ctx.translate(sx, hy);
    ctx.scale(3.4, 0.42);
    var hz = U * (0.1 + 0.1 * e);
    var gh = ctx.createRadialGradient(0, 0, 0, 0, 0, hz);
    gh.addColorStop(0, 'rgba(150,182,245,' + (0.05 + 0.2 * e + 0.05 * fl).toFixed(3) + ')');
    gh.addColorStop(1, 'rgba(150,182,245,0)');
    ctx.fillStyle = gh;
    ctx.fillRect(-hz, -hz, hz * 2, hz);
    ctx.restore();

    // 5.5) 붙은 무리가 남긴 고리: 출처 하나에 고리 하나
    for (k = 0; k < this.swarms.length; k++) {
      var rg = this.swarms[k];
      var got = rg.absorbed / rg.n;
      if (got < 0.02 || rg.state === 'fade') continue;
      var ringR = (0.028 + rg.R * 0.36) * U * (1 + 0.06 * e);
      var ringRot = Math.atan2(rg.sinP, rg.cosP);
      ctx.strokeStyle = 'rgba(186,208,255,' + (0.11 * got * (0.6 + 0.4 * e)).toFixed(3) + ')';
      ctx.lineWidth = 0.8;
      ctx.beginPath();
      ctx.ellipse(sx, sy, ringR, ringR * rg.c, ringRot, 0, TAU);
      ctx.stroke();
      if (got > 0.5) {
        var ma = still ? rg.R * 20 : t * (0.5 + 0.12 * k) + rg.R * 20;
        var mx = Math.cos(ma) * ringR, my = Math.sin(ma) * ringR * rg.c;
        var mX = sx + mx * rg.cosP - my * rg.sinP, mY = sy + mx * rg.sinP + my * rg.cosP;
        var ms = 5 + 2 * Math.sin(ma);
        ctx.globalAlpha = Math.min(1, (got - 0.5) * 2) * (0.55 + 0.3 * Math.sin(ma));
        ctx.drawImage(spr, mX - ms, mY - ms, ms * 2, ms * 2);
        ctx.globalAlpha = 1;
      }
    }

    // 6) 별: 작고 단단한 심, 가는 빛살, 절제된 후광
    var pulse = still ? 1 : 1 + 0.03 * Math.sin(t * 1.7) + 0.018 * Math.sin(t * 4.3);
    var boost = Math.min(1.6, fl);
    glow(ctx, sx, sy, U * (0.10 + 0.26 * e + 0.05 * boost) * pulse, '104,146,246', 0.07 + 0.13 * e + 0.06 * boost);
    glow(ctx, sx, sy, U * (0.022 + 0.05 * e + 0.015 * boost) * pulse, '196,216,255', Math.min(1, 0.4 + 0.35 * e + 0.2 * boost));

    var sl = U * (0.03 + 0.24 * e + 0.08 * boost) * pulse;
    var swd = U * (0.0011 + 0.0015 * e);
    var sa = Math.min(1, 0.5 + 0.5 * e + 0.2 * boost);
    ctx.save();
    ctx.translate(sx, sy);
    for (i = 0; i < 4; i++) {
      ctx.save();
      ctx.rotate(i * Math.PI / 2);
      spike(ctx, sl * (i % 2 === 0 ? 1.35 : 0.72), swd, sa);
      ctx.restore();
    }
    ctx.rotate(Math.PI / 4 + (still ? 0 : 0.02 * Math.sin(t * 0.6)));
    for (i = 0; i < 4; i++) {
      ctx.save();
      ctx.rotate(i * Math.PI / 2);
      spike(ctx, sl * 0.26, swd * 0.7, sa * 0.42);
      ctx.restore();
    }
    ctx.restore();

    var cr = U * (0.0026 + 0.0034 * e + 0.0016 * boost);
    var g3 = ctx.createRadialGradient(sx, sy, 0, sx, sy, cr * 3);
    g3.addColorStop(0, 'rgba(255,255,255,1)');
    g3.addColorStop(0.3, 'rgba(250,252,255,.96)');
    g3.addColorStop(0.55, 'rgba(214,230,255,.45)');
    g3.addColorStop(1, 'rgba(190,214,255,0)');
    ctx.fillStyle = g3;
    ctx.beginPath();
    ctx.arc(sx, sy, cr * 3, 0, TAU);
    ctx.fill();

    // 닿는 순간의 반짝임: 작은 빛점 하나와 짧은 십자
    for (i = this.glints.length - 1; i >= 0; i--) {
      var gl = this.glints[i];
      var gp = (t - gl.t0) / gl.life;
      if (gp >= 1 || gp < 0) { this.glints.splice(i, 1); continue; }
      var gA = Math.sin(gp * Math.PI);
      var gs = gl.s * U * (0.6 + gA);
      var gx = sx + gl.x * U, gy = sy + gl.y * U;
      ctx.globalAlpha = gA * 0.9;
      ctx.drawImage(spr, gx - gs * 0.7, gy - gs * 0.7, gs * 1.4, gs * 1.4);
      ctx.globalAlpha = 1;
      ctx.save();
      ctx.translate(gx, gy);
      ctx.rotate(gl.rot);
      ctx.strokeStyle = 'rgba(240,246,255,' + (gA * 0.7).toFixed(3) + ')';
      ctx.lineWidth = 0.6;
      ctx.beginPath();
      ctx.moveTo(-gs * 1.6, 0); ctx.lineTo(gs * 1.6, 0);
      ctx.moveTo(0, -gs * 1.1); ctx.lineTo(0, gs * 1.1);
      ctx.stroke();
      ctx.restore();
    }

    // 가장 밝아지는 순간 번지는 고리
    if (waveR > 0 && waveA > 0.02) {
      ctx.strokeStyle = 'rgba(190,212,255,' + (waveA * 0.2).toFixed(3) + ')';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.ellipse(sx, sy, waveR * U, waveR * U * 0.58, 0, 0, TAU);
      ctx.stroke();
    }
    ctx.restore();   // 하늘 클립 끝

    // ── 금속 수평선
    ctx.globalCompositeOperation = 'source-over';
    var be = clamp(0.12 + e * 0.88 + fl * 0.15, 0, 1.15);
    var half = W * (0.2 + 0.42 * e);
    var gb = ctx.createLinearGradient(sx - half, 0, sx + half, 0);
    var bc = 0.1 + 0.6 * be;
    gb.addColorStop(0, 'rgba(64,78,106,.16)');
    gb.addColorStop(0.3, 'rgba(120,140,180,' + (0.16 + bc * 0.16).toFixed(3) + ')');
    gb.addColorStop(0.44, 'rgba(176,198,240,' + (bc * 0.55).toFixed(3) + ')');
    gb.addColorStop(0.5, 'rgba(226,236,255,' + bc.toFixed(3) + ')');
    gb.addColorStop(0.56, 'rgba(176,198,240,' + (bc * 0.55).toFixed(3) + ')');
    gb.addColorStop(0.7, 'rgba(120,140,180,' + (0.16 + bc * 0.16).toFixed(3) + ')');
    gb.addColorStop(1, 'rgba(64,78,106,.16)');
    ctx.fillStyle = '#04060b';
    ctx.fillRect(0, hy, W, bh);
    ctx.fillStyle = gb;
    ctx.fillRect(0, hy, W, bh);
    // 빗질한 금속의 결
    for (i = 0; i < this.brush.length; i++) {
      ctx.fillStyle = 'rgba(8,11,18,' + this.brush[i][1].toFixed(3) + ')';
      ctx.fillRect(0, hy + 1 + Math.floor(this.brush[i][0] * (bh - 2)), W, 1);
    }
    var gv = ctx.createLinearGradient(0, hy, 0, hy + bh);
    gv.addColorStop(0, 'rgba(255,255,255,.10)');
    gv.addColorStop(0.5, 'rgba(0,0,0,0)');
    gv.addColorStop(1, 'rgba(0,0,0,.45)');
    ctx.fillStyle = gv;
    ctx.fillRect(0, hy, W, bh);
    ctx.fillStyle = 'rgba(190,210,250,.12)';
    ctx.fill(refl);
    // 위 모서리와 아래 홈의 밝은 선
    var gl2 = ctx.createLinearGradient(sx - half * 1.5, 0, sx + half * 1.5, 0);
    gl2.addColorStop(0, 'rgba(150,170,210,.16)');
    gl2.addColorStop(0.5, 'rgba(240,246,255,' + (0.3 + 0.7 * Math.min(1, be)).toFixed(3) + ')');
    gl2.addColorStop(1, 'rgba(150,170,210,.16)');
    ctx.fillStyle = gl2;
    ctx.fillRect(0, hy, W, 1);
    ctx.globalAlpha = 0.55;
    ctx.fillRect(0, hy + Math.round(bh * 0.66), W, 1);
    ctx.globalAlpha = 1;

    // 수평선 아래: 비친 별빛과 먼지
    ctx.globalCompositeOperation = 'lighter';
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, hy + bh, W, H - hy - bh);
    ctx.clip();
    ctx.translate(sx, hy + bh);
    ctx.scale(1.5, 0.75);
    var rz = U * (0.08 + 0.18 * e);
    var gz = ctx.createRadialGradient(0, 0, 0, 0, 0, rz);
    gz.addColorStop(0, 'rgba(120,156,235,' + (0.03 + 0.11 * e + 0.04 * fl).toFixed(3) + ')');
    gz.addColorStop(1, 'rgba(120,156,235,0)');
    ctx.fillStyle = gz;
    ctx.fillRect(-rz, 0, rz * 2, rz);
    ctx.restore();
    ctx.globalCompositeOperation = 'source-over';
  };

  // ───────────────────────────────────────── 공개 API
  var api = {
    version: '1.0.0',
    mount: function (element, opts) {
      if (!element) throw new Error('OneMoreLineCosmos.mount: element가 필요합니다');
      var c = new Cosmos(element, opts);
      return {
        addSource: function (s) { c.addSource(s); return this; },
        resolveSource: function (id, d) { c.resolveSource(id, d); return this; },
        skipSource: function (id, d) { c.skipSource(id, d); return this; },
        setStatus: function (s) { c.setStatus(s); return this; },
        setAction: function (a) { c.setAction(a); return this; },
        finish: function (o) { return c.finish(o); },
        exit: function () { return c.exit(); },
        destroy: function () { c.destroy(); },
        advance: function (dt) { c.advance(dt); return this; },
        get element() { return c.rootEl; },
        get reducedMotion() { return c.reduced; },
        _debug: c
      };
    }
  };

  if (typeof module === 'object' && module.exports) module.exports = api;
  root.OneMoreLineCosmos = api;
})(typeof window !== 'undefined' ? window : this);
