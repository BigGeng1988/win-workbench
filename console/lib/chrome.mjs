// Chrome 格子实例的启动 / 检测 / 关闭（全部零依赖）
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import fs from 'node:fs';
import path from 'node:path';
import { CDP, cdpVersion, cdpPages, sleep } from './cdp.mjs';

export function loadConfig(rootDir) {
  const cfg = JSON.parse(fs.readFileSync(path.join(rootDir, 'config.json'), 'utf8'));
  return cfg;
}

export async function isAlive(port, timeout = 1200) {
  try {
    const v = await cdpVersion(port, { timeout });
    return v && v.Browser ? v : null;
  } catch {
    return null;
  }
}

export function cellArgs(cfg, cell) {
  const size = cfg.windowSize || '1280,860';
  const pos = cfg.windowPosition || '-32000,-32000';
  const args = [
    `--remote-debugging-port=${cell.port}`,
    `--user-data-dir=${cell.profileDir}`,
    `--window-size=${size}`,
    `--window-position=${pos}`,
    '--lang=zh-CN',
    // 注意：不要加 --no-first-run —— 实测 Chrome 159 带这个参数时"继续浏览上次的内容"不生效，
    // 会话 Cookie（部分电商站点的登录态就是会话级）会在重启时丢失。首启 intro 页由 ensureMainPage 兜底导航。
    '--no-default-browser-check',
    '--disable-backgrounding-occluded-windows',
    '--disable-renderer-backgrounding',
    '--disable-background-timer-throttling',
    '--disable-features=CalculateNativeWinOcclusion',
    '--disable-crash-reporter',
    `--crash-dumps-dir=${path.join(cell.profileDir, 'Crashpad')}`,
  ];
  // 需要访问境外站点的格子可单独配代理：cell.proxy 或 config.proxy
  // 例：http://127.0.0.1:7993（本机 UniClash 混合端口）或 socks5://127.0.0.1:7993；留空=直连
  const proxy = cell.proxy || cfg.proxy || '';
  if (proxy) args.push(`--proxy-server=${proxy}`);
  // 不再在命令行里传 startUrl：开启"继续浏览上次的内容"后由 Chrome 恢复上次页签（连同会话 Cookie），
  // 没有可恢复的会话时由 ensureMainPage 把空白页/首启页导航到 startUrl。
  return args;
}

// 通过 WMI Win32_Process.Create 启动 Chrome：进程挂在 WmiPrvSE 下，
// 不属于当前 node/终端进程树（也不在 WorkBuddy 任务的 Job 里），
// 所以停掉中控台服务 / 关掉终端时，格子 Chrome 仍继续在后台运行。
function quoteArg(a) {
  return /[\s"]/.test(a) ? '"' + a.replace(/"/g, '\\"') + '"' : a;
}

// 通过 WMI Win32_Process.Create 启动任意命令行：进程挂在 WmiPrvSE 下，不在当前 node/终端/WorkBuddy 的 Job 里
// （格子 Chrome、中控台服务自己都用它拉起 → 关掉 WorkBuddy/终端不会把它们带走）
export function launchDetachedCmd(cmdLine) {
  const ps = [
    "$ErrorActionPreference='Stop'",
    `$cmd = '${cmdLine.replace(/'/g, "''")}'`,
    '$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd }',
    'if ($r.ReturnValue -ne 0) { Write-Output ("FAIL:" + $r.ReturnValue); exit 1 }',
    'Write-Output ("OK:" + $r.ProcessId)',
  ].join('; ');
  const r = spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', ps], {
    encoding: 'utf8',
    timeout: 15000,
    windowsHide: true,
  });
  const out = ((r.stdout || '') + (r.stderr || '')).trim();
  if (r.status !== 0 || !/OK:\d+/.test(out)) throw new Error('WMI 启动失败: ' + out.slice(0, 300));
  return Number(out.match(/OK:(\d+)/)[1]);
}

function launchViaWmi(chromePath, args) {
  const cmdLine = [quoteArg(chromePath), ...args.map(quoteArg)].join(' ');
  // WMI 创建：Chrome 挂在 WmiPrvSE 下，不在 node/终端进程树里，停服务不会带走格子
  return launchDetachedCmd(cmdLine);
}

