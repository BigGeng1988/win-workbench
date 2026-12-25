// 视口"自动适配格框"自检（服务端 fit 接口 + headless HUD + 真实格子，只读操作：移动/滚动/不改页面内容）
// 用法: node tools/ui-fit-test.mjs
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { CDP, sleep } from '../lib/cdp.mjs';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const HUD_PORT = 9243;
const BASE = 'http://127.0.0.1:8788';
const DIR = path.resolve('.tmp', 'ui-fit-' + Date.now());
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

async function streamFrames(cellId, ms = 2400, maxFrames = 4) {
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
  // ---------- A. 服务端 fit 接口 ----------
  const c2 = await cellOf('cell-2');
  check('cell-2 在线且已记录自然视口', c2.state === 'online' && !!c2.naturalWidth, `nat=${c2.naturalWidth} vp=${c2.viewport.w}×${c2.viewport.h} mode=${c2.vpMode}`);

  let r = await post('/api/cell/cell-2/fit', { width: 520, height: 380 });
  await sleep(350);
  let inner = JSON.parse(await cellEval(9233, `JSON.stringify({iw:innerWidth,ih:innerHeight,cw:document.documentElement.clientWidth,mq:matchMedia('(max-width: 576px)').matches})`));
  check('fit 520×380：接口返回 + 页面 CSS 视口真的变成 520×380 并触发窄屏断点',
    r.ok && r.vpMode === 'fit' && r.viewport.w === 520 && r.viewport.h === 380 && inner.iw === 520 && inner.ih === 380 && inner.mq === true,
    `resp=${JSON.stringify(r.viewport)} page=${JSON.stringify(inner)}`);
  let st = await cellOf('cell-2');
  check('fit 后 status：vpMode=fit、fitBox=520×380、输入用视口同步更新', st.vpMode === 'fit' && st.fitBox?.w === 520 && st.fitBox?.h === 380 && st.viewport.w === 520, `vp=${st.viewport.w}×${st.viewport.h}`);

  const f = await streamFrames('cell-2', 2400, 4);
  const fr = f.length ? f[f.length - 1] : null;
  check('适配帧 1:1：投屏帧宽 = 视口宽 520（缩略档 640 上限内不裁不放大）', !!fr && fr.w === 520 && fr.h === 380, fr ? `帧 ${fr.w}×${fr.h} ${fr.bytes}B` : '无帧');

  await cellEval(9233, `window.__mm=[];document.addEventListener('mousemove',e=>window.__mm.push([e.clientX,e.clientY]),true);true`);
  await input('cell-2', { t: 'mouse', a: 'move', fx: 0.5, fy: 0.5 });
  await sleep(220);
  const mm = JSON.parse(await cellEval(9233, `JSON.stringify(window.__mm[window.__mm.length-1]||null)`));
  check('适配后输入坐标按格框视口换算（0.5,0.5 → 260,190）', !!mm && Math.abs(mm[0] - 260) <= 1 && Math.abs(mm[1] - 190) <= 1, JSON.stringify(mm));

  r = await post('/api/cell/cell-2/viewport', { width: 390 });
  await sleep(300);
  st = await cellOf('cell-2');
  check('手动微调（Ctrl+滚轮等效）→ vpMode=manual、宽 390、高为自然高', r.ok && st.vpMode === 'manual' && st.viewport.w === 390 && st.viewport.h > 500, `vp=${st.viewport.w}×${st.viewport.h} mode=${st.vpMode}`);

  r = await post('/api/cell/cell-2/fit', { width: 520, height: 380 });
  await sleep(300);
  st = await cellOf('cell-2');
  check('再发 fit → 回到适配格框 520×380', r.ok && st.vpMode === 'fit' && st.viewport.w === 520 && st.viewport.h === 380, `vp=${st.viewport.w}×${st.viewport.h} mode=${st.vpMode}`);

  // 边界
  r = await post('/api/cell/cell-2/fit', { width: 100, height: 50 });
  check('fit 尺寸夹到下限 160×120', r.ok && r.viewport.w === 160 && r.viewport.h === 120, `${r.viewport?.w}×${r.viewport?.h}`);

  // ---------- B. HUD 端到端：自动适配格框 ----------
  proc = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${HUD_PORT}`, `--user-data-dir=${DIR}`, '--window-size=1500,900', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-timer-throttling', 'about:blank'], { stdio: 'ignore' });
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
  await hud.send('Emulation.setDeviceMetricsOverride', { width: 1500, height: 900, deviceScaleFactor: 1, mobile: false });
  await hud.send('Page.navigate', { url: `${BASE}/` });
  for (let i = 0; i < 60; i++) { await sleep(200); try { if (await ev(`document.querySelectorAll('.cell[data-cell]').length`) >= 6) break; } catch {} }
  await sleep(2200);

  const boxOf = (id) => ev(`(() => { const s = document.querySelector('.cell[data-cell="${id}"] .screen'); return { w: Math.round(s.clientWidth), h: Math.round(s.clientHeight) }; })()`);

  // 六格均等：cell-2 视口应等于它的格框（约 480×330）
  let box = await boxOf('cell-2');
  st = await cellOf('cell-2');
  check('HUD 六格均等：cell-2 页面视口自动适配成它的格框大小',
    st.vpMode === 'fit' && Math.abs(st.viewport.w - box.w) <= 2 && Math.abs(st.viewport.h - box.h) <= 4,
    `格框 ${box.w}×${box.h} · 视口 ${st.viewport.w}×${st.viewport.h} · mode=${st.vpMode}`);
  let gi = JSON.parse(await cellEval(9233, `JSON.stringify({iw:innerWidth,ih:innerHeight})`));
  check('HUD 适配后格内页面 innerWidth/Height = 格框（无缩放、无黑边）', Math.abs(gi.iw - box.w) <= 2 && Math.abs(gi.ih - box.h) <= 4, JSON.stringify(gi));

  // 其他在线格也应适配
  const box3 = await boxOf('cell-3');
  const st3 = await cellOf('cell-3');
  check('HUD 同步适配其他格（cell-3）', st3.vpMode === 'fit' && Math.abs(st3.viewport.w - box3.w) <= 2 && Math.abs(st3.viewport.h - box3.h) <= 4,
    `格框 ${box3.w}×${box3.h} · 视口 ${st3.viewport.w}×${st3.viewport.h}`);

  // 双击 cell-2 标题放大 → 主格变大：视口自动跟着变大 + 切高清档
  await ev(`document.querySelector('.cell[data-cell="cell-2"] .cell-head').dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true })); true`);
  await sleep(2000);
  const boxBig = await boxOf('cell-2');
  st = await cellOf('cell-2');
  check('HUD 双击放大：主格格框变大 → 视口自动跟着变大（≥1000 宽）+ 切高清档',
    st.vpMode === 'fit' && Math.abs(st.viewport.w - boxBig.w) <= 2 && Math.abs(st.viewport.h - boxBig.h) <= 4 && st.viewport.w >= 1000 && st.screencast?.tier === 'main',
    `格框 ${boxBig.w}×${boxBig.h} · 视口 ${st.viewport.w}×${st.viewport.h} · 档=${st.screencast?.tier}`);
  const bigFrame = await streamFrames('cell-2', 2400, 4);
  const bf = bigFrame.length ? bigFrame[bigFrame.length - 1] : null;
  check('放大后帧分辨率跟视口 1:1（≈主格宽，不糊）', !!bf && Math.abs(bf.w - boxBig.w) <= 3 && Math.abs(bf.h - boxBig.h) <= 4, bf ? `帧 ${bf.w}×${bf.h}（格框 ${boxBig.w}×${boxBig.h}）` : '无帧');

  // Esc 回六格 → 视口自动缩回小格框
  await ev(`document.activeElement && document.activeElement.blur && document.activeElement.blur(); document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true })); true`);
  await sleep(2000);
  const boxBack = await boxOf('cell-2');
  st = await cellOf('cell-2');
  check('HUD 回六格：视口自动缩回六格格框大小 + 回缩略档',
    st.vpMode === 'fit' && Math.abs(st.viewport.w - boxBack.w) <= 2 && Math.abs(st.viewport.h - boxBack.h) <= 4 && st.screencast?.tier === 'side',
    `格框 ${boxBack.w}×${boxBack.h} · 视口 ${st.viewport.w}×${st.viewport.h} · 档=${st.screencast?.tier}`);

  // 手动微调（Ctrl+加号）→ manual；放大/布局变化不再被覆盖；Ctrl+0 → 回适配格框
  await ev(`document.querySelector('.cell[data-cell="cell-2"]').focus(); true`);
  const key = (code, k) => ev(`(() => { const e = new KeyboardEvent('keydown', { code: ${JSON.stringify(code)}, key: ${JSON.stringify(k)}, ctrlKey: true, bubbles: true, cancelable: true }); document.activeElement.dispatchEvent(e); return e.defaultPrevented; })()`);
  const prevented = await key('Equal', '=');
  await sleep(800);
  st = await cellOf('cell-2');
  const manualW = st.viewport.w;
  check('HUD Ctrl+加号 → 该格进入手动模式（不再自动适配）', prevented === true && st.vpMode === 'manual' && manualW < boxBack.w + 1, `vp=${st.viewport.w}×${st.viewport.h} mode=${st.vpMode} (格框宽 ${boxBack.w})`);

  await ev(`document.querySelector('.cell[data-cell="cell-2"]').focus(); true`);
  await key('Digit0', '0');
  await sleep(900);
  st = await cellOf('cell-2');
  check('HUD Ctrl+0 → 回到适配格框', st.vpMode === 'fit' && Math.abs(st.viewport.w - boxBack.w) <= 2 && Math.abs(st.viewport.h - boxBack.h) <= 4, `vp=${st.viewport.w}×${st.viewport.h} mode=${st.vpMode}`);

  const statsTxt = await ev(`document.querySelector('.cell[data-cell="cell-2"] .cell-stats').textContent`);
  check('状态条显示「适配」与视口尺寸', statsTxt.includes(`${boxBack.w}×`) && statsTxt.includes('适配'), statsTxt);

  check('页面无 JS 报错', errs.length === 0, errs.slice(0, 3).join(' || '));
  hud.close();
} catch (e) {
  check('测试执行', false, String((e && e.stack) || e));
} finally {
  try { proc && proc.kill(); } catch {}
  await sleep(400);
  try { fs.rmSync(DIR, { recursive: true, force: true }); } catch {}
}

const failed = results.filter((r) => !r.ok);
console.log(`\n==== ${results.length - failed.length}/${results.length} 通过 ====`);
process.exit(failed.length ? 1 : 0);
