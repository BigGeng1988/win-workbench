// Chrome 多格中控台 · 本地服务（零依赖，Node 22+）
// - 每个启用格子一条 CDP 长连接：Page.startScreencast 收 JPEG 帧 → multipart/x-mixed-replace 推给页面 <img>
// - 页面点击 / 滚轮 / 键盘 → POST /api/input/:id → Input.dispatchMouseEvent / dispatchKeyEvent / insertText
// - 页面状态（URL/标题/登录态/灯色/帧率）→ GET /api/status

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { CDP, sleep, cdpPages } from './lib/cdp.mjs';
import { ensureCell, closeCell, isAlive, enforceOffscreenOn, pickMainPage, saveCookieSnapshot } from './lib/chrome.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.json': 'application/json; charset=utf-8',
};

function placeholderSvg(text) {
  return Buffer.from(
    `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="430" viewBox="0 0 640 430">` +
      `<rect width="640" height="430" fill="#101318"/>` +
      `<text x="320" y="215" fill="#5b6472" font-family="Microsoft YaHei, sans-serif" font-size="20" text-anchor="middle">${text}</text>` +
      `</svg>`
  );
}

class CellSession {
  constructor(cfg, cell) {
    this.cfg = cfg;
    this.cell = cell;
    this.id = cell.id;
    this.enabled = !!cell.enabled;
    this.pinned = !!cell.pinned;   // true=常驻（开机自动拉起、默认带图钉）；false=按需/轮换（用到再拉起）

    this.state = this.enabled ? 'offline' : 'placeholder';
    this.error = '';
    this.browser = '';

    this.url = cell.startUrl || '';
    this.title = '';
    this.loginState = 'unknown';
    this.autoLevel = this.enabled ? 'gray' : 'gray';
    this.autoLabel = this.enabled ? '未连接' : '占位（Phase 2 接入）';
    this.manualFlag = null;

    this.frame = {
      buf: null,
      meta: null,
      viewport: { w: 1280, h: 860 },
      seq: 0,
      fps: 0,
      lastFrameAt: 0,
      _frames: 0,
      _winStart: Date.now(),
    };
    this.clients = new Map(); // res -> { started }
    this.idx = 0;             // 格序号（/stream-all 帧头里的 1 字节序号）
    this.allRes = null;       // 全格合一流（/stream-all）的客户端集合，由 startConsole 注入
    this.cdp = null;
    this.connecting = false;
    this.probeTimer = null;
    this.retryTimer = null;
    this._placeholder = placeholderSvg(`${this.id} 正在连接…`);

    // 视口 / 清晰度
    this.vp = { w: 1280, h: 740 };     // 当前 CSS 视口（输入转发按它换算坐标）
    this.natural = null;               // 自然视口（Chrome 窗口原生内宽高，未仿真时）
    this.emu = null;                   // 当前设备指标覆盖 { width, height, dsf }
    this.savedW = null;                // 手动模式下的 CSS 视口宽（Ctrl+滚轮调出来的），来自 state.json 或用户调整
    this.fitBox = null;                // 适配模式下的格框尺寸 { w, h }：视口 = 格框本身，中控台里 1:1 显示不缩放
    this.vpMode = 'fit';               // 'fit'=跟随格框（默认，用户认可最舒服）| 'manual'=Ctrl+滚轮手动宽 | 'natural'=桌面宽（用户手动切：整页按比例缩小，保留桌面布局）
    this.lastFit = null;               // 最近一次 fit 记录 { at, reqW, reqH, w, h, clamped, ok, error }：排查"放大后没跟上"用
    this.tier = null;                  // 投屏档位：'main' 高清 / 'side' 缩略
    this.scParams = null;              // 当前已生效的投屏参数
    this._scChain = Promise.resolve();
  }

  start() {
    if (!this.enabled) return;
    this.connect();
  }

  log(...a) {
    if (process.env.CONSOLE_DEBUG) {
      console.log(`[${new Date().toLocaleTimeString('zh-CN', { hour12: false })}][${this.id}]`, ...a);
    }
  }

