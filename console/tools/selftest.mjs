// 中控台 Phase 1 自检脚本：验证投屏帧流、点击/滚轮/键盘转发、状态接口
// 用法: node tools/selftest.mjs [cellId]   默认 cell-1
import { CDP, sleep } from '../lib/cdp.mjs';

const BASE = 'http://127.0.0.1:8788';
const CELL = process.argv[2] || 'cell-1';
const PORT = { 'cell-1': 9232, 'cell-2': 9233 }[CELL] || 9232;

const results = [];
function check(name, ok, detail) {
  results.push({ name, ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}  ${detail || ''}`);
}

async function status() {
  return await (await fetch(`${BASE}/api/status`)).json();
}
async function input(payload) {
  const r = await fetch(`${BASE}/api/input/${CELL}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return await r.json();
}

async function connectCell(port) {
  const pages = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).filter((p) => p.type === 'page');
  const c = new CDP(pages[0].webSocketDebuggerUrl);
  await c.open();
  return c;
}
async function ev(c, expr) {
  const r = await c.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text);
  return r.result?.value;
}

// 读取帧流 ms 毫秒，返回 { bytes, frames }（协议：4 字节大端长度 + JPEG）
async function readStream(cell, ms) {
  let bytes = 0, frames = 0, buf = Buffer.alloc(0);
  const res = await fetch(`${BASE}/stream/${cell}`);
  const reader = res.body.getReader();
  const t0 = Date.now();
  try {
    while (Date.now() - t0 < ms) {
      const left = ms - (Date.now() - t0);
      const r = await Promise.race([
        reader.read(),
        new Promise((resolve) => setTimeout(() => resolve({ timeout: true }), left + 30)),
      ]);
      if (r.timeout || r.done) break;
      bytes += r.value.length;
      buf = Buffer.concat([buf, Buffer.from(r.value)]);
      while (buf.length >= 4) {
        const len = buf.readUInt32BE(0);
        if (len > 5_000_000) { buf = Buffer.alloc(0); break; }
        if (buf.length < 4 + len) break;
        if (buf[4] === 0xff && buf[5] === 0xd8) frames++;
        buf = buf.subarray(4 + len);
      }
    }
  } catch {}
  try { await reader.cancel(); } catch {}
  return { bytes, frames };
}

const c = await connectCell(PORT);
await c.send('Page.enable');
await c.send('Runtime.enable');

// 1) 状态接口
const st0 = await status();
const cell0 = st0.cells.find((x) => x.id === CELL);
check('状态接口：格子 online', cell0?.state === 'online', `state=${cell0?.state} level=${cell0?.level} label=${cell0?.label}`);
check('六格布局：3×2（6 个格子定义）', st0.cells.length === 6, `cells=${st0.cells.length}`);

// 2) 打开自检页
await c.send('Page.navigate', { url: `${BASE}/selftest.html` });
for (let i = 0; i < 40; i++) {
  await sleep(200);
  try { if ((await ev(c, 'document.readyState')) === 'complete') break; } catch {}
}
await sleep(600);
await ev(c, 'window.scrollTo(0,0)');
await sleep(300);
const ready = await ev(c, 'document.title');
check('格子页面加载自检页', ready === '中控台自检页', `title=${ready}`);

const vp = await ev(c, 'JSON.stringify({w:innerWidth,h:innerHeight})').then(JSON.parse);
const centerOf = async (sel) => {
  const r = await ev(c, `(()=>{const r=document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2}})()`);
  return { fx: r.x / vp.w, fy: r.y / vp.h };
};

// 3) 点击转发：btnA +1
let p = await centerOf('#btnA');
await input({ t: 'mouse', a: 'down', fx: p.fx, fy: p.fy, button: 'left', clickCount: 1 });
await sleep(60);
await input({ t: 'mouse', a: 'up', fx: p.fx, fy: p.fy, button: 'left', clickCount: 1 });
await sleep(300);
let clicks = await ev(c, 'window.__test.clicks');
check('点击转发（btnA 点一次 +1）', clicks === 1, `clicks=${clicks}`);

