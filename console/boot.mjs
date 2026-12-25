#!/usr/bin/env node
// 中控台后台启动器（开机自启 / 静默拉起用）
// 用法: node boot.mjs [--detach] [--noshow]
//   --detach  立即派一个隐藏的分离副本干活，自己马上退出（给 HKCU\...\Run 用，避免黑窗久留）
//   --noshow  只起服务，不打开中控台窗口（注意用双横线；Git Bash 会把 /noshow 当路径转换）
//   1) 后台分离启动 `start.mjs up`（拉起常驻格子 Chrome + 服务 8788，日志追加到 server.log，不弹窗）
//   2) 轮询等 8788 就绪（最多 150s；冷启动 4 个格子 Chrome 实测约 80s）
//   3) 没有 /noshow 时，用 Chrome app 模式打开中控台页面
// 开机自启：HKCU\Software\Microsoft\Windows\CurrentVersion\Run 的 ZhongKongTai 值调用本文件。

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const SELF = fileURLToPath(import.meta.url);
const argv = process.argv.slice(2);
const NOSHOW = argv.includes('--noshow');
const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
// 固定用系统 Node（不依赖 WorkBuddy 自带 node 的路径，WorkBuddy 升级/换目录也不影响自启）
const NODE = fs.existsSync('C:\\Program Files\\nodejs\\node.exe') ? 'C:\\Program Files\\nodejs\\node.exe' : process.execPath;
const WAIT_SEC = 150;

function log(...a) {
  try { fs.appendFileSync(path.join(ROOT, 'boot.log'), `[${new Date().toLocaleString('zh-CN', { hour12: false })}] ${a.join(' ')}\r\n`); } catch {}
}

if (argv.includes('--detach')) {
  const out = fs.openSync(path.join(ROOT, 'boot.log'), 'a');
  const c = spawn(NODE, [SELF, ...argv.filter((a) => a !== '--detach')], {
    cwd: ROOT, detached: true, windowsHide: true, stdio: ['ignore', out, out],
  });
  c.unref();
  process.exit(0);
}

async function portReady() {
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), 1500);
    const r = await fetch('http://127.0.0.1:8788/api/status', { signal: ctl.signal });
    clearTimeout(t);
    return r.ok;
  } catch { return false; }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

if (await portReady()) {
  log('服务已在运行，跳过启动');
} else {
  // 优先用 WMI 拉起 svc.mjs（进程挂在 WmiPrvSE 下，WorkBuddy/终端/工具会话退出都不会带走它）；
  // WMI 不可用时退回 detached spawn（至少脱离当前进程树）。
  let started = false;
  try {
    const { launchDetachedCmd } = await import('./lib/chrome.mjs');
    const q = (s) => (/[\s"]/.test(s) ? '"' + s + '"' : s);
    const pid = launchDetachedCmd(`${q(NODE)} ${q(path.join(ROOT, 'svc.mjs'))}`);
    log('已用 WMI 拉起服务 svc.mjs pid=' + pid);
    started = true;
  } catch (e) {
    log('WMI 拉起失败，退回 detached spawn: ' + (e && e.message));
  }
  if (!started) {
    const out = fs.openSync(path.join(ROOT, 'server.log'), 'a');
    const child = spawn(NODE, ['svc.mjs'], {
      cwd: ROOT, detached: true, windowsHide: true, stdio: ['ignore', out, out],
    });
    child.unref();
    log('已后台启动 svc.mjs pid=' + child.pid);
  }
  let ok = false;
  for (let i = 0; i < WAIT_SEC; i++) {
    await sleep(1000);
    if (await portReady()) { ok = true; log(`服务就绪（${i + 1}s）`); break; }
  }
  if (!ok) { log(`等待 8788 超时（${WAIT_SEC}s）`); process.exit(1); }
}

if (!NOSHOW) {
  try {
    const c = spawn(CHROME, ['--app=http://127.0.0.1:8788/', '--window-position=40,40', '--window-size=1280,900'], { detached: true, stdio: 'ignore' });
    c.unref();
    log('已打开中控台窗口');
  } catch (e) { log('打开窗口失败: ' + e.message); }
}
process.exit(0);