// 启动前记录用户当前前台窗口，启动后若被格子 Chrome 抢走就还回去
function getForegroundHwnd() {
  try {
    const script = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'tools', 'fg-get.ps1');
    const r = spawnSync('powershell.exe', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', script], { encoding: 'utf8', timeout: 8000, windowsHide: true });
    const m = (r.stdout || '').match(/\d+/);
    return m ? Number(m[0]) : 0;
  } catch { return 0; }
}

function restoreForeground(prevHwnd) {
  if (!prevHwnd) return;
  try {
    const script = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'tools', 'fg-restore.ps1');
    spawnSync('powershell.exe', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', script, '-PrevHwnd', String(prevHwnd)], { encoding: 'utf8', timeout: 8000, windowsHide: true });
  } catch {}
}

function parseBounds(cfg) {
  const [px, py] = (cfg.windowPosition || '-32000,-32000').split(',').map(Number);
  const [w, h] = (cfg.windowSize || '1280,860').split(',').map(Number);
  return { px, py, w, h };
}

// Chrome 会把上次退出时的窗口位置存进 profile，重开时可能无视 --window-position 恢复到屏幕内。
// 这里在启动前把 Preferences 里的 window_placement 改成屏外，尽量不闪一下。
function patchProfileWindowPlacement(cell, cfg) {
  const prefPath = path.join(cell.profileDir, 'Default', 'Preferences');
  if (!fs.existsSync(prefPath)) return;
  try {
    const { px, py, w, h } = parseBounds(cfg);
    const p = JSON.parse(fs.readFileSync(prefPath, 'utf8'));
    p.browser = p.browser || {};
    p.browser.window_placement = {
      left: px, top: py, right: px + w, bottom: py + h,
      maximized: false,
      work_area_left: 0, work_area_top: 0, work_area_right: 1920, work_area_bottom: 1040,
    };
    // 继续浏览上次的内容：重启时恢复上次页签 + 会话 Cookie（部分电商站点登录态靠它）
    p.session = p.session || {};
    p.session.restore_on_startup = 1;
    p.profile = p.profile || {};
    p.profile.exit_type = 'Normal';
    p.profile.exited_cleanly = true;
    fs.writeFileSync(prefPath, JSON.stringify(p));
  } catch {}
  // Local State 里标记首启已完成，尽量别弹 chrome://intro
  try {
    const lsPath = path.join(cell.profileDir, 'Local State');
    if (fs.existsSync(lsPath)) {
      const ls = JSON.parse(fs.readFileSync(lsPath, 'utf8'));
      ls.browser = ls.browser || {};
      ls.browser.first_run_finished = true;
      fs.writeFileSync(lsPath, JSON.stringify(ls));
    }
  } catch {}
}

// 选"主页面"：优先本格子域名（如 myseller.taobao.com / mail.qq.com），跳过中控台自身页面与空白页
export function pickMainPage(pages, cell, cfg) {
  const consolePort = String(cfg?.port || 8788);
  let want = '';
  try { want = new URL(cell.startUrl || '').hostname.replace(/^www\./, ''); } catch {}
  const score = (p) => {
    const u = p?.url || '';
    if (!u || u === 'about:blank') return -1;
    if (u.startsWith('chrome://')) return 0;
    try {
      const x = new URL(u);
      if (x.hostname === '127.0.0.1' && x.port === consolePort) return -1;
      const h = x.hostname.replace(/^www\./, '');
      if (want && (h === want || h.endsWith('.' + want) || want.endsWith('.' + h))) return 3;
      return 1;
    } catch { return 0; }
  };
  return [...pages].sort((a, b) => score(b) - score(a))[0] || null;
}

// 启动后整理页签：关掉中控台自身页/空白页；若只剩首启页/新标签页，就导航到 startUrl
async function ensureMainPage(cfg, cell, { forceNav = false } = {}) {
  let pages = [];
  for (let i = 0; i < 15; i++) {
    try { pages = (await cdpPages(cell.port)).filter((p) => p.type === 'page'); } catch { pages = []; }
    if (pages.length) break;
    await sleep(300);
  }
  if (!pages.length) return;
  const consolePort = String(cfg?.port || 8788);
  for (const p of pages) {
    const u = p.url || '';
    const junk = u === 'about:blank' || u.startsWith(`http://127.0.0.1:${consolePort}`);
    if (junk && pages.length > 1) {
      try { await fetch(`http://127.0.0.1:${cell.port}/json/close/${p.id}`); } catch {}
      pages = pages.filter((x) => x.id !== p.id);
    }
  }
  const main = pickMainPage(pages, cell, cfg);
  const mainUrl = main?.url || '';
  const needNav = forceNav || !main || mainUrl === '' || mainUrl.startsWith('chrome://') || mainUrl === 'about:blank';
  if (needNav && cell.startUrl && main) {
    try {
      const c = new CDP(main.webSocketDebuggerUrl, { timeout: 5000 });
      await c.open();
      await c.send('Page.enable');
      await c.send('Page.navigate', { url: cell.startUrl });
      c.close();
      await sleep(600);
    } catch {}
  }
}

