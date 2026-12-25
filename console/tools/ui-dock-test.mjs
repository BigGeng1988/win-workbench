// 小格停靠（上/下/左/右）+ 拖动换边 + 持久化 的 UI 自检（headless Chrome，port 9241）
// 用法: node tools/ui-dock-test.mjs
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { CDP, sleep } from '../lib/cdp.mjs';

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PORT = 9241;
const BASE = 'http://127.0.0.1:8788';
const DIR = path.resolve('.tmp', 'ui-dock-' + Date.now());
fs.mkdirSync(DIR, { recursive: true });

const results = [];
const check = (name, ok, detail = '') => { results.push({ name, ok }); console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}  ${detail}`); };

const proc = spawn(CHROME, [
  '--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${DIR}`,
  '--window-size=1600,950', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check',
  '--disable-extensions', '--disable-background-timer-throttling', 'about:blank',
], { stdio: 'ignore' });

async function waitPort() {
  for (let i = 0; i < 60; i++) {
    try { const r = await fetch(`http://127.0.0.1:${PORT}/json/version`); if (r.ok) return; } catch {}
    await sleep(200);
  }
  throw new Error('headless chrome 端口未就绪');
}

try {
  await waitPort();
  const targets = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
  const page = targets.find((t) => t.type === 'page');
  const c = new CDP(page.webSocketDebuggerUrl);
  await c.open();
  const errors = [];
  c.on((m) => {
    if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.exception?.description || m.params.exceptionDetails?.text || 'exception');
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map((a) => a.value || a.description || '').join(' '));
  });
  const ev = async (expr) => {
    const r = await c.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error('eval: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result?.value;
  };
  await c.send('Page.enable');
  await c.send('Runtime.enable');
  await c.send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 950, deviceScaleFactor: 1, mobile: false });

  const load = async () => {
    await c.send('Page.navigate', { url: `${BASE}/` });
    for (let i = 0; i < 60; i++) {
      await sleep(200);
      try { if (await ev(`document.querySelectorAll('.cell').length`) === 6) break; } catch {}
    }
    await sleep(900);
  };

  const geo = () => ev(`(() => {
    const g = document.getElementById('grid').getBoundingClientRect();
    const cells = [...document.querySelectorAll('.cell')].map((el) => {
      const r = el.getBoundingClientRect();
      return { id: el.className, main: el.classList.contains('main'), side: el.classList.contains('side'),
               x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom };
    });
    return { g: { x: g.left, y: g.top, w: g.width, h: g.height, r: g.right, b: g.bottom }, dock: document.getElementById('grid').dataset.dock, cells };
  })()`);

  const overlap = (a, b) => !(a.r <= b.x + 0.5 || b.r <= a.x + 0.5 || a.b <= b.y + 0.5 || b.b <= a.y + 0.5);
  const near = (a, b, tol = 2) => Math.abs(a - b) <= tol;

  await load();
  await ev(`localStorage.removeItem('hud.dock'); localStorage.removeItem('hud.focusRatio'); true`);
  await load();

  // 进入放大模式
  await ev(`document.getElementById('btnLayout').click(); true`);
  await sleep(600);
  let G = await geo();
  check('六格 → 放大模式：1 主格 + 5 小格', G.cells.filter((x) => x.main).length === 1 && G.cells.filter((x) => x.side).length === 5, `dock=${G.dock}`);

  // 逐一验证四个停靠位
  for (const dock of ['bottom', 'top', 'left', 'right']) {
    await ev(`document.querySelector('#dockGroup [data-dock="${dock}"]').click(); true`);
    await sleep(650);
    const g = await geo();
    const gx = g.g;
    const main = g.cells.find((x) => x.main);
    const sides = g.cells.filter((x) => x.side);
    const horiz = dock === 'bottom' || dock === 'top';
    let ok = true; const det = [];
    if (g.dock !== dock) { ok = false; det.push('dataset=' + g.dock); }
    if (horiz) {
      if (!near(main.w, gx.w - 20)) { ok = false; det.push(`主格宽 ${main.w.toFixed(1)} != ${(gx.w - 20).toFixed(1)}`); }
      const sameRow = sides.every((s) => near(s.y, sides[0].y));
      const sameH = sides.every((s) => near(s.h, sides[0].h));
      const sorted = [...sides].sort((a, b) => a.x - b.x);
      const gapsOk = sorted.every((s, i) => i === 0 || near(s.x - (sorted[i - 1].x + sorted[i - 1].w), 10));
      const spanOk = near(sorted[0].x, gx.x + 10) && near(sorted[sorted.length - 1].r, gx.r - 10);
      const adjOk = dock === 'bottom' ? near(main.b + 10, sides[0].y) && near(sides[0].b, gx.b - 10) && near(main.y, gx.y + 10)
                                      : near(sides[0].b + 10, main.y) && near(main.b, gx.b - 10) && near(sides[0].y, gx.y + 10);
      const noOverlap = !overlap(main, sides[0]);
      if (!(sameRow && sameH && gapsOk && spanOk && adjOk && noOverlap)) { ok = false; det.push(`row=${sameRow} h=${sameH} gaps=${gapsOk} span=${spanOk} adj=${adjOk} noOv=${noOverlap}`); }
      det.push(`主 ${main.w.toFixed(0)}×${main.h.toFixed(0)} @(${main.x.toFixed(0)},${main.y.toFixed(0)}) 小格 ${sides[0].w.toFixed(0)}×${sides[0].h.toFixed(0)} @y=${sides[0].y.toFixed(0)}`);
    } else {
      if (!near(main.h, gx.h - 20)) { ok = false; det.push(`主格高 ${main.h.toFixed(1)} != ${(gx.h - 20).toFixed(1)}`); }
      const sameCol = sides.every((s) => near(s.x, sides[0].x));
      const sameW = sides.every((s) => near(s.w, sides[0].w));
      const sorted = [...sides].sort((a, b) => a.y - b.y);
      const gapsOk = sorted.every((s, i) => i === 0 || near(s.y - (sorted[i - 1].y + sorted[i - 1].h), 10));
      const spanOk = near(sorted[0].y, gx.y + 10) && near(sorted[sorted.length - 1].b, gx.b - 10);
      const adjOk = dock === 'left' ? near(sides[0].r + 10, main.x) && near(main.r, gx.r - 10) && near(sides[0].x, gx.x + 10)
                                    : near(main.x, gx.x + 10) && near(main.r + 10, sides[0].x) && near(sides[0].r, gx.r - 10);
      const noOverlap = !overlap(main, sides[0]);
      if (!(sameCol && sameW && gapsOk && spanOk && adjOk && noOverlap)) { ok = false; det.push(`col=${sameCol} w=${sameW} gaps=${gapsOk} span=${spanOk} adj=${adjOk} noOv=${noOverlap}`); }
      det.push(`主 ${main.w.toFixed(0)}×${main.h.toFixed(0)} @(${main.x.toFixed(0)},${main.y.toFixed(0)}) 小格 ${sides[0].w.toFixed(0)}×${sides[0].h.toFixed(0)} @x=${sides[0].x.toFixed(0)}`);
    }
    check(`停靠「${dock}」几何正确`, ok, det.join(' | '));
  }

  // 拖动小格标题 → 拖到底边 → 变 bottom
  await sleep(500);
  const head = await ev(`(() => { const el = document.querySelector('.cell.side .cell-head'); const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
  const gx = (await geo()).g;
  const tx = gx.x + gx.w / 2, ty = gx.b - 24;
  const mouse = (type, x, y, extra = {}) => c.send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1, ...extra });
  await mouse('mouseMoved', head.x, head.y, { button: 'none', clickCount: 0 });
  await mouse('mousePressed', head.x, head.y, { buttons: 1 });
  for (let i = 1; i <= 8; i++) await mouse('mouseMoved', head.x + (tx - head.x) * i / 8, head.y + (ty - head.y) * i / 8, { buttons: 1 });
  await sleep(120);
  const zonesVisible = await ev(`!document.getElementById('dockZones').hidden && document.querySelector('.dock-zone[data-side="bottom"]').classList.contains('active')`);
  check('拖动中：显示四边停靠区且「下」高亮', zonesVisible === true, `zones=${zonesVisible}`);
  await mouse('mouseReleased', tx, ty, { buttons: 0 });
  await sleep(700);
  let g2 = await geo();
  let ls = await ev(`localStorage.getItem('hud.dock')`);
  const main2 = g2.cells.find((x) => x.main);
  check('拖到底边 → 小格改停下方（主格满宽）', g2.dock === 'bottom' && ls === 'bottom' && near(main2.w, gx.w - 20) && g2.cells.filter((x) => x.side).length === 5,
    `dock=${g2.dock} ls=${ls} main.w=${main2.w.toFixed(0)} sides=${g2.cells.filter((x) => x.side).length}`);
  check('拖动后：停靠区已隐藏', (await ev(`document.getElementById('dockZones').hidden`)) === true);

  // 拖回右边
  const head2 = await ev(`(() => { const el = document.querySelector('.cell.side .cell-head'); const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
  await mouse('mouseMoved', head2.x, head2.y, { button: 'none', clickCount: 0 });
  await mouse('mousePressed', head2.x, head2.y, { buttons: 1 });
  for (let i = 1; i <= 8; i++) await mouse('mouseMoved', head2.x + (gx.r - 18 - head2.x) * i / 8, head2.y + (gx.y + gx.h / 2 - head2.y) * i / 8, { buttons: 1 });
  await sleep(100);
  await mouse('mouseReleased', gx.r - 18, gx.y + gx.h / 2, { buttons: 0 });
  await sleep(700);
  g2 = await geo();
  check('拖到右边 → 回到右侧停靠', g2.dock === 'right', `dock=${g2.dock}`);

  // 小格上滚轮切主格（下方停靠时也生效）
  await ev(`document.querySelector('#dockGroup [data-dock="bottom"]').click(); true`);
  await sleep(600);
  const before = await ev(`document.querySelector('.cell.main').querySelector('.cell-name').textContent`);
  const sideCanvas = await ev(`(() => { const el = document.querySelector('.cell.side .screen'); const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
  await c.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: sideCanvas.x, y: sideCanvas.y, deltaX: 0, deltaY: 120 });
  await sleep(500);
  const after = await ev(`document.querySelector('.cell.main').querySelector('.cell-name').textContent`);
  check('下方停靠时：小格滚轮可切主格', before !== after, `${before} → ${after}`);

  // 刷新后停靠位保留（localStorage），点放大恢复 bottom
  await load();
  await ev(`document.getElementById('btnLayout').click(); true`);
  await sleep(650);
  const g3 = await geo();
  const main3 = g3.cells.find((x) => x.main);
  check('刷新后停靠位保持（下方）', g3.dock === 'bottom' && near(main3.w, g3.g.w - 20), `dock=${g3.dock} main.w=${main3.w.toFixed(0)}`);

  // 回到六格均等：无 main/side 类，data-dock 清空
  await ev(`document.getElementById('btnLayout').click(); true`);
  await sleep(550);
  const g4 = await geo();
  check('回六格均等：主/小格类清除、3×2 均匀', g4.cells.every((x) => !x.main && !x.side) && g4.cells.filter((x) => x.side).length === 0 && g4.dock === '', `dock="${g4.dock}"`);

  check('页面无 JS 报错', errors.length === 0, errors.slice(0, 3).join(' || '));

  // 还原默认（right），供用户打开时是右侧
  await ev(`localStorage.setItem('hud.dock','right'); true`);
  c.close();
} catch (e) {
  check('测试执行', false, String(e && e.stack || e));
} finally {
  try { proc.kill(); } catch {}
  await sleep(400);
  try { fs.rmSync(DIR, { recursive: true, force: true }); } catch {}
}

const failed = results.filter((r) => !r.ok);
console.log(`\n==== ${results.length - failed.length}/${results.length} 通过 ====`);
process.exit(failed.length ? 1 : 0);
