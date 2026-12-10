#!/usr/bin/env node
/*
 * One More Line · README 히어로 이미지 내보내기
 *
 * web/brand/cosmos.js(오프닝 장면)를 헤드리스 Chromium에서 manual 모드로 띄우고,
 * 고정 시간 간격(dt)으로 한 프레임씩 넘기며 찍어 루프 애니메이션과 정지 이미지를 만든다.
 * cosmos.js는 복사하지 않고 실행할 때마다 저장소의 최신 파일을 그대로 읽는다.
 * seed와 dt가 고정이라 다시 돌려도 같은 프레임이 나온다(벽시계 시간을 쓰지 않는다).
 *
 * 만드는 것 (흩어진 먼지 → 무리가 감겨 듦 → 별이 가장 밝아짐 → 다시 처음으로 녹아드는 한 바퀴)
 *   docs/hero.gif   1200×675, 20fps, 무한 반복 (README의 <img>용)
 *   docs/hero.webp  같은 루프의 애니메이션 WebP, 30fps
 *   docs/hero.png   1600×900 정지 이미지, 별이 가장 밝은 순간
 *
 * 필요한 것
 *   - node 18+
 *   - ffmpeg (PATH), img2webp (libwebp, PATH)
 *   - playwright-core npm 패키지. 저장소에 설치하지 않으므로 아무 폴더에 설치하고 경로를 알려 준다:
 *       mkdir -p /tmp/oml-hero && (cd /tmp/oml-hero && npm i playwright-core)
 *   - Chromium. 기본으로 ~/Library/Caches/ms-playwright/ 의 chromium_headless_shell-NNNN,
 *     없으면 chromium-NNNN 캐시를 찾는다(npx playwright install chromium 으로 받은 것).
 *     다른 곳에 있으면 CHROMIUM_PATH=/path/to/chrome 로 지정한다.
 *   - 워드마크 글꼴은 앱과 같은 web/brand/PretendardVariable.woff2 를 페이지에 직접 싣는다(네트워크 없이 돈다).
 *     싣지 못하면 글자 없이(hud:false) 내보낸다.
 *
 * 실행 (저장소 루트에서, 3~4분)
 *   PLAYWRIGHT_CORE=/tmp/oml-hero/node_modules/playwright-core node scripts/export_hero.mjs
 *   환경 변수: HERO_WORK=<중간 프레임 폴더, 기본 $TMPDIR/oml-hero-work>
 *             HERO_OUT=<결과 폴더, 기본 docs/>
 *             HERO_ONLY=gif,webp,png  (일부만)
 *             HERO_REUSE=1  (HERO_WORK에 찍어 둔 프레임으로 인코딩만 다시)
 *             HERO_GIF_WIDTH=1200  HERO_GIF_COLORS=160  HERO_GIF_HOLD=5  HERO_GIF_DITHER=bayer:bayer_scale=4
 *             HERO_WEBP_Q=88  HERO_WEBP_HOLD=2  HERO_WEBP_KMAX=15
 */
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const COSMOS = path.join(ROOT, 'web/brand/cosmos.js');
const FONT = path.join(ROOT, 'web/brand/PretendardVariable.woff2');
const DOCS = path.join(ROOT, 'docs');
const OUT = process.env.HERO_OUT || DOCS;   // 시험 삼아 다른 곳에 내보낼 때
const WORK = process.env.HERO_WORK || path.join(os.tmpdir(), 'oml-hero-work');
const ONLY = (process.env.HERO_ONLY || 'gif,webp,png').split(',').map((s) => s.trim());

// ── 장면 설정 ───────────────────────────────────────────────
const SEED = 20261210;
// 화면에서 도는 것과 같은 1/60초 간격으로 넘긴다(꼬리·빛줄기 길이가 dt에 따라 달라진다).
// WebP는 2걸음마다(30fps), GIF는 3걸음마다(20fps, 지연 5cs) 한 장씩 같은 실행에서 찍는다.
const SIM_FPS = 60;
const STRIDE = { webp: 2, gif: 3 };
const GRID = 6;                  // 루프·페이드 길이를 두 간격의 공배수 걸음으로 맞춘다
const ANIM = { w: 1200, h: 675, scale: 2 };   // 2배로 그려 lanczos로 줄인다(먼지가 매끈해진다)
const STILL = { w: 1600, h: 900, scale: 2 };
const FADE_S = 0.7;              // 끝(밝은 별) → 처음(흩어진 먼지)으로 녹아드는 시간
const HOLD_S = 0.85;             // 가장 밝아진 뒤 머무는 시간

