#!/usr/bin/env node
// Chrome 六格中控台 · 启动器
// 用法:
//   node start.mjs up [--cells cell-1,cell-2]   拉起格子 Chrome + 启动中控台服务（前台常驻）
//   node start.mjs ensure [--cells ...]         只拉起格子 Chrome（不开服务）
//   node start.mjs down                          优雅关闭所有格子 Chrome（不碰用户自己的 Chrome）
//   node start.mjs status                        查看各格端口 / 页面

import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadConfig, ensureCell, closeCell, cellInfo, isAlive } from './lib/chrome.mjs';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const cfg = loadConfig(ROOT);

const argv = process.argv.slice(2);
const cmd = (argv[0] || 'up').toLowerCase();
const cellsFlagIdx = argv.indexOf('--cells');
const onlyCells = cellsFlagIdx >= 0 && argv[cellsFlagIdx + 1]
  ? argv[cellsFlagIdx + 1].split(',').map((s) => s.trim()).filter(Boolean)
  : null;

// 默认只拉起「常驻（pinned）」格子；--cells 可指定任意格（含按需/轮换位）
const pinnedOnly = !onlyCells;
const targets = cfg.cells.filter((c) => (onlyCells ? onlyCells.includes(c.id) : c.enabled && c.pinned !== false));

function log(...a) { console.log(`[${new Date().toLocaleTimeString('zh-CN', { hour12: false })}]`, ...a); }

if (cmd === 'up' || cmd === 'ensure') {
  if (!targets.length) {
    console.error(pinnedOnly ? '没有常驻（pinned=true）的格子；用 --cells cell-1,cell-2 指定' : '没有匹配的格子');
    process.exit(1);
  }
  for (const cell of targets) {
    try {
      const r = await ensureCell(cfg, cell);
      log(`${cell.id} ${cell.name} 端口 ${cell.port} ${r.launched ? '已启动' : '已在运行'} (${r.browser})`);
    } catch (e) {
      console.error(`${cell.id} 启动失败: ${e.message}`);
      process.exitCode = 1;
    }
  }
  if (cmd === 'ensure') process.exit(process.exitCode || 0);

  const { startConsole } = await import('./server.mjs');
  const srv = await startConsole(cfg, ROOT);
  log(`中控台已就绪: http://${cfg.console.host}:${srv.port}/  （Ctrl+C 只停服务，格子 Chrome 继续在后台；用 node start.mjs down 关闭格子）`);
} else if (cmd === 'down') {
  const all = onlyCells ? cfg.cells.filter((c) => onlyCells.includes(c.id)) : cfg.cells;
  for (const cell of all) {
    const r = await closeCell(cell);
    log(`${cell.id} ${cell.name}: ${r.closed ? '已关闭' : '未运行/未关闭(' + (r.reason || '') + ')'}`);
  }
} else if (cmd === 'status') {
  for (const cell of cfg.cells) {
    const info = await cellInfo(cell.port);
    if (info.alive) log(`${cell.id} ${cell.name}${cell.pinned ? ' [常驻]' : ' [按需]'} :${cell.port} 在线 | ${info.title || '(无标题)'} | ${info.url}`);
    else log(`${cell.id} ${cell.name}${cell.pinned ? ' [常驻]' : ' [按需]'} :${cell.port} ${cell.enabled ? '离线' : '占位（未启用）'}`);
  }
} else {
  console.log('用法: node start.mjs <up|ensure|down|status> [--cells cell-1,cell-2]');
}