  scheduleRetry(ms = 3000) {
    if (!this.enabled || this.retryTimer) return;
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      this.connect();
    }, ms);
  }

  async connect() {
    if (!this.enabled || this.connecting || this.cdp) return;
    this.connecting = true;
    try {
      const v = await isAlive(this.cell.port, 1000);
      if (!v) {
        this.state = 'offline';
        this.error = this.pinned
          ? 'Chrome 未启动（点「启动」或运行 node start.mjs ensure）'
          : '非常驻（未启动）— 用到点 ▶ 拉起';
        this.scheduleRetry(3000);
        return;
      }
      let pages = [];
      try {
        pages = (await cdpPages(this.cell.port)).filter((p) => p.type === 'page');
      } catch {}
      let target = pickMainPage(pages, this.cell, this.cfg) || pages[0];
      if (!target) {
        const r = await fetch(`http://127.0.0.1:${this.cell.port}/json/new?about:blank`, { method: 'PUT' });
        target = await r.json();
      }
      const c = new CDP(target.webSocketDebuggerUrl, { timeout: 15000 });
      await c.open();
      this.cdp = c;
      this.browser = v.Browser || '';
      this.log('CDP attached', target.url, target.title);
      c.on((msg) => this.onEvent(msg));
      c.onClose(() => {
        if (this.cdp === c) {
          this.log('CDP closed');
          this.cdp = null;
          this.scParams = null;
          this.emu = null;
          this.stopProbe();
          this.state = 'offline';
          this.error = 'CDP 连接断开，重连中…';
          this.scheduleRetry(2500);
        }
      });
      await c.send('Page.enable');
      await c.send('Runtime.enable');
      // 屏外窗口会被 Chrome 判定为 hidden：仿真焦点 + 强制 active，页面才正常渲染、接收输入事件
      await c.send('Emulation.setFocusEmulationEnabled', { enabled: true });
      await c.send('Page.setWebLifecycleState', { state: 'active' });
      // 每次连上都校正窗口位置：防止 Chrome 按上次退出位置恢复到屏幕内抢焦点
      try {
        if (await enforceOffscreenOn(c, target.id, this.cfg)) this.log('window moved offscreen');
      } catch (e) { this.log('enforceOffscreen failed:', e.message); }
      this.scParams = null;
      // 1) 先清掉旧仿真再探测自然视口（重连时页面可能还留着上一轮的设备指标覆盖，不能把仿真尺寸当成自然尺寸）
      await c.send('Emulation.clearDeviceMetricsOverride').catch(() => {});
      this.emu = null;
      await this.probe().catch(() => {});
      // 2) 套用视口：适配模式 → 视口=格框（1:1 不缩放）；手动模式 → 用户调好的宽度；都没有 → 自然桌面宽
      if (this.vpMode === 'fit' && this.fitBox) {
        await this.applyFit(this.fitBox.w, this.fitBox.h, { noProbe: true }).catch((e) => this.log('applyFit failed:', e.message));
      } else if (this.vpMode === 'manual' && this.savedW) {
        await this.applyViewport(this.savedW, { noProbe: true }).catch((e) => this.log('applyViewport failed:', e.message));
      } else {
        // 桌面宽（natural）：清掉设备指标覆盖，用 Chrome 窗口自然视口（约 1280 宽，桌面布局，整页按比例缩小显示）
        await this.applyViewport(null, { noProbe: true, toNatural: true }).catch((e) => this.log('applyViewport failed:', e.message));
      }
      await this.probe().catch(() => {});
      // 3) 按档位开投屏（主格高清 / 小格缩略）
      await this.applyScreencast(this.tier || 'side');
      this.state = 'online';
      this.error = '';
      this.log('online, screencast started', JSON.stringify(this.scParams));
      this.startProbe();
    } catch (e) {
      this.error = String(e.message || e);
      this.state = 'offline';
      this.cdp = null;
      this.scheduleRetry(3500);
    } finally {
      this.connecting = false;
    }
  }

  onEvent(msg) {
    if (msg.method === 'Page.screencastFrame') {
      const { data, metadata, sessionId } = msg.params || {};
      if (this.cdp) this.cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
      if (!data) return;
      const buf = Buffer.from(data, 'base64');
      const f = this.frame;
      f.buf = buf;
      f.meta = metadata || null;
      f.seq++;
      f.lastFrameAt = Date.now();
      f._frames++;
      const now = Date.now();
      if (now - f._winStart >= 1000) {
        f.fps = Math.round((f._frames * 1000) / (now - f._winStart));
        f._frames = 0;
        f._winStart = now;
      }
      if (metadata && metadata.deviceWidth && metadata.deviceHeight) {
        f.viewport = { w: metadata.deviceWidth, h: metadata.deviceHeight };
      }
      this.broadcast(buf);
    } else if (msg.method === 'Page.frameNavigated' && msg.params?.frame && !msg.params.frame.parentId) {
      const u = msg.params.frame.url || '';
      if (u && u !== 'about:blank') this.url = u;
    }
  }

  // ------- 视口自适应（Ctrl+滚轮 / Ctrl+加号减号）与投屏清晰度 -------

  // width: CSS 像素宽；null 或 >= 自然宽 → 还原自然桌面视口。高度始终取自然高度
  // （等同把窗口拖窄/拖回原宽，页面按自身媒体查询响应式重排：窄到 < 高就是竖屏布局）
  // 注：实测 Chrome 的 screencast / captureScreenshot 都按 CSS 像素出图（DSF 不增加帧像素），
  //     所以这里固定 deviceScaleFactor=1；主格清晰度靠投屏档位 maxWidth 1600 + JPEG q84 保证。
  async applyViewport(width, opts = {}) {
    if (!this.cdp || this.cdp.closed) throw new Error('格子未连接');
    const nat = this.natural || this.vp || { w: 1280, h: 740 };
    let w = width == null ? null : Math.round(Number(width));
    if (!w || !isFinite(w) || w >= nat.w - 4) {
      // 还原：有格框就回"跟随格框"，没有就回自然桌面
      this.savedW = null;
      if (this.fitBox && opts.toNatural !== true) return await this.applyFit(this.fitBox.w, this.fitBox.h, opts);
      await this.cdp.send('Emulation.clearDeviceMetricsOverride').catch(() => {});
      this.emu = null;
      this.vpMode = 'natural';
      if (this.natural) this.vp = { w: this.natural.w, h: this.natural.h };
    } else {
      w = Math.max(320, Math.min(nat.w, w));
      const h = nat.h;
      if (this.emu && this.emu.width === w && this.emu.height === h) {
        this.savedW = w;
        this.vpMode = 'manual';
      } else {
        await this.cdp.send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false });
        this.emu = { width: w, height: h, dsf: 1 };
        this.savedW = w;
        this.vpMode = 'manual';
      }
    }
    if (!opts.noProbe) await this.probe().catch(() => {});
    this.log('viewport', this.vp.w, 'x', this.vp.h, this.emu ? `(emulated ${this.emu.width})` : '(natural)', `[${this.vpMode}]`);
    return this.viewInfo();
  }

  // 适配格框：视口宽高 = 中控台里这个格子画面区的实际 CSS 尺寸（等同把浏览器窗口拖成格框大小，页面自己响应式重排）
  // 帧像素 = 视口像素，画到 canvas 上 1:1，不放大不糊；主格放大时格框变大 → 视口跟着变大，回到桌面或更宽布局。
  async applyFit(width, height, opts = {}) {
    if (!this.cdp || this.cdp.closed) throw new Error('格子未连接');
    const reqW = Math.round(Number(width));
    const reqH = Math.round(Number(height));
    let w = reqW;
    let h = reqH;
    if (!isFinite(w) || !isFinite(h) || w <= 0 || h <= 0) throw new Error('格框尺寸无效');
    w = Math.max(160, Math.min(4000, w));
    h = Math.max(120, Math.min(3000, h));
    const fitRec = { at: Date.now(), reqW, reqH, w, h, clamped: w !== reqW || h !== reqH, force: !!opts.force, ok: true, error: '' };
    this.lastFit = fitRec;
    this.fitBox = { w, h };
    this.savedW = null;
    this.vpMode = 'fit';
    const cur = this.emu;
    if (!opts.force && cur && cur.width === w && cur.height === h && cur.dsf === 1) {
      this.vp = { w, h };
      return this.viewInfo();
    }
    try {
      await this.cdp.send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false });
    } catch (e) {
      fitRec.ok = false;
      fitRec.error = String(e.message || e);
      throw e;
    }
    this.emu = { width: w, height: h, dsf: 1 };
    this.vp = { w, h };   // 先记上，输入转发马上可用；probe 回来会再核对
    if (!opts.noProbe) await this.probe().catch(() => {});
    this.log('fit viewport', w, 'x', h);
    return this.viewInfo();
  }

  viewInfo() {
    const natW = this.natural?.w || null;
    return {
      vp: this.vp,
      viewport: this.vp,
      vpMode: this.vpMode,
      fitBox: this.fitBox,
      fitClamped: !!(this.lastFit && this.lastFit.clamped),
      emulatedWidth: this.emu && natW && this.emu.width < natW ? this.emu.width : null,
      naturalWidth: natW,
      naturalHeight: this.natural?.h || null,
      dsf: this.emu?.dsf ?? null,
    };
  }

  // 投屏档位：main=主格高清（大图高质），side=小格缩略（省 CPU/带宽）
  async applyScreencast(tier) {
    if (!this.cdp || this.cdp.closed) return;
    const sc = this.cfg.screencast || {};
    const preset = tier === 'main'
      ? { tier: 'main', quality: sc.mainQuality ?? 84, maxWidth: sc.mainMaxWidth ?? 1600, maxHeight: 0 }
      : { tier: 'side', quality: sc.quality ?? 60, maxWidth: sc.maxWidth ?? 640, maxHeight: sc.maxHeight ?? 480 };
    const cur = this.scParams;
    if (cur && cur.tier === preset.tier && cur.quality === preset.quality && cur.maxWidth === preset.maxWidth) return;
    const params = { format: sc.format || 'jpeg', quality: preset.quality, maxWidth: preset.maxWidth, everyNthFrame: sc.everyNthFrame ?? 1 };
    if (preset.maxHeight) params.maxHeight = preset.maxHeight;
    try {
      if (cur) { try { await this.cdp.send('Page.stopScreencast'); } catch {} }
      await this.cdp.send('Page.startScreencast', params);
      this.scParams = preset;
      this.log('screencast preset →', JSON.stringify(preset));
    } catch (e) {
      this.log('applyScreencast failed:', e.message);
    }
  }

  setTier(tier) {
    this.tier = tier || 'side';
    if (!this.cdp || this.cdp.closed) return;
    this._scChain = this._scChain.then(() => this.applyScreencast(this.tier)).catch(() => {});
  }

  // 二进制帧流：每帧 = 4 字节大端长度 + JPEG 原始字节（前端用 fetch+ReadableStream 解析后画到 canvas）
  // 不用 multipart/x-mixed-replace：Chrome 的 <img> 对"静止只有一帧"的 multipart 流不会解码显示
  writeFrame(res, buf) {
    const head = Buffer.allocUnsafe(4);
    head.writeUInt32BE(buf.length, 0);
    res.write(head);
    res.write(buf);
  }

  broadcast(buf) {
    if (this.clients.size) {
      for (const res of this.clients.keys()) {
        try {
          this.writeFrame(res, buf);
        } catch {
          this.clients.delete(res);
        }
      }
    }
    // 全格合一帧流：帧 = 4 字节大端长度(1+N) + 1 字节格序号 + JPEG
    // （HUD 只开 1 条流连接：Chrome 同一 host 最多 6 条 HTTP/1.1 连接，6 格各开一条会把连接池占满，别的 API 全被排队卡死）
    if (this.allRes && this.allRes.size) {
      const head = Buffer.allocUnsafe(5);
      head.writeUInt32BE(buf.length + 1, 0);
      head[4] = this.idx & 0xff;
      for (const res of this.allRes) {
        try {
          res.write(head);
          res.write(buf);
        } catch {
          this.allRes.delete(res);
        }
      }
    }
  }

  addStreamClient(req, res) {
    res.writeHead(200, {
      'Content-Type': 'application/octet-stream',
      'Cache-Control': 'no-cache, no-store, must-revalidate',
      Pragma: 'no-cache',
      Connection: 'keep-alive',
    });
    this.clients.set(res, {});
    this.log('stream client +1, total', this.clients.size, 'hasFrame', !!this.frame.buf);
    try {
      if (this.frame.buf) this.writeFrame(res, this.frame.buf);
    } catch {}
    const cleanup = (why) => {
      if (this.clients.delete(res)) this.log('stream client -1 (' + why + '), total', this.clients.size);
    };
    req.on('close', () => cleanup('req.close'));
    res.on('close', () => cleanup('res.close'));
    res.on('error', (e) => { cleanup('res.error ' + e.message); });
  }

  startProbe() {
    this.stopProbe();
    this.probeTimer = setInterval(() => this.probe().catch(() => {}), 2000);
  }

  stopProbe() {
    if (this.probeTimer) clearInterval(this.probeTimer);
    this.probeTimer = null;
  }

  classify(href, title) {
    const u = (href || '').toLowerCase();
    const s = `${u} ${(title || '').toLowerCase()}`;
    if (/(verify|captcha|seccheck|security[-_]?check|slider|滑块|安全验证|验证码|人机验证|身份验证)/.test(s)) {
      return { loginState: 'verify', level: 'red', label: '疑似验证码/风控 — 停手交用户' };
    }
    if (/(passport|login|signin|sign-in|\/sso|oauth|\/auth|member\/login|account\/login|登录|登錄|sign in|log in)/.test(s)) {
      return { loginState: 'login', level: 'yellow', label: '未登录 — 等用户扫码/验证' };
    }
    if (/^https?:/.test(u)) {
      return { loginState: 'session', level: 'green', label: '页面正常' };
    }
    return { loginState: 'unknown', level: 'gray', label: '空白页' };
  }

  async probe() {
    if (!this.cdp || this.cdp.closed) return;
    const r = await this.cdp.send('Runtime.evaluate', {
      expression: `JSON.stringify({href:location.href,title:document.title,ready:document.readyState,vis:document.visibilityState,iw:innerWidth,ih:innerHeight,dpr:devicePixelRatio})`,
      returnByValue: true,
      awaitPromise: false,
    });
    const val = r?.result?.value;
    if (!val) return;
    let info;
    try { info = JSON.parse(val); } catch { return; }
    // 视口尺寸（CSS 像素）：输入转发坐标按它换算；未仿真时顺手记录该格的"自然视口"
    if (info.iw && info.ih) {
      this.vp = { w: Math.round(info.iw), h: Math.round(info.ih) };
      if (!this.emu) this.natural = { w: this.vp.w, h: this.vp.h };
    }
    // 屏外窗口偶尔会被重新标成 hidden（导航/失活后），这里自动拉回 active，保证点击/键盘始终有效
    if (info.vis === 'hidden' && this.cdp && !this.cdp.closed) {
      this.log('probe: vis=hidden -> re-activate');
      this.cdp.send('Emulation.setFocusEmulationEnabled', { enabled: true }).catch(() => {});
      this.cdp.send('Page.setWebLifecycleState', { state: 'active' }).catch(() => {});
    }
    if (info.href) this.url = info.href;
    this.title = info.title || '';
    const c = this.classify(this.url, this.title);
    this.loginState = c.loginState;
    this.autoLevel = c.level;
    this.autoLabel = c.label;
    // 在线且已登录时定期存 Cookie 快照（防服务/电脑异常退出丢掉会话 Cookie）
    if (c.loginState === 'session' && Date.now() - (this.lastCookieSave || 0) > 45000) {
      this.lastCookieSave = Date.now();
      saveCookieSnapshot(this.cell.port, this.cell).catch(() => {});
    }
  }

  async input(p) {
    if (!this.cdp || this.cdp.closed) throw new Error('格子未连接');
    const vp = this.vp || { w: 1280, h: 740 };
    const cx = (fx) => Math.max(0, Math.min(vp.w - 1, Math.round(fx * vp.w)));
    const cy = (fy) => Math.max(0, Math.min(vp.h - 1, Math.round(fy * vp.h)));
    const t = p.t;

    if (t === 'mouse') {
      const x = cx(p.fx), y = cy(p.fy);
      if (p.a === 'move') {
        await this.cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none', buttons: 0, modifiers: p.modifiers || 0 });
      } else if (p.a === 'down' || p.a === 'up') {
        const button = p.button || 'left';
        const clickCount = p.clickCount || 1;
        await this.cdp.send('Input.dispatchMouseEvent', {
          type: p.a === 'down' ? 'mousePressed' : 'mouseReleased',
          x, y, button, buttons: p.a === 'down' ? 1 : 0, clickCount, modifiers: p.modifiers || 0,
        });
      }
      return { ok: true };
    }

    if (t === 'wheel') {
      const x = cx(p.fx), y = cy(p.fy);
      await this.cdp.send('Input.dispatchMouseEvent', {
        type: 'mouseWheel', x, y, deltaX: p.dx || 0, deltaY: p.dy || 0, modifiers: p.modifiers || 0,
      });
      return { ok: true };
    }

    if (t === 'text') {
      if (typeof p.text === 'string' && p.text.length) {
        await this.cdp.send('Input.insertText', { text: p.text });
      }
      return { ok: true };
    }

    if (t === 'key') {
      const down = p.a !== 'up';
      const params = {
        type: down ? (p.text ? 'keyDown' : 'rawKeyDown') : 'keyUp',
        key: p.key || '',
        code: p.code || '',
        windowsVirtualKeyCode: p.vk || 0,
        nativeVirtualKeyCode: p.vk || 0,
        modifiers: p.modifiers || 0,
      };
      if (down && p.text) { params.text = p.text; params.unmodifiedText = p.text; }
      await this.cdp.send('Input.dispatchKeyEvent', params);
      return { ok: true };
    }

    if (t === 'nav') {
      if (p.a === 'reload') {
        await this.cdp.send('Page.reload', { ignoreCache: false });
      } else if (p.a === 'back' || p.a === 'forward') {
        const h = await this.cdp.send('Page.getNavigationHistory');
        const idx = h.currentIndex + (p.a === 'back' ? -1 : 1);
        if (idx >= 0 && idx < h.entries.length) {
          await this.cdp.send('Page.navigateToHistoryEntry', { entryId: h.entries[idx].id });
        }
      }
      return { ok: true };
    }

    throw new Error('未知输入类型: ' + t);
  }

  async launch() {
    if (!this.enabled) throw new Error('该格尚未启用（占位）');
    const r = await ensureCell(this.cfg, this.cell);
    await sleep(300);
    if (!this.cdp) await this.connect();
    return r;
  }

  async close() {
    this.stopProbe();
    if (this.cdp) { this.cdp.close(); this.cdp = null; }
    this.state = 'offline';
    this.error = '已关闭（已释放内存）· 点 ▶ 或点此重新拉起';
    // 清掉最后一帧：断线后不再向新连接补发旧画面，前端也同步清画布
    this.frame.buf = null;
    this.frame.meta = null;
    this.frame.fps = 0;
    this.url = '';
    this.title = '';
    return await closeCell(this.cell);
  }

  // 地址栏导航：在已有连接上直接跳到指定网址（http/https/about:blank）
  async navigate(url) {
    if (!this.cdp || this.cdp.closed) throw new Error('格子未连接');
    await this.cdp.send('Page.navigate', { url });
  }

  // 图钉开关：钉住=常驻（没跑就拉起）；摘掉=不再常驻（在线则关掉，登录态留在它自己的 profile，用到再点 ▶）
  async setPinned(v) {
    const next = !!v;
    if (next === this.pinned) return { pinned: this.pinned, state: this.state, changed: false };
    this.pinned = next;
    this.cell.pinned = next;
    if (next) {
      if (this.state !== 'online') await this.launch();
    } else {
      if (this.state === 'online') {
        await this.close();
        this.error = '已摘图钉 · 不再常驻（用到再点 ▶ 拉起）';
      } else {
        this.error = '非常驻（未启动）— 用到点 ▶ 拉起';
      }
    }
    return { pinned: this.pinned, state: this.state, changed: true };
  }

  setFlag(level, note) {
    if (!level) this.manualFlag = null;
    else this.manualFlag = { level, note: note || '', at: Date.now() };
  }

  status() {
    const now = Date.now();
    const level = this.manualFlag ? this.manualFlag.level : this.autoLevel;
    const label = this.manualFlag && this.manualFlag.note ? this.manualFlag.note : this.autoLabel;
    return {
      id: this.id,
      name: this.cell.name,
      enabled: this.enabled,
      pinned: this.pinned,
      port: this.cell.port,
      profileDir: this.cell.profileDir,
      startUrl: this.cell.startUrl,
      state: this.state,
      error: this.error,
      browser: this.browser,
      url: this.url,
      title: this.title,
      loginState: this.loginState,
      level,
      autoLevel: this.autoLevel,
      label,
      manual: this.manualFlag,
      fps: this.frame.fps,
      frameSeq: this.frame.seq,
      viewport: this.vp,
      vpMode: this.vpMode,
      fitBox: this.fitBox,
      lastFit: this.lastFit || null,
      framePx: this.frame.viewport,
      emulatedWidth: this.viewInfo().emulatedWidth,
      naturalWidth: this.natural?.w || null,
      naturalHeight: this.natural?.h || null,
      dsf: this.emu?.dsf ?? null,
      screencast: this.scParams ? { tier: this.scParams.tier, maxWidth: this.scParams.maxWidth, quality: this.scParams.quality } : null,
      lastFrameAgeMs: this.frame.lastFrameAt ? now - this.frame.lastFrameAt : null,
      clients: this.clients.size,
    };
  }
}