// 시뮬레이션 시간(초) 기준 일정. 무리 다섯이 떠오르고, 하나씩 별로 감겨 들고, 별이 가장 밝아진다.
const SOURCES = ['a', 'b', 'c', 'd', 'e'];
const TIMELINE = [
  ...SOURCES.map((id, i) => ({ t: 0.6 + i * 0.12, op: 'add', id, speed: 1.5, spread: 0.8 })),
  ...SOURCES.map((id, i) => ({ t: 1.9 + i * 0.4, op: 'resolve', id })),
  { t: 5.6, op: 'finish' },
];

// ── 도구 찾기 ───────────────────────────────────────────────
function loadPlaywright() {
  const req = createRequire(import.meta.url);
  const tries = [process.env.PLAYWRIGHT_CORE, 'playwright-core'].filter(Boolean);
  for (const p of tries) {
    try { return req(p); } catch { /* 다음 후보 */ }
  }
  console.error(
    'playwright-core를 찾지 못했습니다. 아무 폴더에 설치한 뒤 경로를 알려 주세요:\n' +
    '  mkdir -p /tmp/oml-hero && (cd /tmp/oml-hero && npm i playwright-core)\n' +
    '  PLAYWRIGHT_CORE=/tmp/oml-hero/node_modules/playwright-core node scripts/export_hero.mjs');
  process.exit(1);
}

function findChromium() {
  if (process.env.CHROMIUM_PATH) return process.env.CHROMIUM_PATH;
  const cache = path.join(os.homedir(), 'Library/Caches/ms-playwright');
  if (!fs.existsSync(cache)) return undefined;
  // headless shell을 먼저 쓴다. 전체 Chrome for Testing(1234판)은 120장쯤 찍고 렌더러가 죽었다.
  const rev = (d) => Number(d.split('-').pop());
  const dirs = fs.readdirSync(cache).filter((d) => /^chromium(_headless_shell)?-\d+$/.test(d))
    .sort((a, b) => (b.includes('headless') - a.includes('headless')) || rev(b) - rev(a));
  for (const d of dirs) {
    for (const rel of [
      'chrome-headless-shell-mac-arm64/chrome-headless-shell',
      'chrome-headless-shell-mac-x64/chrome-headless-shell',
      'chrome-headless-shell-linux64/chrome-headless-shell',
      'chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing',
      'chrome-mac/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing',
      'chrome-mac/Chromium.app/Contents/MacOS/Chromium',
      'chrome-linux/chrome',
      'chrome-linux64/chrome',
    ]) {
      const p = path.join(cache, d, rel);
      if (fs.existsSync(p)) return p;
    }
  }
  return undefined;   // playwright-core 기본 위치에 맡긴다
}

function need(bin) {
  try { execFileSync(bin, ['-version'], { stdio: 'ignore' }); }
  catch (e) {
    if (e.code === 'ENOENT') { console.error(`${bin}이(가) PATH에 없습니다.`); process.exit(1); }
  }
}

const sh = (bin, args) => execFileSync(bin, args, { stdio: ['ignore', 'ignore', 'inherit'] });
const ff = (args) => sh('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', ...args]);
const pad = (n) => String(n).padStart(4, '0');
const mb = (p) => (fs.statSync(p).size / 1e6).toFixed(2) + ' MB';

// ── 페이지 ─────────────────────────────────────────────────
// 글꼴은 앱의 theme.css와 같은 파일을 data URL로 싣고, cosmos.js가 읽는 글꼴 변수를 같은 값으로 둔다.
const FONT_CSS = fs.existsSync(FONT)
  ? `@font-face{font-family:"Pretendard Variable";font-weight:45 920;font-style:normal;font-display:block;` +
    `src:url(data:font/woff2;base64,${fs.readFileSync(FONT).toString('base64')}) format("woff2")}` +
    `:root{--oml-font-sans:"Pretendard Variable",Pretendard,-apple-system,"Apple SD Gothic Neo",sans-serif;--oml-font-display:var(--oml-font-sans)}`
  : '';
const PAGE = (w, h) => `<!doctype html><html><head><meta charset="utf-8">
<style>${FONT_CSS}html,body{margin:0;background:#010206;overflow:hidden}
#stage{position:absolute;left:0;top:0;width:${w}px;height:${h}px}</style></head>
<body><div id="stage"></div></body></html>`;

