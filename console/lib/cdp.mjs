// 极简 CDP 客户端（零依赖，Node 22+ 原生 WebSocket）
// 轻量 CDP 客户端：WebSocket 封装，支持 close 回调 / 超时 / 二进制无关的通用事件。

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class CDP {
  constructor(wsUrl, { timeout = 30000 } = {}) {
    this.wsUrl = wsUrl;
    this.timeout = timeout;
    this.id = 0;
    this.pending = new Map();
    this.handlers = [];
    this.closeHandlers = [];
    this.closed = false;
  }

  open() {
    return new Promise((resolve, reject) => {
      let settled = false;
      let ws;
      try {
        ws = new WebSocket(this.wsUrl);
      } catch (e) {
        return reject(e);
      }
      this.ws = ws;
      ws.addEventListener('open', () => {
        settled = true;
        resolve(this);
      });
      ws.addEventListener('error', (e) => {
        if (!settled) {
          settled = true;
          reject(new Error('ws error: ' + (e?.message || 'unknown')));
        }
      });
      ws.addEventListener('close', () => {
        this.closed = true;
        for (const { reject: rj, timer } of this.pending.values()) {
          clearTimeout(timer);
          rj(new Error('CDP closed'));
        }
        this.pending.clear();
        for (const fn of this.closeHandlers) { try { fn(); } catch {} }
      });
      ws.addEventListener('message', (ev) => {
        let msg;
        try { msg = JSON.parse(typeof ev.data === 'string' ? ev.data : String(ev.data)); } catch { return; }
        if (msg.id && this.pending.has(msg.id)) {
          const { resolve: rs, reject: rj, timer } = this.pending.get(msg.id);
          this.pending.delete(msg.id);
          clearTimeout(timer);
          if (msg.error) rj(new Error(`${msg.error.message} (${msg.error.code})`));
          else rs(msg.result);
        } else if (msg.method) {
          for (const fn of this.handlers) { try { fn(msg); } catch {} }
        }
      });
    });
  }

  on(fn) { this.handlers.push(fn); }
  onClose(fn) { this.closeHandlers.push(fn); }

  send(method, params = {}) {
    if (this.closed) return Promise.reject(new Error('CDP closed'));
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error('CDP timeout: ' + method));
        }
      }, this.timeout);
      this.pending.set(id, { resolve, reject, timer });
      try {
        this.ws.send(JSON.stringify({ id, method, params }));
      } catch (e) {
        clearTimeout(timer);
        this.pending.delete(id);
        reject(e);
      }
    });
  }

  close() {
    try { this.ws && this.ws.close(); } catch {}
  }
}

export async function cdpPages(port, { timeout = 1500 } = {}) {
  const r = await fetch(`http://127.0.0.1:${port}/json/list`, { signal: AbortSignal.timeout(timeout) });
  return await r.json();
}

export async function cdpVersion(port, { timeout = 1500 } = {}) {
  const r = await fetch(`http://127.0.0.1:${port}/json/version`, { signal: AbortSignal.timeout(timeout) });
  return await r.json();
}