// 4) 点击转发：btnB +10
p = await centerOf('#btnB');
await input({ t: 'mouse', a: 'down', fx: p.fx, fy: p.fy, button: 'left', clickCount: 1 });
await sleep(60);
await input({ t: 'mouse', a: 'up', fx: p.fx, fy: p.fy, button: 'left', clickCount: 1 });
await sleep(300);
clicks = await ev(c, 'window.__test.clicks');
check('点击转发（btnB 点一次 +10）', clicks === 11, `clicks=${clicks}`);

// 5) 写入 30 天持久 cookie（用于登录保持验证）
p = await centerOf('#btnCookie');
await input({ t: 'mouse', a: 'down', fx: p.fx, fy: p.fy, button: 'left', clickCount: 1 });
await sleep(60);
await input({ t: 'mouse', a: 'up', fx: p.fx, fy: p.fy, button: 'left', clickCount: 1 });
await sleep(300);
const cookie1 = await ev(c, 'document.cookie');
check('写入持久 Cookie', /cell_persist=ok-\d+/.test(cookie1), cookie1);

// 6) 键盘：点输入框 → 输入文本 → 退格
p = await centerOf('#inp');
await input({ t: 'mouse', a: 'down', fx: p.fx, fy: p.fy, button: 'left', clickCount: 1 });
await sleep(60);
await input({ t: 'mouse', a: 'up', fx: p.fx, fy: p.fy, button: 'left', clickCount: 1 });
await sleep(250);
await input({ t: 'text', text: 'hello' });
await sleep(200);
await input({ t: 'text', text: '中文测试' });
await sleep(250);
let val = await ev(c, 'document.querySelector("#inp").value');
check('键盘转发：insertText（英文+中文）', val === 'hello中文测试', `value=${val}`);
await input({ t: 'key', a: 'down', key: 'Backspace', code: 'Backspace', vk: 8, modifiers: 0 });
await sleep(50);
await input({ t: 'key', a: 'up', key: 'Backspace', code: 'Backspace', vk: 8, modifiers: 0 });
await sleep(250);
val = await ev(c, 'document.querySelector("#inp").value');
check('键盘转发：特殊键 Backspace', val === 'hello中文测', `value=${val}`);

// 7) 滚轮转发
p = { fx: 0.5, fy: 0.6 };
for (let i = 0; i < 6; i++) {
  await input({ t: 'wheel', fx: p.fx, fy: p.fy, dx: 0, dy: 300 });
  await sleep(90);
}
await sleep(400);
const sy = await ev(c, 'Math.round(window.scrollY)');
check('滚轮转发（滚动 6×300px）', sy > 500, `scrollY=${sy}`);

// 8) 帧流：静止 vs 滚动中
await sleep(1200);
const idle = await readStream(CELL, 2200);
check('静止画面不推帧（省 CPU）', idle.frames <= 1, `2.2s 内新帧=${idle.frames} bytes=${idle.bytes}`);

let done = false;
const scrollTask = (async () => {
  let dir = 1;
  for (let i = 0; i < 40 && !done; i++) {
    await input({ t: 'wheel', fx: 0.5, fy: 0.5, dx: 0, dy: 120 * dir });
    if (i % 8 === 7) dir *= -1;
    await sleep(80);
  }
})();
const active = await readStream(CELL, 2400);
done = true;
await scrollTask;
await sleep(300);
const st1 = await status();
const cell1 = st1.cells.find((x) => x.id === CELL);
check('滚动时持续推帧（投屏实时）', active.frames >= 8, `2.4s 内新帧=${active.frames} bytes=${active.bytes} status.fps=${cell1.fps}`);

// 9) 清理：回到原始站点
await c.send('Page.navigate', { url: cell0.startUrl });
await sleep(1500);
const st2 = await status();
const cell2 = st2.cells.find((x) => x.id === CELL);
check('状态探测：导航后 URL/标题刷新', cell2.url.startsWith('http') && !!cell2.title, `${cell2.title} | ${cell2.url.slice(0, 80)}`);

c.close();
const failed = results.filter((r) => !r.ok);
console.log(`\n==== ${results.length - failed.length}/${results.length} 通过 ====`);
process.exit(failed.length ? 1 : 0);
