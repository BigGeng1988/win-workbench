// HUD 视口适配 / 对账 / 桌面宽切换 回归自检（内置假服务端 + headless HUD，全程不碰真实格子、不碰真实中控台服务）
// 用法: node tools/ui-fit-reconcile-test.mjs
import { spawn } from 'node:child_process';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { CDP, sleep } from '../lib/cdp.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PUB = path.join(ROOT, 'public');
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const MOCK_PORT = 8791;
const HUD_PORT = 9245;
const MOCK = `http://127.0.0.1:${MOCK_PORT}`;
const DIR = path.join(ROOT, '.tmp', 'hud-test-' + Date.now());
fs.mkdirSync(DIR, { recursive: true });

// ---------- 假服务端（只实现 HUD 用到的接口；不写 state.json、不连任何格子） ----------
const CELL_IDS = ['cell-2', 'cell-3', 'cell-4', 'cell-5', 'cell-6', 'cell-1', 'cell-7'];
const NAT = { w: 1280, h: 800 };
const fits = [];   // { id, width, height, force }
const vps = [];    // { id, natural, width }
const tiers = [];  // { main }
const mstate = {};
for (const id of CELL_IDS) mstate[id] = { fit: { w: 320, h: 200 }, vp: { w: 320, h: 200 }, mode: 'fit' };
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8' };
const json = (res, o) => { const b = Buffer.from(JSON.stringify(o)); res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'Content-Length': b.length }); res.end(b); };
const readBody = (req) => new Promise((ok) => { let b = ''; req.on('data', (d) => (b += d)); req.on('end', () => { let j = {}; try { j = JSON.parse(b || '{}'); } catch {} ok(j); }); });
const mock = http.createServer(async (req, res) => {
  const u = new URL(req.url, 'http://x');
  const p = u.pathname;
  const send = (fp) => fs.readFile(fp, (err, buf) => {
    if (err) { res.writeHead(404); return res.end('nf'); }
    res.writeHead(200, { 'Content-Type': MIME[path.extname(fp)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
    res.end(buf);
  });
  if (req.method === 'GET' && (p === '/' || p === '/index.html')) return send(path.join(PUB, 'index.html'));
  if (req.method === 'GET' && (p === '/app.js' || p === '/style.css' || p === '/selftest.html')) return send(path.join(PUB, p.slice(1)));
  if (req.method === 'GET' && p === '/api/status') {
    return json(res, {
      now: Date.now(), server: { port: MOCK_PORT, uptimeSec: 1 },
      cells: CELL_IDS.map((id, i) => ({
        id, name: '格' + id, enabled: true, pinned: true, port: 9300 + i, profileDir: '', startUrl: 'https://example.com/',
        state: 'online', error: '', browser: 'Chrome/159', url: 'https://example.com/', title: 'Example', loginState: 'session',
        level: 'green', autoLevel: 'green', label: '页面正常', manual: null, fps: 0, frameSeq: 1,
        viewport: mstate[id].vp, vpMode: mstate[id].mode, fitBox: mstate[id].fit, framePx: mstate[id].vp,
        emulatedWidth: mstate[id].vp.w, naturalWidth: NAT.w, naturalHeight: NAT.h, dsf: 1,
        screencast: { tier: 'side', maxWidth: 640, quality: 60 }, lastFrameAgeMs: 0, clients: 0,
      })),
    });
  }
  if (req.method === 'GET' && p === '/stream-all') { res.writeHead(200, { 'Content-Type': 'application/octet-stream' }); req.on('close', () => {}); return; }
  if (req.method === 'POST' && p === '/api/tier') { const j = await readBody(req); tiers.push({ main: j.main }); return json(res, { ok: true, main: j.main || null }); }
  let m = p.match(/^\/api\/cell\/([\w-]+)\/fit$/);
  if (req.method === 'POST' && m) {
    const j = await readBody(req); const id = m[1];
    const w = Math.max(160, Math.min(4000, Math.round(Number(j.width))));
    const h = Math.max(120, Math.min(3000, Math.round(Number(j.height))));
    fits.push({ id, width: Math.round(Number(j.width)), height: Math.round(Number(j.height)), force: !!j.force });
    mstate[id] = { fit: { w, h }, vp: { w, h }, mode: 'fit' };
    return json(res, { ok: true, viewport: { w, h }, vpMode: 'fit', fitBox: { w, h }, naturalWidth: NAT.w, dsf: 1 });
  }
  m = p.match(/^\/api\/cell\/([\w-]+)\/viewport$/);
  if (req.method === 'POST' && m) {
    const j = await readBody(req); const id = m[1];
    vps.push({ id, natural: j.natural === true, width: j.width });
    if (j.natural === true || j.mode === 'natural') mstate[id] = { ...mstate[id], vp: { ...NAT }, mode: 'natural' };
    else if (j.width == null) mstate[id] = { ...mstate[id], vp: { ...mstate[id].fit }, mode: 'fit' };
    else { const w = Math.max(160, Math.min(NAT.w, Math.round(Number(j.width)))); mstate[id] = { ...mstate[id], vp: { w, h: NAT.h }, mode: 'manual' }; }
    const s = mstate[id];
    return json(res, { ok: true, viewport: s.vp, vpMode: s.mode, fitBox: s.fit, naturalWidth: NAT.w, dsf: 1 });
  }
  if (req.method === 'POST' && p === '/__set') {
    const j = await readBody(req);
    if (j.id && mstate[j.id]) mstate[j.id] = { fit: j.fit || mstate[j.id].fit, vp: j.vp || mstate[j.id].vp, mode: j.mode || mstate[j.id].mode };
    if (j.resetFits) fits.length = 0;
    if (j.resetVps) vps.length = 0;
    if (j.resetTiers) tiers.length = 0;
    return json(res, { ok: true });
  }
  if (req.method === 'GET' && p === '/__fits') return json(res, { fits, vps, tiers });
  res.writeHead(404); res.end('nf');
});
await new Promise((ok) => mock.listen(MOCK_PORT, '127.0.0.1', ok));

// ---------- 测试 ----------
const results = [];
const check = (name, ok, detail = '') => { results.push({ name, ok }); console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}  ${detail}`); };
const getFits = async () => (await (await fetch(MOCK + '/__fits')).json());
const postMock = (p, body) => fetch(MOCK + p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) }).then((r) => r.json());
const statusOf = async (id) => (await (await fetch(MOCK + '/api/status')).json()).cells.find((c) => c.id === id);

let proc = null;
try {
  proc = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${HUD_PORT}`, `--user-data-dir=${DIR}`, '--window-size=728,990', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-timer-throttling', 'about:blank'], { stdio: 'ignore' });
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
  await hud.send('Emulation.setDeviceMetricsOverride', { width: 728, height: 990, deviceScaleFactor: 1, mobile: false });
  await hud.send('Page.navigate', { url: `${MOCK}/` });
  for (let i = 0; i < 60; i++) { await sleep(200); try { if (await ev(`document.querySelectorAll('.cell[data-cell]').length`) === 7) break; } catch {} }
  await sleep(2600);
  const boxOf = (id) => ev(`(() => { const s = document.querySelector('.cell[data-cell="${id}"] .screen'); return { w: Math.round(s.clientWidth), h: Math.round(s.clientHeight) }; })()`);
  const inSync = async (id, tol = 2) => {
    const box = await boxOf(id);
    const st = await statusOf(id);
    const ew = Math.max(160, box.w), eh = Math.max(120, box.h);
    return { box, st, ok: st.vpMode === 'fit' && Math.abs(st.viewport.w - ew) <= tol && Math.abs(st.viewport.h - eh) <= tol };
  };

  // 1) 首次加载：各在线格自动适配到自己的格框（1:1）
  let ok = true; const detail = [];
  for (const id of ['cell-1', 'cell-2', 'cell-6']) {
    const r = await inSync(id);
    detail.push(`${id} 框${r.box.w}×${r.box.h} 视口${r.st.viewport.w}×${r.st.viewport.h}`);
    if (!r.ok) ok = false;
  }
  check('首次加载：HUD 自动把所有格视口适配成格框（1:1）', ok, detail.join(' | '));

  // 2) 双击标题放大 cell-1 → 格框变大，视口自动跟随 + 切主格高清档
  await postMock('/__set', { resetFits: true, resetTiers: true });
  await ev(`document.querySelector('.cell[data-cell="cell-1"] .cell-head').dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true })); true`);
  await sleep(1800);
  let r = await inSync('cell-1');
  const f2 = await getFits();
  check('双击放大主格：格框变大（>500 宽）→ 视口自动跟到新格框 + 切 main 档',
    r.ok && r.box.w > 500 && r.st.viewport.w === r.box.w && f2.tiers.some((t) => t.main === 'cell-1'),
    `格框 ${r.box.w}×${r.box.h} · 视口 ${r.st.viewport.w}×${r.st.viewport.h} · tier ${JSON.stringify(f2.tiers)}`);

  // 3) 回归：服务端 fitBox 卡在旧尺寸（511×770），格框已是新尺寸 → 1.2s 内自动对账补发 fit
  const box1 = await boxOf('cell-1');
  await postMock('/__set', { id: 'cell-1', fit: { w: 511, h: 770 }, vp: { w: 511, h: 770 }, mode: 'fit', resetFits: true });
  await sleep(2300);
  const f1 = await getFits();
  const s1 = await statusOf('cell-1');
  const healed = f1.fits.some((f) => f.id === 'cell-1' && f.width === box1.w && f.height === box1.h);
  check('服务端 fitBox 卡在旧尺寸 → 对账自动补发 fit，视口追平格框', healed && s1.fitBox.w === box1.w && s1.fitBox.h === box1.h && s1.viewport.w === box1.w,
    `格框 ${box1.w}×${box1.h} · 补发 ${JSON.stringify(f1.fits.map((f) => f.id + ':' + f.width + 'x' + f.height))} · 现 fitBox ${s1.fitBox.w}×${s1.fitBox.h}`);

  // 4) 主格底栏按钮「适配 1:1」→ 切「桌面宽」（natural：1280×800）
  await postMock('/__set', { resetFits: true, resetVps: true });
  const btnTxt = await ev(`document.querySelector('.cell[data-cell="cell-1"] .btn-vp').textContent`);
  await ev(`document.querySelector('.cell[data-cell="cell-1"] .btn-vp').click(); true`);
  await sleep(1000);
  let fv = await getFits();
  let sd = await statusOf('cell-1');
  check('主格底栏「适配 1:1」按钮 → 切桌面宽（natural 1280×800）',
    btnTxt === '适配 1:1' && fv.vps.some((v) => v.id === 'cell-1' && v.natural === true) && sd.vpMode === 'natural' && sd.viewport.w === 1280,
    `按钮=${btnTxt} · vps=${JSON.stringify(fv.vps)} · 现 ${sd.vpMode} ${sd.viewport.w}×${sd.viewport.h}`);

  // 5) 桌面宽模式下改窗口大小 → 不被自动适配覆盖
  await postMock('/__set', { resetFits: true });
  await hud.send('Emulation.setDeviceMetricsOverride', { width: 800, height: 1010, deviceScaleFactor: 1, mobile: false });
  await sleep(2200);
  fv = await getFits();
  sd = await statusOf('cell-1');
  check('桌面宽模式下窗口缩放：不自动改回适配（保持 natural 1280）',
    sd.vpMode === 'natural' && sd.viewport.w === 1280 && !fv.fits.some((f) => f.id === 'cell-1'),
    `mode=${sd.vpMode} vp=${sd.viewport.w}×${sd.viewport.h} · cell-1 fit 请求 ${JSON.stringify(fv.fits.filter((f) => f.id === 'cell-1'))}`);

  // 6) 再点一次按钮 → 回适配格框
  await postMock('/__set', { resetFits: true });
  const btnTxt2 = await ev(`document.querySelector('.cell[data-cell="cell-1"] .btn-vp').textContent`);
  await ev(`document.querySelector('.cell[data-cell="cell-1"] .btn-vp').click(); true`);
  await sleep(1200);
  r = await inSync('cell-1');
  check('再点「桌面宽」→ 回到适配格框，视口=当前格框', btnTxt2 === '桌面宽' && r.ok,
    `按钮=${btnTxt2} · 格框 ${r.box.w}×${r.box.h} · 视口 ${r.st.viewport.w}×${r.st.viewport.h} mode=${r.st.vpMode}`);

  // 7) Esc 回六格：视口自动缩回小格框
  await postMock('/__set', { resetFits: true });
  await ev(`document.activeElement && document.activeElement.blur && document.activeElement.blur(); document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true })); true`);
  await sleep(1900);
  r = await inSync('cell-1', 3);
  check('Esc 回六格：主格视口自动缩回六格小框', r.ok && r.st.viewport.w < 400,
    `格框 ${r.box.w}×${r.box.h} · 视口 ${r.st.viewport.w}×${r.st.viewport.h}`);

  // 8) 六格均等时每格有 ⤢ 放大按钮，点一下 → 放大该格为主格
  const en = await ev(`(() => { const b = document.querySelector('.cell[data-cell="cell-2"] .btn-enlarge'); return { txt: b.textContent, disp: getComputedStyle(b).display }; })()`);
  await ev(`document.querySelector('.cell[data-cell="cell-2"] .btn-enlarge').click(); true`);
  await sleep(1900);
  r = await inSync('cell-2');
  check('六格均等显示 ⤢ 按钮；点一下把该格放大为主格并自动适配', en.disp !== 'none' && r.ok && r.box.w > 500,
    `按钮 ${JSON.stringify(en)} · 格框 ${r.box.w}×${r.box.h} · 视口 ${r.st.viewport.w}×${r.st.viewport.h}`);

  check('页面无 JS 报错', errs.length === 0, errs.slice(0, 3).join(' || '));
  hud.close();
} catch (e) {
  check('测试执行', false, String((e && e.stack) || e));
} finally {
  try { proc && proc.kill(); } catch {}
  await sleep(300);
  try { fs.rmSync(DIR, { recursive: true, force: true }); } catch {}
  try { mock.close(); } catch {}
}
const failed = results.filter((x) => !x.ok);
console.log(`\n==== ${results.length - failed.length}/${results.length} 通过 ====`);
process.exit(failed.length ? 1 : 0);
