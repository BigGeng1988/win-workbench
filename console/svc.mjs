#!/usr/bin/env node
// 中控台服务入口（给 WMI 分离拉起用：进程挂在 WmiPrvSE 下，不随 WorkBuddy/终端/工具会话退出）
// 做三件事：
//   1) 把 console.log / console.error / 未捕获异常 全部追加写进 server.log（WMI 起的进程没有终端，stdout 会丢）
//   2) 拉起常驻（pinned）格子 Chrome（已在跑就跳过；单个失败不影响其他格）
//   3) 启动中控台 HTTP 服务（127.0.0.1:8788）
// 手动直接跑也可以：node svc.mjs

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const LOG = path.join(ROOT, 'server.log');
const ts = () => new Date().toLocaleTimeString('zh-CN', { hour12: false });
function append(...a) {
  const line = `[${ts()}] ` + a.map((x) => (typeof x === 'string' ? x : (x && x.stack) || String(x))).join(' ');
  try { fs.appendFileSync(LOG, line + '\r\n'); } catch {}
}
console.log = (...a) => append(...a);
console.error = (...a) => append('[ERR]', ...a);
console.warn = (...a) => append('[WARN]', ...a);
process.on('uncaughtException', (e) => append('[uncaught]', e));
process.on('unhandledRejection', (e) => append('[unhandled]', e));
process.on('exit', (code) => append('[svc exit] code=' + code));

append(`svc 启动 pid=${process.pid} node=${process.version}`);

try {
  const { loadConfig, ensureCell } = await import('./lib/chrome.mjs');
  const cfg = loadConfig(ROOT);
  const targets = cfg.cells.filter((c) => c.enabled && c.pinned !== false);
  for (const cell of targets) {
    try {
      const r = await ensureCell(cfg, cell);
      console.log(`${cell.id} ${cell.name} 端口 ${cell.port} ${r.launched ? '已启动' : '已在运行'} (${r.browser})`);
    } catch (e) {
      console.error(`${cell.id} 启动失败: ${e.message}`);
    }
  }
  const { startConsole } = await import('./server.mjs');
  const srv = await startConsole(cfg, ROOT);
  console.log(`中控台已就绪: http://${cfg.console.host}:${srv.port}/  （停服务：结束本 node 进程即可，格子 Chrome 不受影响）`);
} catch (e) {
  append('[fatal]', e);
  process.exit(1);
}