// 페이지 안에서 도는 녹화 도우미. 일정은 시간 대신 걸음 수로 맞춰 부동소수 오차에 흔들리지 않게 한다.
function pageHelper({ seed, dt, timeline, hud }) {
  const c = window.OneMoreLineCosmos.mount(document.getElementById('stage'), {
    mode: 'first-run', manual: true, seed, hud, grain: false, dprMax: 2,
  });
  const events = timeline.map((e) => ({ ...e, step: Math.round(e.t / dt) }))
    .sort((a, b) => a.step - b.step);
  let step = 0, ei = 0;
  const d = c._debug;
  window.__hero = {
    // n걸음 넘기고 지금 상태를 돌려준다
    advance(n) {
      for (let k = 0; k < n; k++) {
        while (ei < events.length && events[ei].step <= step) {
          const e = events[ei++];
          if (e.op === 'add') c.addSource({ id: e.id, speed: e.speed, spread: e.spread });
          else if (e.op === 'resolve') c.resolveSource(e.id);
          else if (e.op === 'finish') c.finish({ exit: false });
        }
        c.advance(dt);
        step++;
      }
      return {
        step, t: d.t, energy: d.energy, flash: d.flash, finished: d.finished, tClimax: d.tClimax,
        absorbed: d.swarms.map((s) => +(s.absorbed / s.n).toFixed(3)),
      };
    },
  };
}

