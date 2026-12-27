#!/usr/bin/env node
// 首次运行自动生成 config.json（不覆盖已有文件）
// - profileRoot 默认放到仓库旁的 profiles/（已被 .gitignore 忽略），不写系统盘
// - chromePath 自动探测常见安装位置；找不到则保留示例值，提示手动改
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const examplePath = path.join(ROOT, 'config.example.json');
const configPath = path.join(ROOT, 'config.json');

if (fs.existsSync(configPath)) {
  console.log('[init-config] config.json 已存在，跳过生成');
  process.exit(0);
}

const cfg = JSON.parse(fs.readFileSync(examplePath, 'utf8'));
const profileRoot = path.resolve(ROOT, '..', 'profiles');
cfg.profileRoot = profileRoot;
for (const c of cfg.cells || []) {
  c.profileDir = path.join(profileRoot, c.id);
}

const join = path.win32.join;
const candidates = [
  process.env.CHROME_PATH,
  join('C:', 'Program Files', 'Google', 'Chrome', 'Application', 'chrome.exe'),
  join('C:', 'Program Files (x86)', 'Google', 'Chrome', 'Application', 'chrome.exe'),
  process.env.LOCALAPPDATA ? join(process.env.LOCALAPPDATA, 'Google', 'Chrome', 'Application', 'chrome.exe') : null,
].filter(Boolean);
const found = candidates.find((p) => fs.existsSync(p));
if (found) cfg.chromePath = found;

fs.writeFileSync(configPath, JSON.stringify(cfg, null, 2) + '\n', 'utf8');
console.log('[init-config] 已生成 config.json');
console.log('  Chrome  :', cfg.chromePath, found ? '' : '（未自动找到，请手动改 chromePath）');
console.log('  Profiles:', cfg.profileRoot);
console.log('  格子数  :', (cfg.cells || []).length, '（可编辑 config.json 改名称 / 起始页 / 端口）');