const SNAPSHOT_NAME = 'cookie-snapshot.json';

// 部分电商站点的登录态有一半是会话级 Cookie（cookie2/unb/_tb_token_ 等），
// Chrome 的"继续浏览上次的内容"实测在 159 上并不会把会话 Cookie 带到下次启动。
// 方案：在线时把 Cookie 快照写入 profile 目录，启动时在页面加载前用 CDP 回填。
// 只保存"看起来已登录"的状态，避免把登录页的 Cookie 覆盖掉上一份好的快照。
export async function saveCookieSnapshot(port, cell) {
  try {
    const pages = (await cdpPages(port)).filter((p) => p.type === 'page');
    if (!pages.length) return 0;
    const c = new CDP(pages[0].webSocketDebuggerUrl, { timeout: 4000 });
    await c.open();
    let ok = false;
    try {
      const r = await c.send('Runtime.evaluate', {
        expression: `location.href + ' | ' + document.title`,
        returnByValue: true,
      });
      const s = String(r?.result?.value || '');
      ok = !/(loginmyseller|passport|\/login|signin|sign-in|登录|登錄|安全验证|验证码)/i.test(s);
      if (!ok) return 0;
      const cr = await c.send('Network.getAllCookies');
      const cookies = cr.cookies || [];
      const file = path.join(cell.profileDir, SNAPSHOT_NAME);
      fs.writeFileSync(file, JSON.stringify({ savedAt: Date.now(), cookies }));
      return cookies.length;
    } finally {
      c.close();
    }
  } catch {
    return 0;
  }
}

export async function restoreCookieSnapshot(port, cell) {
  try {
    const file = path.join(cell.profileDir, SNAPSHOT_NAME);
    if (!fs.existsSync(file)) return 0;
    const snap = JSON.parse(fs.readFileSync(file, 'utf8'));
    const nowSec = Date.now() / 1000;
    const cookies = (snap.cookies || [])
      .filter((x) => x && x.name && !(x.expires > 0 && x.expires < nowSec))
      .map((x) => {
        const o = { name: x.name, value: x.value, domain: x.domain, path: x.path || '/', secure: !!x.secure, httpOnly: !!x.httpOnly };
        if (x.expires > 0) o.expires = x.expires;
        if (x.sameSite && /^(Strict|Lax|None)$/.test(x.sameSite)) o.sameSite = x.sameSite;
        if (x.partitionKey) o.partitionKey = x.partitionKey;
        return o;
      });
    if (!cookies.length) return 0;
    let pages = [];
    for (let i = 0; i < 12; i++) {
      try { pages = (await cdpPages(port)).filter((p) => p.type === 'page'); } catch { pages = []; }
      if (pages.length) break;
      await sleep(300);
    }
    if (!pages.length) return 0;
    const c = new CDP(pages[0].webSocketDebuggerUrl, { timeout: 5000 });
    await c.open();
    let n = 0;
    try {
      try {
        await c.send('Network.setCookies', { cookies });
        n = cookies.length;
      } catch {
        // 有分区/奇怪的 Cookie 时整批会被拒：退回逐条写，失败的单条跳过
        for (const ck of cookies) {
          try {
            await c.send('Network.setCookies', { cookies: [ck] });
            n++;
          } catch {}
        }
      }
    } finally {
      c.close();
    }
    return n;
  } catch {
    return 0;
  }
}

// 通过 CDP 把窗口强制挪到屏外（恢复 normal 状态 + 设置坐标）
export async function enforceOffscreenOn(c, targetId, cfg) {
  const { px, py, w, h } = parseBounds(cfg);
  const win = await c.send('Browser.getWindowForTarget', { targetId });
  const b = win.bounds || {};
  if (b.left === px && b.top === py && b.windowState === 'normal') return false;
  if (b.windowState && b.windowState !== 'normal') {
    await c.send('Browser.setWindowBounds', { windowId: win.windowId, bounds: { windowState: 'normal' } });
  }
  await c.send('Browser.setWindowBounds', { windowId: win.windowId, bounds: { left: px, top: py, width: w, height: h } });
  return true;
}