async function openScene(browser, { w, h, scale }, hud) {
  const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: scale });
  await page.setContent(PAGE(w, h), { waitUntil: 'load' }).catch(() => {});
  let useHud = false;
  if (hud) {
    useHud = await page.evaluate(async () => {
      try {
        await document.fonts.load('600 34px "Pretendard Variable"');
        await document.fonts.ready;
        return document.fonts.check('600 34px "Pretendard Variable"') &&
          [...document.fonts].some((f) => f.family.replace(/"/g, '') === 'Pretendard Variable' && f.status === 'loaded');
      } catch { return false; }
    });
    if (!useHud) console.warn('Pretendard를 싣지 못해 글자 없이(hud:false) 내보냅니다.');
  }
  await page.addScriptTag({ content: fs.readFileSync(COSMOS, 'utf8') + '\n//# sourceURL=cosmos.js' });
  await page.evaluate(pageHelper, { seed: SEED, dt: 1 / SIM_FPS, timeline: TIMELINE, hud: useHud ? 'brand' : false });
  // ResizeObserver의 첫 호출이 무리를 더하기 전에 끝나도록 두 프레임 기다린다
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  const stage = await page.$('#stage');
  return { page, stage, hud: useHud };
}

// ── 애니메이션 ──────────────────────────────────────────────
const rawPath = (k) => path.join(WORK, 'raw', `s_${String(k).padStart(5, '0')}.png`);
const loopDir = (kind) => path.join(WORK, `loop-${kind}`);
const wanted = (k) => Object.values(STRIDE).some((m) => k % m === 0);

async function renderAnimation(browser) {
  for (const d of [path.join(WORK, 'raw'), ...Object.keys(STRIDE).map(loopDir)]) {
    fs.rmSync(d, { recursive: true, force: true });
    fs.mkdirSync(d, { recursive: true });
  }
  const { page, stage, hud } = await openScene(browser, ANIM, true);
  const F = Math.round((FADE_S * SIM_FPS) / GRID) * GRID;
  let L = Infinity, k = 0, kc = -1, shots = 0;
  const log = [];
  // k걸음 넘긴 뒤의 장면을 s_k로 찍는다. 루프는 L걸음, 그 뒤 F걸음은 이음매 페이드용으로 더 찍는다.
  while (k < L + F) {
    const s = await page.evaluate(() => window.__hero.advance(1));
    k = s.step;
    log.push(s);
    if (s.finished && kc < 0) {
      kc = k;
      L = Math.ceil((kc + HOLD_S * SIM_FPS) / GRID) * GRID;
    }
    if (k > 30 * SIM_FPS) throw new Error('절정이 오지 않습니다. 일정(TIMELINE)을 확인하세요.');
    if (wanted(k)) { await stage.screenshot({ path: rawPath(k), animations: 'disabled' }); shots++; }
  }
  await page.close();
  fs.writeFileSync(path.join(WORK, 'anim-log.json'), JSON.stringify(log));
  console.log(`애니메이션: ${shots}장 찍음, 절정 ${(kc / SIM_FPS).toFixed(2)}s, 루프 ${(L / SIM_FPS).toFixed(2)}s, 페이드 ${(F / SIM_FPS).toFixed(2)}s, hud=${hud}`);

  // 끝의 밝은 별을 처음의 흩어진 먼지 위로 녹여 이음매를 없앤다:
  // 처음 F걸음 동안 머리(k)와 루프 바로 다음 장면(k+L)을 섞는다. k=0쪽은 거의 꼬리, k=F쪽은 머리만.
  for (const [kind, m] of Object.entries(STRIDE)) {
    for (let j = 0, kk = m; kk <= L; j++, kk += m) {
      const dst = path.join(loopDir(kind), `f_${pad(j)}.png`);
      if (kk >= F) { fs.copyFileSync(rawPath(kk), dst); continue; }
      const x = kk / F;
      const wgt = (x * x * (3 - 2 * x)).toFixed(4);   // 머리 프레임의 비중
      ff(['-i', rawPath(kk + L), '-i', rawPath(kk), '-filter_complex',
        `[0:v]format=gbrp[a];[1:v]format=gbrp[b];[a][b]blend=all_expr='A*(1-${wgt})+B*${wgt}',format=rgb24`,
        '-frames:v', '1', dst]);
    }
  }
}

// GIF는 바뀐 픽셀만 다시 적을 때 작아진다. 떠 있는 먼지 1,500개가 매 프레임 조금씩 반짝여
// 거의 모든 픽셀이 바뀌므로, 직전 값과 HOLD 이하로만 다른 픽셀은 직전 값을 그대로 둔다.
// (gifsicle --lossy 대신 쓰는 시간축 문턱. 별·무리처럼 크게 바뀌는 곳은 그대로 지나간다.)
function holdSmallChanges(buf, w, h, n, thr) {
  const fs3 = w * h * 3;
  const ref = Buffer.from(buf.subarray(0, fs3));
  for (let f = 1; f < n; f++) {
    const o = f * fs3;
    for (let p = 0; p < fs3; p += 3) {
      const a = o + p;
      const dr = buf[a] - ref[p], dg = buf[a + 1] - ref[p + 1], db = buf[a + 2] - ref[p + 2];
      if ((dr < 0 ? -dr : dr) <= thr && (dg < 0 ? -dg : dg) <= thr && (db < 0 ? -db : db) <= thr) {
        buf[a] = ref[p]; buf[a + 1] = ref[p + 1]; buf[a + 2] = ref[p + 2];
      } else {
        ref[p] = buf[a]; ref[p + 1] = buf[a + 1]; ref[p + 2] = buf[a + 2];
      }
    }
  }
}

function encodeGif() {
  const fps = SIM_FPS / STRIDE.gif;
  const width = Number(process.env.HERO_GIF_WIDTH || 1200);
  const colors = Number(process.env.HERO_GIF_COLORS || 160);
  const thr = Number(process.env.HERO_GIF_HOLD ?? 5);
  const dither = process.env.HERO_GIF_DITHER || 'bayer:bayer_scale=4';
  const height = Math.round((width * ANIM.h) / ANIM.w);
  const raw = path.join(WORK, `gif-${width}.rgb`);
  ff(['-framerate', String(fps), '-i', path.join(loopDir('gif'), 'f_%04d.png'),
    '-vf', `scale=${width}:${height}:flags=lanczos`, '-f', 'rawvideo', '-pix_fmt', 'rgb24', raw]);
  const buf = fs.readFileSync(raw);
  const n = buf.length / (width * height * 3);
  if (thr > 0) holdSmallChanges(buf, width, height, n, thr);
  fs.writeFileSync(raw, buf);
  const src = ['-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', `${width}x${height}`, '-framerate', String(fps), '-i', raw];
  const pal = path.join(WORK, 'palette.png');
  ff([...src, '-vf', `palettegen=stats_mode=diff:max_colors=${colors}`, pal]);
  const out = path.join(OUT, 'hero.gif');
  ff([...src, '-i', pal, '-lavfi', `[0:v][1:v]paletteuse=dither=${dither}:diff_mode=rectangle`, '-loop', '0', out]);
  fs.rmSync(raw);
  console.log(`hero.gif  ${mb(out)}  ${width}×${height}  ${n}장 @ ${fps}fps (${(n / fps).toFixed(2)}s)  색 ${colors}  문턱 ${thr}`);
}

function encodeWebp() {
  const fps = SIM_FPS / STRIDE.webp;
  const small = path.join(WORK, 'webp-frames');
  fs.rmSync(small, { recursive: true, force: true });
  fs.mkdirSync(small, { recursive: true });
  const { w, h } = ANIM;
  // GIF와 같은 시간축 문턱을 낮게 걸어 둔다: 배경이 정확히 그대로면 인코더가 그 칸을 건너뛰어
  // 어두운 배경에 네모난 얼룩이 덜 생기고 파일도 작아진다.
  const thr = Number(process.env.HERO_WEBP_HOLD ?? 2);
  const raw = path.join(WORK, 'webp.rgb');
  ff(['-framerate', String(fps), '-i', path.join(loopDir('webp'), 'f_%04d.png'),
    '-vf', `scale=${w}:${h}:flags=lanczos`, '-f', 'rawvideo', '-pix_fmt', 'rgb24', raw]);
  const buf = fs.readFileSync(raw);
  if (thr > 0) holdSmallChanges(buf, w, h, buf.length / (w * h * 3), thr);
  fs.writeFileSync(raw, buf);
  ff(['-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', `${w}x${h}`, '-framerate', String(fps), '-i', raw,
    path.join(small, 'f_%04d.png')]);
  fs.rmSync(raw);
  const files = fs.readdirSync(small).filter((f) => f.endsWith('.png')).sort().map((f) => path.join(small, f));
  const out = path.join(OUT, 'hero.webp');
  const q = String(process.env.HERO_WEBP_Q || 88);
  // 키프레임을 kmax장마다 넣는다. 없으면 부분 갱신의 손실 오차가 쌓여 어두운 배경에 네모 얼룩이 번진다.
  const kmax = Number(process.env.HERO_WEBP_KMAX || 15);
  const kmin = Math.floor(kmax / 2) + 1;
  // 프레임 지연은 정수 ms라 33·33·34ms를 돌려 써서 정확히 30fps에 맞춘다
  const args = ['-loop', '0', '-lossy', '-q', q, '-m', '4', '-kmin', String(kmin), '-kmax', String(kmax)];
  files.forEach((f, i) => {
    const d = Math.round(((i + 1) * 1000) / fps) - Math.round((i * 1000) / fps);
    args.push('-d', String(d), f);
  });
  sh('img2webp', [...args, '-o', out]);
  console.log(`hero.webp ${mb(out)}  ${ANIM.w}×${ANIM.h}  ${files.length}장 @ ${fps}fps (${(files.length / fps).toFixed(2)}s)  q ${q}`);
}

// ── 정지 이미지: 별이 가장 밝은 순간 ────────────────────────────
async function renderStill(browser) {
  const { page, stage } = await openScene(browser, STILL, true);
  const tmp = path.join(WORK, 'still-2x.png');
  // 마지막 먼지가 다 닿고 번쩍임이 가라앉은 뒤(flash < 0.3), 별이 가장 밝게 머무는 순간을 고른다.
  // 번쩍이는 바로 그 프레임은 아직 감겨 드는 먼지가 별 옆에 남아 정지 화면으로는 지저분하다.
  const bright = (s) => (s.flash < 0.3 ? s.energy : -1);
  let best = -1, after = 0;
  for (let k = 0; k < 40 * SIM_FPS; k++) {
    const s = await page.evaluate(() => window.__hero.advance(1));
    if (!s.finished) continue;
    const b = bright(s);
    if (b > best + 2e-3) {
      best = b;
      await stage.screenshot({ path: tmp, animations: 'disabled' });
      after = 0;
    } else if (++after > SIM_FPS) break;     // 1초 동안 더 밝아지지 않으면 끝
  }
  await page.close();
  const out = path.join(OUT, 'hero.png');
  ff(['-i', tmp, '-vf', `scale=${STILL.w}:${STILL.h}:flags=lanczos`, '-pix_fmt', 'rgb24', out]);
  console.log(`hero.png  ${mb(out)}  ${STILL.w}×${STILL.h}`);
}

// ── 실행 ───────────────────────────────────────────────────
need('ffmpeg');
if (ONLY.includes('webp')) need('img2webp');
const { chromium } = loadPlaywright();
fs.mkdirSync(WORK, { recursive: true });
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: findChromium(), args: ['--force-color-profile=srgb', '--hide-scrollbars'] });
try {
  if (ONLY.includes('gif') || ONLY.includes('webp')) {
    // HERO_REUSE=1: 이미 찍어 둔 루프 프레임(HERO_WORK)으로 인코딩만 다시 한다(설정 조정용)
    if (!process.env.HERO_REUSE) await renderAnimation(browser);
    if (ONLY.includes('gif')) encodeGif();
    if (ONLY.includes('webp')) encodeWebp();
  }
  if (ONLY.includes('png')) await renderStill(browser);
} finally {
  await browser.close();
}
