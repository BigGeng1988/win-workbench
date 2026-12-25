// 视口自适应（Ctrl+滚轮/加减）+ 主格高清投屏 自检（headless HUD + 真实格子，只做只读操作：移动/滚动/不改页面内容）
// 用法: node tools/ui-viewport-test.mjs
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { CDP, sleep } from '../lib/cdp.mjs';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const HUD_PORT = 9242;
const BASE = 'http://127.0.0.1:8788';
const DIR = path.resolve('.tmp', 'ui-vp-' + Date.now());
fs.mkdirSync(DIR, { recursive: true });

const results = [];
const check = (name, ok, detail = '') => { results.push({ name, ok }); console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}  ${detail}`); };
const post = (p, body) => fetch(BASE + p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) }).then((r) => r.json());
const status = async () => await (await fetch(`${BASE}/api/status`, { cache: 'no-store' })).json();
const cellOf = async (id) => (await status()).cells.find((c) => c.id === id);
const input = (id, payload) => post(`/api/input/${id}`, payload);

async function cellEval(port, expr) {
  const pages = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).filter((p) => p.type === 'page');
  const c = new CDP(pages[0].webSocketDebuggerUrl);
  await c.open();
  try {
    const r = await c.send('Runtime.evaluate', { expression: expr, returnByValue: true });
    return r?.result?.value;
  } finally { c.close(); }
}

function jpegDims(buf) {
  let i = 2;
  while (i < buf.length) {
    if (buf[i] !== 0xff) { i++; continue; }
    const m = buf[i + 1];
    if (m >= 0xc0 && m <= 0xc3) return { h: buf.readUInt16BE(i + 5), w: buf.readUInt16BE(i + 7) };
    i += 2 + buf.readUInt16BE(i + 2);
  }
  return null;
}

// 打开帧流并在 ms 内收集帧（同时往该格发滚动，制造画面变化）
async function streamFrames(cellId, ms = 2500, maxFrames = 4) {
  const res = await fetch(`${BASE}/stream/${cellId}`);
  const rd = res.body.getReader();
  const t0 = Date.now();
  let buf = Buffer.alloc(0);
  const frames = [];
  const scroll = (async () => {
    for (let i = 0; i < 6 && Date.now() - t0 < ms; i++) {
      await input(cellId, { t: 'wheel', fx: 0.4, fy: 0.5, dx: 0, dy: i % 2 ? -120 : 120 }).catch(() => {});
      await sleep(120);
    }
  })();
  while (Date.now() - t0 < ms && frames.length < maxFrames) {
    const r = await Promise.race([rd.read(), new Promise((x) => setTimeout(() => x({ timeout: true }), 700))]);
    if (r.timeout || r.done) continue;
    buf = Buffer.concat([buf, Buffer.from(r.value)]);
    while (buf.length >= 4) {
      const len = buf.readUInt32BE(0);
      if (buf.length < 4 + len) break;
      const j = buf.subarray(4, 4 + len);
      buf = buf.subarray(4 + len);
      const d = jpegDims(j);
      if (d) frames.push({ ...d, bytes: j.length });
    }
  }
  await scroll;
  try { await rd.cancel(); } catch {}
  return frames;
}

let proc = null;
try {
  // ---------- A. 服务端：视口 / 输入映射 / 投屏档位 ----------
  const c1 = await cellOf('cell-1');
  const c2 = await cellOf('cell-2');
  const nat1 = c1.naturalWidth, nat2 = c2.naturalWidth;
  check('两格已连上并记录自然视口', !!nat1 && !!nat2, `cell-1 ${nat1}×${c1.viewport.h} · cell-2 ${nat2}×${c2.viewport.h}`);

  // 先还原自然
  await post('/api/cell/cell-1/viewport', { width: null });
  await post('/api/cell/cell-2/viewport', { width: null });
  await sleep(500);

  // 主格高清档：cell-1 作主格
  await post('/api/tier', { main: 'cell-1' });
  await sleep(600);
  let s1 = await cellOf('cell-1'), s2 = await cellOf('cell-2');
  check('投屏档位：主格 → main(1600/q84)，其余 → side(640/q60)',
    s1.screencast?.tier === 'main' && s1.screencast?.maxWidth === 1600 && s2.screencast?.tier === 'side' && s2.screencast?.maxWidth === 640,
    `cell-1=${JSON.stringify(s1.screencast)} cell-2=${JSON.stringify(s2.screencast)}`);

  const f1 = await streamFrames('cell-1', 2600, 3);
  const have1 = f1.length ? f1[f1.length - 1] : null;
  check('主格投屏帧：接近原生分辨率（高清档 1600 宽，不再压到 640）', !!have1 && have1.w >= 1500 && have1.w <= 1600,
    have1 ? `帧 ${have1.w}×${have1.h} ${have1.bytes}B（视口宽 ${nat1}）` : '无帧');

  // 收窄视口到 390（手机宽）
  let r = await post('/api/cell/cell-1/viewport', { width: 390 });
  await sleep(400);
  const inner = JSON.parse(await cellEval(9232, `JSON.stringify({iw:innerWidth,ih:innerHeight,dpr:devicePixelRatio,cw:document.documentElement.clientWidth,mq:matchMedia('(max-width: 480px)').matches})`));
  check('视口 390：页面 CSS 视口真的变窄且触发响应式断点',
    r.ok && r.viewport.w === 390 && inner.iw === 390 && inner.iw === inner.cw && inner.mq === true,
    `resp=${JSON.stringify(r.viewport)} page=${JSON.stringify(inner)}`);
  check('视口 390：视口 < 高度 → 竖屏布局', inner.iw < inner.ih, `${inner.iw}×${inner.ih}`);

  // 输入坐标映射（按 390 宽换算）
  await cellEval(9232, `window.__mm=[];document.addEventListener('mousemove',e=>window.__mm.push([e.clientX,e.clientY]),true);true`);
  await input('cell-1', { t: 'mouse', a: 'move', fx: 0.5, fy: 0.5 });
  await sleep(250);
  const mm = JSON.parse(await cellEval(9232, `JSON.stringify(window.__mm[window.__mm.length-1]||null)`));
  check('收窄后输入转发坐标按新视口换算（0.5,0.5 → 195,~366）', !!mm && Math.abs(mm[0] - 195) <= 1 && Math.abs(mm[1] - Math.round(inner.ih / 2)) <= 1, JSON.stringify(mm));

  // 收窄后主格帧：竖向
  const f1b = await streamFrames('cell-1', 2600, 3);
  const hb = f1b.length ? f1b[f1b.length - 1] : null;
  check('竖屏视口投屏帧为竖向（宽 390，高>宽）', !!hb && hb.w === 390 && hb.h > hb.w, hb ? `${hb.w}×${hb.h} ${hb.bytes}B` : '无帧');

  // 768（平板）与 460（窄屏）
  r = await post('/api/cell/cell-1/viewport', { width: 768 });
  const i768 = JSON.parse(await cellEval(9232, `JSON.stringify({iw:innerWidth,mq768:matchMedia('(max-width: 768px)').matches})`));
  check('视口 768：内宽 768 且命中 768 断点', r.viewport.w === 768 && i768.iw === 768 && i768.mq768 === true, JSON.stringify(i768));
  r = await post('/api/cell/cell-1/viewport', { width: 460 });
  check('视口 460：竖屏', r.viewport.w === 460 && r.viewport.h > 460 && r.emulatedWidth === 460, `${r.viewport.w}×${r.viewport.h}`);

  // 还原自然
  r = await post('/api/cell/cell-1/viewport', { width: null });
  const iNat = JSON.parse(await cellEval(9232, `JSON.stringify({iw:innerWidth,ih:innerHeight,dpr:devicePixelRatio,mq:matchMedia('(max-width: 480px)').matches})`));
  check('Ctrl+0 还原：回到自然桌面视口、断点恢复', r.emulatedWidth === null && iNat.iw === nat1 && iNat.mq === false, JSON.stringify(iNat));

  // 边界：超宽 → 视为自然；超窄 → 夹到 320
  r = await post('/api/cell/cell-1/viewport', { width: 9999 });
  check('宽度 >= 自然宽 → 按自然处理（不放大）', r.emulatedWidth === null && r.viewport.w === nat1, JSON.stringify(r.viewport));
  r = await post('/api/cell/cell-1/viewport', { width: 100 });
  check('宽度下限夹到 320', r.viewport.w === 320, `${r.viewport.w}`);
  await post('/api/cell/cell-1/viewport', { width: null });

  // 小格缩略档帧（cell-2 保持 side）
  await sleep(500);
  const f2 = await streamFrames('cell-2', 2600, 3);
  const h2 = f2.length ? f2[f2.length - 1] : null;
  check('小格缩略档帧 ≤ 640 宽（省 CPU）', !!h2 && h2.w <= 640, h2 ? `${h2.w}×${h2.h} ${h2.bytes}B` : '无帧');

  // ---------- B. HUD 界面：Ctrl+加减 / Ctrl+滚轮 ----------
  proc = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${HUD_PORT}`, `--user-data-dir=${DIR}`, '--window-size=1600,950', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-timer-throttling', 'about:blank'], { stdio: 'ignore' });
  let ready = false;
  for (let i = 0; i < 60 && !ready; i++) { try { ready = (await fetch(`http://127.0.0.1:${HUD_PORT}/json/version`)).ok; } catch {} if (!ready) await sleep(200); }
  const tgt = (await (await fetch(`http://127.0.0.1:${HUD_PORT}/json/list`)).json()).find((t) => t.type === 'page');
  const hud = new CDP(tgt.webSocketDebuggerUrl);
  await hud.open();
  const errs = [];
  hud.on((m) => {
    if (m.method === 'Runtime.exceptionThrown') errs.push(m.params.exceptionDetails?.exception?.description || m.params.exceptionDetails?.text || 'exception');
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errs.push(m.params.args.map((a) => a.value || a.description || '').join(' '));
  });
  const ev = async (expr) => {
    const x = await hud.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (x.exceptionDetails) throw new Error('eval: ' + (x.exceptionDetails.exception?.description || x.exceptionDetails.text));
    return x.result?.value;
  };
  await hud.send('Page.enable');
  await hud.send('Runtime.enable');
  await hud.send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 950, deviceScaleFactor: 1, mobile: false });
  await hud.send('Page.navigate', { url: `${BASE}/` });
  for (let i = 0; i < 60; i++) { await sleep(200); try { if (await ev(`document.querySelectorAll('.cell').length`) === 6) break; } catch {} }
  await sleep(1200);

  // 聚焦 cell-1 卡片 → Ctrl+= 放大（视口变窄一档）
  await ev(`document.querySelector('.cell[data-cell="cell-1"]').focus(); true`);
  const steps = [nat1, ...[1180, 1080, 1000, 920, 840, 768, 700, 640, 576, 512, 460, 414, 390, 360].filter((w) => w < nat1 - 20)];
  const expect1 = steps[1];
  const key = (code, k) => ev(`(() => { const e = new KeyboardEvent('keydown', { code: ${JSON.stringify(code)}, key: ${JSON.stringify(k)}, ctrlKey: true, bubbles: true, cancelable: true }); document.activeElement.dispatchEvent(e); return e.defaultPrevented; })()`);
  const prevented = await key('Equal', '=');
  await sleep(700);
  let st = await cellOf('cell-1');
  check('HUD：Ctrl+加号 → 当前格视口收窄一档（自适应重排）', prevented === true && st.viewport.w === expect1 && st.emulatedWidth === expect1, `defaultPrevented=${prevented} vp=${st.viewport.w}×${st.viewport.h} (期望 ${expect1})`);

  await ev(`document.activeElement.blur(); document.querySelector('.cell[data-cell="cell-1"]').focus(); true`);
  await key('Minus', '-');
  await sleep(700);
  st = await cellOf('cell-1');
  check('HUD：Ctrl+减号 → 视口放宽回自然桌面宽', st.viewport.w === nat1 && st.emulatedWidth === null, `vp=${st.viewport.w}×${st.viewport.h}`);

  // 再收窄两档，然后 Ctrl+0 还原
  await ev(`document.querySelector('.cell[data-cell="cell-1"]').focus(); true`);
  await key('Equal', '='); await sleep(450);
  await ev(`document.querySelector('.cell[data-cell="cell-1"]').focus(); true`);
  await key('Equal', '='); await sleep(500);
  await ev(`document.querySelector('.cell[data-cell="cell-1"]').focus(); true`);
  await key('Digit0', '0'); await sleep(700);
  st = await cellOf('cell-1');
  check('HUD：Ctrl+0 → 一键还原正常桌面', st.viewport.w === nat1 && st.emulatedWidth === null, `vp=${st.viewport.w}×${st.viewport.h}`);

  // Ctrl+滚轮（合成 WheelEvent，带 ctrlKey）作用于 cell-2 的画面
  const wBefore = (await cellOf('cell-2')).viewport.w;
  await ev(`(() => { const s = document.querySelector('.cell[data-cell="cell-2"] .screen'); s.dispatchEvent(new WheelEvent('wheel', { deltaY: -120, ctrlKey: true, bubbles: true, cancelable: true })); return true; })()`);
  await sleep(700);
  let wAfter = (await cellOf('cell-2')).viewport.w;
  check('HUD：Ctrl+滚轮向上 → 当前格视口收窄', wAfter < wBefore, `${wBefore} → ${wAfter}`);
  await ev(`(() => { const s = document.querySelector('.cell[data-cell="cell-2"] .screen'); s.dispatchEvent(new WheelEvent('wheel', { deltaY: 120, ctrlKey: true, bubbles: true, cancelable: true })); return true; })()`);
  await sleep(700);
  const wBack = (await cellOf('cell-2')).viewport.w;
  check('HUD：Ctrl+滚轮向下 → 视口放宽回桌面', wBack === nat2, `→ ${wBack} (自然 ${nat2})`);

  // 状态条显示视口信息
  await sleep(1400);
  const statsTxt = await ev(`document.querySelector('.cell[data-cell="cell-2"] .cell-stats').textContent`);
  check('格子状态条显示视口尺寸', statsTxt.includes(`${nat2}×`), statsTxt);

  // 进入放大模式 → 自动通知主格档位 main
  await ev(`document.querySelector('.cell[data-cell="cell-1"] .cell-head').dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true })); true`);
  await sleep(1100);
  s1 = await cellOf('cell-1'); s2 = await cellOf('cell-2');
  check('HUD 放大主格 → 自动切高清档（cell-1 main / cell-2 side）', s1.screencast?.tier === 'main' && s2.screencast?.tier === 'side',
    `cell-1=${s1.screencast?.tier} cell-2=${s2.screencast?.tier}`);
  await ev(`document.activeElement && document.activeElement.blur && document.activeElement.blur(); document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true })); true`);
  await sleep(900);
  s1 = await cellOf('cell-1');
  check('HUD 回六格 → 全部回到缩略档', s1.screencast?.tier === 'side', `cell-1=${s1.screencast?.tier}`);

  check('页面无 JS 报错', errs.length === 0, errs.slice(0, 3).join(' || '));
  hud.close();
} catch (e) {
  check('测试执行', false, String((e && e.stack) || e));
} finally {
  // 收尾：还原两格视口与档位
  try { await post('/api/cell/cell-1/viewport', { width: null }); await post('/api/cell/cell-2/viewport', { width: null }); await post('/api/tier', { main: null }); } catch {}
  try { proc && proc.kill(); } catch {}
  await sleep(400);
  try { fs.rmSync(DIR, { recursive: true, force: true }); } catch {}
}

const failed = results.filter((r) => !r.ok);
console.log(`\n==== ${results.length - failed.length}/${results.length} 通过 ====`);
process.exit(failed.length ? 1 : 0);