export async function moveWindowOffscreen(cfg, port) {
  try {
    const pages = (await cdpPages(port)).filter((p) => p.type === 'page');
    if (!pages.length) return false;
    const c = new CDP(pages[0].webSocketDebuggerUrl, { timeout: 4000 });
    await c.open();
    try {
      return await enforceOffscreenOn(c, pages[0].id, cfg);
    } finally {
      c.close();
    }
  } catch {
    return false;
  }
}

export async function launchCell(cfg, cell, { timeoutMs = 20000 } = {}) {
  const chromePath = cfg.chromePath;
  if (!fs.existsSync(chromePath)) throw new Error('未找到 Chrome: ' + chromePath);
  fs.mkdirSync(cell.profileDir, { recursive: true });
  patchProfileWindowPlacement(cell, cfg);

  const prevFg = getForegroundHwnd();
  const args = cellArgs(cfg, cell);
  // WMI 拉起偶发失败（实测空输出/瞬间拒绝，多发生在连续拉多个 Chrome 时）：重试最多 3 次；
  // 若上一次其实已创建成功，重复拉起会因同 user-data-dir 单实例而直接转交给已开实例，无副作用。
  let wmiOk = false, wmiErr = null;
  for (let attempt = 1; attempt <= 3 && !wmiOk; attempt++) {
    try { launchViaWmi(chromePath, args); wmiOk = true; }
    catch (e) { wmiErr = e; if (attempt < 3) await sleep(1000); }
  }
  if (!wmiOk) { restoreForeground(prevFg); throw wmiErr; }

  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    await sleep(400);
    const v = await isAlive(cell.port, 1000);
    if (v) {
      // 先把上次保存的 Cookie 快照回填，再整理页签（回填成功则刷新到 startUrl 拿到已登录页面）
      let restored = 0;
      try { restored = await restoreCookieSnapshot(cell.port, cell); } catch {}
      try { await ensureMainPage(cfg, cell, { forceNav: restored > 0 }); } catch {}
      await moveWindowOffscreen(cfg, cell.port);
      restoreForeground(prevFg);
      return { launched: true, browser: v.Browser, ms: Date.now() - t0 };
    }
  }
  restoreForeground(prevFg);
  throw new Error(`Chrome 已拉起但端口 ${cell.port} 在 ${timeoutMs}ms 内未就绪（${cell.id}）`);
}

export async function ensureCell(cfg, cell) {
  const v = await isAlive(cell.port);
  if (v) {
    // 已在运行也顺手校正一次窗口位置（防止被系统/恢复逻辑挪回屏幕内）
    await moveWindowOffscreen(cfg, cell.port);
    return { launched: false, browser: v.Browser };
  }
  return await launchCell(cfg, cell);
}

export async function closeCell(cell, { timeoutMs = 6000 } = {}) {
  const v = await isAlive(cell.port);
  if (!v) return { closed: false, reason: 'not running' };
  // 关之前先存一份 Cookie 快照（只存已登录状态），下次启动回填会话 Cookie
  try { await saveCookieSnapshot(cell.port, cell); } catch {}
  try {
    const c = new CDP(v.webSocketDebuggerUrl, { timeout: 3000 });
    await c.open();
    // Browser.close 会让 Chrome 优雅退出：落盘 cookie / localStorage 后进程结束
    c.send('Browser.close').catch(() => {});
    const t0 = Date.now();
    while (Date.now() - t0 < timeoutMs) {
      await sleep(350);
      if (!(await isAlive(cell.port, 500))) return { closed: true };
    }
    c.close();
    return { closed: false, reason: 'timeout waiting exit' };
  } catch (e) {
    return { closed: false, reason: String(e.message || e) };
  }
}

export async function cellInfo(port) {
  const v = await isAlive(port);
  if (!v) return { alive: false };
  let pages = [];
  try {
    pages = (await cdpPages(port)).filter((p) => p.type === 'page');
  } catch {}
  const p = pages[0] || null;
  return { alive: true, browser: v.Browser, title: p?.title || '', url: p?.url || '' };
}