function readBody(req, limit = 1_000_000) {
  return new Promise((resolve, reject) => {
    let n = 0;
    const chunks = [];
    req.on('data', (c) => {
      n += c.length;
      if (n > limit) { reject(new Error('body too large')); req.destroy(); return; }
      chunks.push(c);
    });
    req.on('end', () => {
      if (!chunks.length) return resolve({});
      try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
      catch (e) { reject(new Error('bad json')); }
    });
    req.on('error', reject);
  });
}

function sendJson(res, code, obj) {
  const b = Buffer.from(JSON.stringify(obj));
  res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Content-Length': b.length, 'Cache-Control': 'no-store' });
  res.end(b);
}

export async function startConsole(cfg, rootDir = HERE) {
  const pubDir = path.join(rootDir, 'public');
  const statePath = path.join(rootDir, 'state.json');
  let saved = {};
  try { saved = JSON.parse(fs.readFileSync(statePath, 'utf8')) || {}; } catch {}
  const sessions = new Map();
  for (const cell of cfg.cells) sessions.set(cell.id, new CellSession(cfg, cell));
  const allRes = new Set();
  { let idx = 0; for (const s of sessions.values()) { s.idx = idx++; s.allRes = allRes; } }
  for (const s of sessions.values()) {
    const c = saved?.cells?.[s.id];
    if (c) {
      const fw = Number(c?.fit?.w), fh = Number(c?.fit?.h), mw = Number(c?.manualW);
      if (fw > 0 && fh > 0) s.fitBox = { w: Math.round(fw), h: Math.round(fh) };
      if (mw > 0) s.savedW = Math.round(mw);
      // 用户明确选的模式要原样恢复：'natural'=桌面宽（不能因为有旧 fitBox 就退回 fit）；没存过 → 默认 fit（等 HUD 发格框尺寸）
      if (c.mode === 'manual' && s.savedW) s.vpMode = 'manual';
      else if (c.mode === 'natural') s.vpMode = 'natural';
      else if (s.fitBox) s.vpMode = 'fit';
      else if (s.savedW) s.vpMode = 'manual';
      else s.vpMode = 'fit';
    } else {
      // 兼容旧 state.json：{ viewport: { cell-1: 390 } } → 手动宽度
      const w = saved?.viewport?.[s.id];
      if (Number.isFinite(Number(w)) && Number(w) > 0) { s.savedW = Number(w); s.vpMode = 'manual'; }
    }
    s.start();
  }
  const saveState = () => {
    try {
      const cells = {};
      for (const s of sessions.values()) {
        cells[s.id] = { mode: s.vpMode, fit: s.fitBox || null, manualW: s.savedW || null };
      }
      fs.writeFileSync(statePath, JSON.stringify({ cells }, null, 2));
    } catch {}
  };
  // 图钉状态持久化回 config.json（重启后记住哪几格常驻）
  const cfgPath = path.join(rootDir, 'config.json');
  const persistConfig = () => {
    try { fs.writeFileSync(cfgPath, JSON.stringify(cfg, null, 2)); }
    catch (e) { console.error('[中控台] 保存 config.json 失败:', e.message); }
  };

  const server = http.createServer(async (req, res) => {
    try {
      const u = new URL(req.url, 'http://127.0.0.1');
      const p = decodeURIComponent(u.pathname);

      if (req.method === 'GET' && (p === '/' || p === '/index.html')) {
        return serveFile(res, path.join(pubDir, 'index.html'));
      }
      if (req.method === 'GET' && (p === '/app.js' || p === '/style.css' || p === '/selftest.html')) {
        return serveFile(res, path.join(pubDir, p.slice(1)));
      }

      if (req.method === 'GET' && p === '/api/status') {
        // 前端资源版本：app.js/style.css/index.html 任一改动 → HUD 轮询发现后自动 reload（改完前端不用手动 F5）
        let assetVer = 0;
        try {
          for (const f of ['app.js', 'style.css', 'index.html']) {
            assetVer = Math.max(assetVer, fs.statSync(path.join(pubDir, f)).mtimeMs);
          }
        } catch {}
        return sendJson(res, 200, {
          now: Date.now(),
          assetVer,
          server: { port: cfg.console.port, uptimeSec: Math.round(process.uptime()) },
          cells: [...sessions.values()].map((s) => s.status()),
        });
      }

      // 全格合一流：一条连接收所有格子的帧（HUD 用这个，省出连接池给 /api/*）
      if (req.method === 'GET' && p === '/stream-all') {
        res.writeHead(200, {
          'Content-Type': 'application/octet-stream',
          'Cache-Control': 'no-cache, no-store, must-revalidate',
          Pragma: 'no-cache',
          Connection: 'keep-alive',
        });
        allRes.add(res);
        // 补发每格最后一帧，静止页面也能马上出画面
        for (const s of sessions.values()) {
          if (!s.frame.buf) continue;
          const head = Buffer.allocUnsafe(5);
          head.writeUInt32BE(s.frame.buf.length + 1, 0);
          head[4] = s.idx & 0xff;
          try { res.write(head); res.write(s.frame.buf); } catch {}
        }
        const cleanup = () => allRes.delete(res);
        req.on('close', cleanup);
        res.on('close', cleanup);
        res.on('error', cleanup);
        return;
      }

      let m = p.match(/^\/stream\/([\w-]+)$/);
      if (req.method === 'GET' && m) {
        const s = sessions.get(m[1]);
        if (!s) { res.writeHead(404); return res.end('no such cell'); }
        return s.addStreamClient(req, res);
      }

      m = p.match(/^\/api\/input\/([\w-]+)$/);
      if (req.method === 'POST' && m) {
        const s = sessions.get(m[1]);
        if (!s) return sendJson(res, 404, { ok: false, error: 'no such cell' });
        const body = await readBody(req);
        try {
          const r = await s.input(body);
          return sendJson(res, 200, r);
        } catch (e) {
          return sendJson(res, 400, { ok: false, error: String(e.message || e) });
        }
      }

      // 给 AI（WorkBuddy / 反重力 / Codex 等）用的 HTTP 接口：读页面 / 执行脚本 / 已有 /api/input 转发操作
      m = p.match(/^\/api\/cell\/([\w-]+)\/(page|eval)$/);
      if (m) {
        const s = sessions.get(m[1]);
        if (!s) return sendJson(res, 404, { ok: false, error: 'no such cell' });
        if (!s.cdp || s.cdp.closed) return sendJson(res, 409, { ok: false, error: 'cell offline' });
        try {
          if (m[2] === 'page' && req.method === 'GET') {
            const r = await s.cdp.send('Runtime.evaluate', {
              expression: `JSON.stringify({url:location.href,title:document.title,text:(document.body?document.body.innerText:'').slice(0,20000)})`,
              returnByValue: true,
            });
            let o = {};
            try { o = JSON.parse(r?.result?.value || '{}'); } catch {}
            return sendJson(res, 200, { ok: true, ...o });
          }
          if (m[2] === 'eval' && req.method === 'POST') {
            const body = await readBody(req);
            if (!body || typeof body.expression !== 'string') return sendJson(res, 400, { ok: false, error: 'expression required' });
            const r = await s.cdp.send('Runtime.evaluate', {
              expression: body.expression,
              returnByValue: true,
              awaitPromise: !!body.awaitPromise,
              userGesture: true,
            });
            if (r?.exceptionDetails) return sendJson(res, 200, { ok: false, error: r.exceptionDetails.text || 'exception' });
            return sendJson(res, 200, { ok: true, value: r?.result?.value === undefined ? null : r.result.value });
          }
        } catch (e) {
          return sendJson(res, 500, { ok: false, error: String(e.message || e) });
        }
        return sendJson(res, 405, { ok: false, error: 'method not allowed' });
      }

      // 中控台通知：哪一格当前是放大主格 → 给主格开高清投屏档位，其余保持缩略档
      if (req.method === 'POST' && p === '/api/tier') {
        const body = await readBody(req);
        const main = typeof body.main === 'string' && sessions.has(body.main) ? body.main : null;
        for (const s of sessions.values()) s.setTier(s.id === main ? 'main' : 'side');
        return sendJson(res, 200, { ok: true, main });
      }

      m = p.match(/^\/api\/cell\/([\w-]+)\/(launch|close|flag|viewport|pin|nav|fit)$/);
      if (req.method === 'POST' && m) {
        const s = sessions.get(m[1]);
        if (!s) return sendJson(res, 404, { ok: false, error: 'no such cell' });
        const act = m[2];
        try {
          if (act === 'nav') {
            const body = await readBody(req);
            let raw = String(body.url || '').trim();
            if (!raw) return sendJson(res, 400, { ok: false, error: '网址为空' });
            let href;
            try {
              if (/^about:blank$/i.test(raw)) href = 'about:blank';
              else {
                if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(raw)) raw = 'https://' + raw;
                const u = new URL(raw);
                if (!/^https?:$/.test(u.protocol)) return sendJson(res, 400, { ok: false, error: '只支持 http/https 网址' });
                href = u.href;
              }
            } catch {
              return sendJson(res, 400, { ok: false, error: '网址格式不对' });
            }
            // 记住：这一格以后启动默认就开这个网址（写回 config.json）
            s.cell.startUrl = href;
            persistConfig();
            let launched = false;
            if (s.state !== 'online' || !s.cdp || s.cdp.closed) {
              await s.launch();
              launched = true;
            }
            await s.navigate(href);
            s.url = href;
            return sendJson(res, 200, { ok: true, url: href, launched, state: s.state });
          }
          if (act === 'pin') {
            const body = await readBody(req);
            const r = await s.setPinned(body.pinned === true || body.pinned === 'true' || body.pinned === 1);
            persistConfig();
            return sendJson(res, 200, { ok: true, ...r });
          }
          if (act === 'fit') {
            // 中控台格框尺寸变了：把该格页面视口调成格框大小（1:1 自适应，不缩放不糊）
            const body = await readBody(req);
            if (!s.cdp || s.cdp.closed) return sendJson(res, 409, { ok: false, error: '格子离线，无法适配格框' });
            const info = await s.applyFit(body.width, body.height, { force: body.force === true });
            saveState();
            return sendJson(res, 200, { ok: true, ...info });
          }
          if (act === 'viewport') {
            const body = await readBody(req);
            if (!s.cdp || s.cdp.closed) return sendJson(res, 409, { ok: false, error: '格子离线，无法调整视口' });
            // natural:true → 桌面宽（清掉设备指标覆盖，用 Chrome 自然视口 ≈1280 宽；整页按比例缩小显示，保留桌面布局）
            const info = (body.natural === true || body.mode === 'natural')
              ? await s.applyViewport(null, { toNatural: true })
              : await s.applyViewport(body.width == null ? null : Number(body.width));
            saveState();
            return sendJson(res, 200, { ok: true, ...info });
          }
          if (act === 'launch') {
            const r = await s.launch();
            return sendJson(res, 200, { ok: true, ...r });
          }
          if (act === 'close') {
            const r = await s.close();
            return sendJson(res, 200, { ok: true, ...r });
          }
          if (act === 'flag') {
            const body = await readBody(req);
            s.setFlag(body.level || null, body.note || '');
            return sendJson(res, 200, { ok: true, flag: s.manualFlag });
          }
        } catch (e) {
          return sendJson(res, 500, { ok: false, error: String(e.message || e) });
        }
      }

      res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
      res.end('not found');
    } catch (e) {
      try { sendJson(res, 500, { ok: false, error: String(e.message || e) }); } catch {}
    }
  });

  function serveFile(res, fp) {
    fs.readFile(fp, (err, buf) => {
      if (err) { res.writeHead(404); return res.end('not found'); }
      res.writeHead(200, {
        'Content-Type': MIME[path.extname(fp)] || 'application/octet-stream',
        'Content-Length': buf.length,
        'Cache-Control': 'no-store',
      });
      res.end(buf);
    });
  }

  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(cfg.console.port, cfg.console.host, resolve);
  });

  return { server, port: cfg.console.port, sessions };
}

// 直接运行: node server.mjs
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const cfg = JSON.parse(fs.readFileSync(path.join(HERE, 'config.json'), 'utf8'));
  const { port } = await startConsole(cfg, HERE);
  console.log(`[中控台] http://${cfg.console.host}:${port}/`);
}
