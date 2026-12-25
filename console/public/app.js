/* Chrome 六格中控台 · 前端（零依赖） */
(() => {
  const grid = document.getElementById('grid');
  const serverInfo = document.getElementById('serverInfo');
  const toastEl = document.getElementById('toast');
  const btnLayout = document.getElementById('btnLayout');
  const cards = new Map();
  let toastTimer = null;

  const LOGIN_TEXT = { verify: '需验证', login: '未登录', session: '已进页面', unknown: '未知' };

  // ------- 布局状态 -------
  const PAD = 10;   // 舞台内边距
  const GAP = 10;   // 格子间距
  const RATIO_KEY = 'hud.focusRatio';
  const DOCK_KEY = 'hud.dock';
  const DOCKS = ['right', 'bottom', 'left', 'top'];
  let mode = 'grid';        // 'grid' 六格均等 | 'focus' 主格放大(约4/5) + 停靠小格
  let mainId = null;        // 主格 id
  let order = [];           // 格子顺序（与 /api/status 的 cells 一致）
  let ratio = Number(localStorage.getItem(RATIO_KEY)) || 0.8;  // 主格占比（4/5）
  let dock = DOCKS.includes(localStorage.getItem(DOCK_KEY)) ? localStorage.getItem(DOCK_KEY) : 'right'; // 小格停靠边
  const dockGroup = document.getElementById('dockGroup');
  const dockZones = document.getElementById('dockZones');

  // dock 轴规则：
  //   right/left → 左右分栏，ratio 是主格宽度占比；小格在另一侧竖排
  //   bottom/top → 上下分栏，ratio 是主格高度占比；小格在另一侧横排
  function computeLayout(W, H) {
    const rects = {};
    const n = order.length || 1;
    if (mode === 'focus' && mainId) {
      const sides = order.filter((id) => id !== mainId);
      const k = Math.max(1, sides.length);
      if (dock === 'bottom' || dock === 'top') {
        const A = H - PAD * 2 - GAP;
        const mainH = Math.max(120, Math.round(A * ratio));
        const sideH = Math.max(40, A - mainH);
        rects[mainId] = {
          left: PAD,
          top: dock === 'bottom' ? PAD : PAD + sideH + GAP,
          width: W - PAD * 2,
          height: mainH,
        };
        const sw = Math.max(40, (W - PAD * 2 - GAP * (k - 1)) / k);
        sides.forEach((id, i) => {
          rects[id] = { left: PAD + i * (sw + GAP), top: dock === 'bottom' ? PAD + mainH + GAP : PAD, width: sw, height: sideH };
        });
        return rects;
      }
      const A = W - PAD * 2 - GAP;
      const mainW = Math.max(120, Math.round(A * ratio));
      const sideW = Math.max(80, A - mainW);
      rects[mainId] = { left: dock === 'left' ? PAD + sideW + GAP : PAD, top: PAD, width: mainW, height: H - PAD * 2 };
      const sh = Math.max(40, (H - PAD * 2 - GAP * (k - 1)) / k);
      sides.forEach((id, i) => {
        rects[id] = { left: dock === 'left' ? PAD : PAD + mainW + GAP, top: PAD + i * (sh + GAP), width: sideW, height: sh };
      });
      return rects;
    }
    // 均等网格：按"格内画面区（扣掉标题/地址/状态条）尽量接近 4:3 横向小窗"挑列数，
    // 末行不满时居中（7 格 → 4 列×2 行、末行 3 格居中；以前固定 3 列把 7 格排成 3×3 → 每格又扁又长、末行还空两格黑洞）
    const A = W - PAD * 2, B = H - PAD * 2;
    const CHROME_H = 92;       // 格头 + 地址栏 + 状态条 + 边框 ≈ 92px
    const TARGET_ASP = 1.35;   // 理想画面区宽高比（略宽于方，像个浏览器小窗）
    let cols = 1, best = Infinity;
    for (let c = 1; c <= Math.min(n, 6); c++) {
      const r = Math.ceil(n / c);
      const cw = (A - GAP * (c - 1)) / c;
      const ch = (B - GAP * (r - 1)) / r;
      const asp = cw / Math.max(60, ch - CHROME_H);
      const empty = c * r - n;   // 末行空位
      const score = Math.abs(Math.log(asp / TARGET_ASP)) + empty * 0.25;
      if (score < best - 1e-6) { best = score; cols = c; }
    }
    const rows = Math.ceil(n / cols);
    const w = (A - GAP * (cols - 1)) / cols;
    const h = (B - GAP * (rows - 1)) / rows;
    order.forEach((id, i) => {
      const c = i % cols, r = Math.floor(i / cols);
      const inRow = r === rows - 1 ? (n - r * cols) : cols;   // 末行实际格数
      const offset = (cols - inRow) * (w + GAP) / 2;           // 末行居中
      rects[id] = { left: PAD + offset + c * (w + GAP), top: PAD + r * (h + GAP), width: w, height: h };
    });
    return rects;
  }

  let layoutRaf = 0;
  function applyLayout(animate = true) {
    cancelAnimationFrame(layoutRaf);
    layoutRaf = requestAnimationFrame(() => {
      const W = grid.clientWidth, H = grid.clientHeight;
      if (!W || !H) return;
      const rects = computeLayout(W, H);
      if (!animate) grid.classList.add('no-anim');
      for (const id of order) {
        const card = cards.get(id);
        if (!card) continue;
        const r = rects[id];
        if (!r) continue;
        const s = card.el.style;
        s.left = r.left.toFixed(1) + 'px';
        s.top = r.top.toFixed(1) + 'px';
        s.width = r.width.toFixed(1) + 'px';
        s.height = r.height.toFixed(1) + 'px';
      }
      grid.classList.toggle('mode-grid', mode === 'grid');
      grid.classList.toggle('mode-focus', mode === 'focus');
      grid.dataset.dock = mode === 'focus' ? dock : '';
      for (const [id, card] of cards) {
        card.el.classList.toggle('main', mode === 'focus' && id === mainId);
        card.el.classList.toggle('side', mode === 'focus' && id !== mainId);
      }
      if (!animate) requestAnimationFrame(() => grid.classList.remove('no-anim'));
      syncTier();
      scheduleReconcile(430);   // 布局变化（放大/回六格/换停靠/调比例/窗口缩放）过渡结束后，对账一次视口，防漏发
    });
  }

  // 通知服务端：当前主格 → 高清投屏档（主格放大不糊）；其余走缩略档（省 CPU/带宽）
  let lastTierKey = '';
  let tierTimer = 0;
  function syncTier() {
    const key = mode === 'focus' ? (mainId || '') : '';
    clearTimeout(tierTimer);
    tierTimer = setTimeout(() => {
      if (key === lastTierKey) return;
      lastTierKey = key;
      post('/api/tier', { main: key || null });
    }, 160);
  }

  // ------- 页面视口：默认自动适配格框（视口宽高 = 该格画面区的实际大小 → 1:1 显示不缩放；放大/缩小/换停靠自动跟随）-------
  // 手动微调（可选）：Ctrl+滚轮 / Ctrl+加号减号 调整当前格页面宽度（等同把浏览器窗口拖窄/拖回原宽）；Ctrl+0 回到"跟随格框"
  const VIEW_WIDTHS = [1180, 1080, 1000, 920, 840, 768, 700, 640, 576, 512, 460, 414, 390, 360];
  const vpBusy = new Set();
  let lastVpKeyAt = 0;

  function viewSteps(id) {
    const card = cards.get(id);
    const nat = (card && card.natW) || 1280;
    return [nat, ...VIEW_WIDTHS.filter((w) => w < nat - 20)];
  }

  // 格框 = 该格画面区（.screen）的实际 CSS 尺寸
  function fitBox(card) {
    if (!card || !card.screen) return null;
    const w = Math.round(card.screen.clientWidth);
    const h = Math.round(card.screen.clientHeight);
    if (w < 120 || h < 80) return null;
    return { w, h };
  }

  // 布局变化（放大/回六格/换停靠/调比例/窗口缩放）会经过 0.34s 过渡，防抖到过渡结束后再量最终尺寸
  function scheduleFit(card, delay = 240) {
    if (!card || !card.enabled || !card.screen) return;
    clearTimeout(card.fitTimer);
    card.fitTimer = setTimeout(() => { sendFit(card); }, delay);
  }

  async function sendFit(card, opts = {}) {
    if (!card || !card.enabled || !card.screen) return;
    // 只有"适配格框"模式才自动跟随格框；手动宽 / 桌面宽（natural）不被自动适配覆盖（Ctrl+0 或点按钮才回适配）
    if (card.vpMode !== 'fit' && !opts.force) return;
    if (card.fitBusy) return;
    const box = fitBox(card);
    if (!box) return;
    const key = box.w + 'x' + box.h;
    if (!card.online) { card.fitSent = ''; return; }       // 离线先不记；等上线时由 updateCard 触发补发
    if (!opts.force && card.fitSent === key) return;
    if (!opts.force && performance.now() - (card.fitFailAt || 0) < 700) return;   // 刚失败过：短暂退避，由 refresh 对账再补发
    card.fitBusy = true;
    card.fitSent = key;
    let r = null;
    try {
      r = await post(`/api/cell/${card.id}/fit`, { width: box.w, height: box.h, force: !!opts.force });
    } finally {
      card.fitBusy = false;
    }
    if (!r || !r.ok) {
      if (card.fitSent === key) card.fitSent = '';
      card.fitFailAt = performance.now();
      return;
    }
    card.vpMode = 'fit';
    card.vpW = (r.viewport && r.viewport.w) || box.w;
    if (r.naturalWidth) card.natW = r.naturalWidth;
    card.srvFit = r.fitBox || { w: box.w, h: box.h };
    card.vpHoldUntil = performance.now() + 1200;
  }

  // 视口对账（兜底，每 1.2s 随 /api/status 刷新跑一次）：
  // 只要某格是"适配格框"模式、在线，而服务端记录的 fitBox ≠ 当前格框实际尺寸 → 自动补发 fit。
  // 覆盖：HUD 刷新/重载、CSS 过渡量到中间值、某次 fit 请求失败、服务端重启、窗口缩放没触发 ResizeObserver 等情况。
  const reconcileAt = new Map();
  let reconcileTimer = 0;
  function scheduleReconcile(delay = 430) {
    clearTimeout(reconcileTimer);
    reconcileTimer = setTimeout(reconcileFits, delay);
  }
  function reconcileFits() {
    if (document.hidden) return;
    const now = performance.now();
    for (const [id, card] of cards) {
      if (!card.enabled || !card.online || !card.screen) continue;
      if (card.vpMode !== 'fit') continue;              // 手动宽 / 桌面宽：不自动覆盖
      if (now < (card.vpHoldUntil || 0)) continue;      // 刚切过模式，等服务端状态落定
      const box = fitBox(card);
      if (!box) continue;
      if (box.w < 160 || box.h < 120) continue;         // 小于服务端下限（会被夹到 160×120），不反复重发
      const key = box.w + 'x' + box.h;
      const srv = card.srvFit;
      if (srv && srv.w === box.w && srv.h === box.h) { card.fitSent = key; continue; }
      if (card.fitBusy) continue;
      if (now - (reconcileAt.get(id) || 0) < 900) continue;
      reconcileAt.set(id, now);
      card.fitSent = '';
      sendFit(card);
    }
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) reconcileFits(); });

  // 切到「桌面宽」（natural）：清掉设备指标覆盖，用 Chrome 自然视口（≈1280 宽桌面布局），整页按比例缩小显示
  async function setDesktop(id) {
    const card = cards.get(id);
    if (!card || vpBusy.has(id)) return;
    vpBusy.add(id);
    const prevMode = card.vpMode;
    card.vpMode = 'natural';
    card.vpHoldUntil = performance.now() + 3000;
    try {
      const r = await post(`/api/cell/${id}/viewport`, { natural: true });
      if (!r.ok) {
        card.vpMode = prevMode;
        card.vpHoldUntil = 0;
        toast(`切桌面宽失败：${r.error || '未知错误'}`);
        return;
      }
      const vp = r.viewport || {};
      if (vp.w) card.vpW = vp.w;
      if (r.naturalWidth) card.natW = r.naturalWidth;
      card.fitSent = '';
      card.vpHoldUntil = performance.now() + 3000;
      toast(`${card.name}：桌面宽 ${vp.w || '?'}×${vp.h || '?'}（整页按比例缩小显示 · 再点「桌面宽」或 Ctrl+0 回适配格框）`);
      refresh();
    } finally {
      vpBusy.delete(id);
    }
  }

  async function adjustViewport(id, dir, opts = {}) {
    const card = cards.get(id);
    if (!card || !card.canvas) return;
    if (vpBusy.has(id)) return;
    if (opts.reset) {   // Ctrl+0：回到"跟随格框"
      vpBusy.add(id);
      try {
        card.vpMode = 'fit';
        card.fitSent = '';
        card.vpHoldUntil = performance.now() + 3000;
        await sendFit(card, { force: true });
        const box = fitBox(card);
        toast(`${card.name}：已恢复跟随格框${box ? `（视口 ${box.w}×${box.h}）` : ''}`);
      } finally {
        vpBusy.delete(id);
      }
      return;
    }
    const steps = viewSteps(id);
    const nat = steps[0];
    const cur = card.vpW || nat;
    let next;
    if (dir < 0) next = steps.find((w) => w < cur - 2) ?? steps[steps.length - 1];   // 放大 → 视口收窄
    else if (dir > 0) next = [...steps].reverse().find((w) => w > cur + 2) ?? nat;  // 缩小 → 视口放宽回桌面
    else return;
    if (next === cur) {
      toast(dir < 0 ? `${card.name}：已是最窄（${cur}px，手机布局）` : `${card.name}：已是正常桌面宽度（${cur}px）`);
      return;
    }
    vpBusy.add(id);
    const prevMode = card.vpMode;
    card.vpMode = 'manual';
    card.fitSent = '';
    try {
      const r = await post(`/api/cell/${id}/viewport`, { width: next >= nat ? null : next });
      if (!r.ok) { card.vpMode = prevMode; toast(`调整失败：${r.error || '未知错误'}`); return; }
      const vp = r.viewport || {};
      card.vpMode = r.vpMode || (next >= nat ? 'fit' : 'manual');
      card.vpW = vp.w || next;
      if (r.naturalWidth) card.natW = r.naturalWidth;
      card.vpHoldUntil = performance.now() + 3000;
      const tag = card.vpMode === 'fit' ? '跟随格框' : (vp.w < vp.h ? '竖向/移动布局' : '窄屏布局');
      toast(`${card.name}：视口 ${vp.w}×${vp.h}（${tag}${card.vpMode === 'manual' ? ' · Ctrl+0 回适配格框' : ''}）`);
    } finally {
      vpBusy.delete(id);
    }
  }

  function activeCellId() {
    const a = document.activeElement;
    const elc = a && a.closest ? a.closest('.cell[data-cell]') : null;
    if (elc) return elc.dataset.cell;
    return mode === 'focus' ? mainId : null;
  }

  // Ctrl + 加号/减号/0（捕获阶段拦截，避免被当作 HUD 页面缩放或转发给格内页面）
  window.addEventListener('keydown', (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    const k = e.code;
    let dir = 0;
    if (k === 'Equal' || k === 'NumpadAdd') dir = -1;
    else if (k === 'Minus' || k === 'NumpadSubtract') dir = 1;
    else if (k === 'Digit0' || k === 'Numpad0') dir = 0;
    else return;
    e.preventDefault();
    e.stopPropagation();
    const id = activeCellId();
    if (!id) { toast('先点一下某个格子的画面，再按 Ctrl+滚轮 / Ctrl+加减 调视口'); return; }
    const now = performance.now();
    if (now - lastVpKeyAt < 140) return;
    lastVpKeyAt = now;
    adjustViewport(id, dir, { reset: dir === 0 });
  }, true);

  function updateLayoutButton() {
    if (mode === 'focus') {
      btnLayout.textContent = '▣ 主格放大 ' + Math.round(ratio * 100) + '%';
      btnLayout.title = '当前：主格放大（约4/5）— 点击回到六格均等';
    } else {
      btnLayout.textContent = '▦ 六格均等';
      btnLayout.title = '当前：六格均等 — 点击切到主格放大（约4/5）';
    }
    updateDockButtons();
  }

  const DOCK_NAME = { right: '右侧', bottom: '下方', left: '左侧', top: '上方' };
  function updateDockButtons() {
    if (!dockGroup) return;
    dockGroup.classList.toggle('idle', mode !== 'focus');
    for (const b of dockGroup.querySelectorAll('[data-dock]')) {
      b.classList.toggle('active', b.dataset.dock === dock);
    }
  }
  function setDock(side, opts = {}) {
    if (!DOCKS.includes(side)) return;
    const changed = side !== dock;
    dock = side;
    try { localStorage.setItem(DOCK_KEY, side); } catch {}
    if (mode === 'grid') setMode('focus');   // 停靠位置只在放大模式可见，切过去才看得到效果
    else applyLayout(true);
    updateDockButtons();
    if (opts.toast !== false) toast(`小格已停靠到${DOCK_NAME[side]}${side === 'bottom' || side === 'top' ? '（主格宽度占满）' : ''}`);
  }
  if (dockGroup) {
    dockGroup.addEventListener('click', (e) => {
      const b = e.target.closest('[data-dock]');
      if (!b) return;
      if (mode === 'focus' && b.dataset.dock === dock) return;
      setDock(b.dataset.dock, { toast: b.dataset.dock === dock ? false : true });
    });
  }

  // ------- 拖动小格 → 换停靠边（上/下/左/右） -------
  let drag = null;
  function showZones(on) {
    if (dockZones) dockZones.hidden = !on;
    document.body.classList.toggle('docking', !!on);
  }
  function highlightZone(side) {
    if (!dockZones) return;
    for (const z of dockZones.querySelectorAll('.dock-zone')) z.classList.toggle('active', z.dataset.side === side);
  }
  function beginSideDrag(e, card, id) {
    if (e.button !== 0 || (e.target.closest && e.target.closest('button, input'))) return;
    if (!(mode === 'focus' && id !== mainId)) return;   // 只有主格放大时的小格可拖
    const sx = e.clientX, sy = e.clientY;
    drag = { id, card, sx, sy, active: false, side: null };
    const move = (ev) => {
      if (!drag) return;
      if (!drag.active) {
        if (Math.hypot(ev.clientX - sx, ev.clientY - sy) < 16) return;
        drag.active = true;
        card.el.classList.add('drag-src');
        showZones(true);
      }
      const r = grid.getBoundingClientRect();
      const x = ev.clientX - r.left, y = ev.clientY - r.top;
      let side = null;
      if (x >= 0 && y >= 0 && x <= r.width && y <= r.height) {
        const d = { left: x, right: r.width - x, top: y, bottom: r.height - y };
        const lim = Math.min(r.width, r.height) * 0.22;   // 靠近某条边 22% 内算命中
        let min = Infinity;
        for (const k of ['left', 'right', 'top', 'bottom']) if (d[k] < min) { min = d[k]; side = k; }
        if (min > lim) side = null;
      }
      drag.side = side;
      highlightZone(side);
    };
    const end = (ev) => {
      window.removeEventListener('pointermove', move, true);
      window.removeEventListener('pointerup', end, true);
      window.removeEventListener('pointercancel', end, true);
      const d = drag; drag = null;
      if (!d) return;
      card.el.classList.remove('drag-src');
      showZones(false);
      highlightZone(null);
      if (!d.active) return;
      card.justDraggedAt = performance.now();
      if (ev.type !== 'pointercancel' && d.side) {
        if (d.side !== dock) setDock(d.side);
        else toast(`小格已经停靠在${DOCK_NAME[dock]}`);
      }
    };
    window.addEventListener('pointermove', move, true);
    window.addEventListener('pointerup', end, true);
    window.addEventListener('pointercancel', end, true);
  }

  function setMode(m, id) {
    mode = m;
    if (id) mainId = id;
    if (!mainId) mainId = order.find((x) => cards.get(x)?.enabled) || order[0] || null;
    updateLayoutButton();
    applyLayout(true);
  }
  function setMain(id) {
    if (!id || id === mainId || !order.includes(id)) return;
    mainId = id;
    updateLayoutButton();
    applyLayout(true);
  }
  function cycleMain(dir) {
    if (!order.length) return;
    const i = order.indexOf(mainId);
    setMain(order[(i + dir + order.length) % order.length]);
  }
  function adjustRatio(dy) {
    ratio = Math.max(0.55, Math.min(0.92, Math.round((ratio + (dy > 0 ? -0.03 : 0.03)) * 100) / 100));
    try { localStorage.setItem(RATIO_KEY, String(ratio)); } catch {}
    updateLayoutButton();
    applyLayout(true);
  }

  let lastWheelAt = 0;
  function wheelSwitch(e) {
    const now = performance.now();
    if (now - lastWheelAt < 160) return;
    lastWheelAt = now;
    cycleMain((e.deltaY || e.deltaX || 1) > 0 ? 1 : -1);
  }

  btnLayout.addEventListener('click', () => setMode(mode === 'grid' ? 'focus' : 'grid'));
  new ResizeObserver(() => applyLayout(false)).observe(grid);

  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || mode !== 'focus') return;
    const a = document.activeElement;
    if (!a || a === document.body || a.closest('.topbar')) {
      e.preventDefault();
      setMode('grid');
    }
  });

  // ------- 通用工具 -------
  function toast(msg) {
    toastEl.textContent = msg;
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.hidden = true; }, 2600);
  }

  function sendInput(id, payload) {
    return fetch(`/api/input/${id}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).catch(() => {});
  }

  function post(path, body) {
    return fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    }).then((r) => r.json()).catch((e) => ({ ok: false, error: String(e) }));
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  // 鼠标位置 → 画布内相对坐标 0..1（考虑 object-fit: contain 的黑边）
  function relPos(canvas, ev) {
    const rect = canvas.getBoundingClientRect();
    const nw = canvas.width || 640;
    const nh = canvas.height || 430;
    const scale = Math.min(rect.width / nw, rect.height / nh);
    const cw = nw * scale;
    const ch = nh * scale;
    const left = rect.left + (rect.width - cw) / 2;
    const top = rect.top + (rect.height - ch) / 2;
    const fx = (ev.clientX - left) / cw;
    const fy = (ev.clientY - top) / ch;
    return { fx, fy, inside: fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1 };
  }

  const BTN = ['left', 'middle', 'right'];
  const MOD = (e) => (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);

  function wireScreen(card, id) {
    const { canvas, screen } = card;
    const isSide = () => card.el.classList.contains('side');
    let lastMove = 0;
    let downButton = 'left';

    canvas.addEventListener('mousedown', (e) => {
      e.preventDefault();
      if (isSide()) return;   // 侧边小格：只用来切换主格，不往页面转发点击
      card.el.focus({ preventScroll: true });
      const p = relPos(canvas, e);
      if (!p.inside) return;
      downButton = BTN[e.button] || 'left';
      sendInput(id, { t: 'mouse', a: 'down', fx: p.fx, fy: p.fy, button: downButton, clickCount: e.detail || 1, modifiers: MOD(e) });
    });

    canvas.addEventListener('mouseup', (e) => {
      if (isSide()) return;
      const p = relPos(canvas, e);
      if (!p.inside) return;
      sendInput(id, { t: 'mouse', a: 'up', fx: p.fx, fy: p.fy, button: BTN[e.button] || downButton, clickCount: e.detail || 1, modifiers: MOD(e) });
    });

    canvas.addEventListener('mousemove', (e) => {
      if (isSide()) return;
      const now = performance.now();
      if (now - lastMove < 60) return;
      lastMove = now;
      const p = relPos(canvas, e);
      if (!p.inside) return;
      sendInput(id, { t: 'mouse', a: 'move', fx: p.fx, fy: p.fy, modifiers: MOD(e) });
    });

    canvas.addEventListener('click', () => {
      if (card.justDraggedAt && performance.now() - card.justDraggedAt < 400) return;
      if (isSide()) { setMain(id); return; }
    });

    // 双击：六格模式 → 放大这一格（约 4/5 主格）；主格内双击照常转发给页面（选择文本/双击等）
    canvas.addEventListener('dblclick', (e) => {
      if (card.justDraggedAt && performance.now() - card.justDraggedAt < 400) return;
      if (isSide()) { setMain(id); return; }
      if (mode === 'grid') { e.preventDefault(); setMode('focus', id); }
    });

    canvas.addEventListener('contextmenu', (e) => e.preventDefault());
    canvas.addEventListener('dragstart', (e) => e.preventDefault());

    screen.addEventListener('wheel', (e) => {
      e.preventDefault();
      // Ctrl/⌘ + 滚轮（含触控板捏合）→ 调该格页面视口宽度（自适应布局），不转发给页面
      if (e.ctrlKey || e.metaKey) { adjustViewport(id, (e.deltaY || 0) < 0 ? -1 : 1); return; }
      if (mode === 'focus') {
        if (isSide()) { wheelSwitch(e); return; }            // 侧边小格上滚轮 → 轮换主格
        if (e.altKey) { wheelSwitch(e); return; }            // Alt+滚轮（主格上也可）→ 轮换主格
        if (e.shiftKey) { adjustRatio(e.deltaY || e.deltaX); return; } // Shift+滚轮 → 调主格大小
      }
      const p = relPos(canvas, e);
      if (!p.inside) return;
      const k = e.deltaMode === 1 ? 32 : 1;
      sendInput(id, { t: 'wheel', fx: p.fx, fy: p.fy, dx: e.deltaX * k, dy: e.deltaY * k, modifiers: MOD(e) });
    }, { passive: false });

    // 键盘：仅在格子被聚焦（点过画面）时转发
    const pressed = new Set();
    let composing = false;

    card.el.addEventListener('keydown', (e) => {
      if (e.target.closest('button, input, textarea')) return;
      if (e.isComposing || composing) return;
      const mods = MOD(e);
      const sp = SPECIAL[e.key];
      if (sp) {
        e.preventDefault();
        pressed.add('sp:' + e.code);
        sendInput(id, { t: 'key', a: 'down', key: e.key, code: sp.code, vk: sp.vk, text: sp.text, modifiers: mods });
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) {
        if (e.key.length === 1) {
          e.preventDefault();
          pressed.add('mod:' + e.code);
          sendInput(id, { t: 'key', a: 'down', key: e.key, code: e.code, vk: e.keyCode || 0, modifiers: mods });
        }
        return;
      }
      if (e.key.length === 1) {
        e.preventDefault();
        sendInput(id, { t: 'text', text: e.key });
      }
    });

    card.el.addEventListener('keyup', (e) => {
      if (e.target.closest('button, input, textarea')) return;
      const mods = MOD(e);
      const sp = SPECIAL[e.key];
      if (sp && pressed.has('sp:' + e.code)) {
        pressed.delete('sp:' + e.code);
        sendInput(id, { t: 'key', a: 'up', key: e.key, code: sp.code, vk: sp.vk, modifiers: mods });
      } else if (pressed.has('mod:' + e.code)) {
        pressed.delete('mod:' + e.code);
        sendInput(id, { t: 'key', a: 'up', key: e.key, code: e.code, vk: e.keyCode || 0, modifiers: mods });
      }
    });

    card.el.addEventListener('compositionstart', () => { composing = true; });
    card.el.addEventListener('compositionend', (e) => {
      composing = false;
      if (e.data) sendInput(id, { t: 'text', text: e.data });
    });
  }

  const SPECIAL = {
    Enter: { vk: 13, code: 'Enter', text: '\r' },
    Backspace: { vk: 8, code: 'Backspace' },
    Tab: { vk: 9, code: 'Tab' },
    Escape: { vk: 27, code: 'Escape' },
    Delete: { vk: 46, code: 'Delete' },
    ArrowLeft: { vk: 37, code: 'ArrowLeft' },
    ArrowUp: { vk: 38, code: 'ArrowUp' },
    ArrowRight: { vk: 39, code: 'ArrowRight' },
    ArrowDown: { vk: 40, code: 'ArrowDown' },
    Home: { vk: 36, code: 'Home' },
    End: { vk: 35, code: 'End' },
    PageUp: { vk: 33, code: 'PageUp' },
    PageDown: { vk: 34, code: 'PageDown' },
    Insert: { vk: 45, code: 'Insert' },
    F5: { vk: 116, code: 'F5' },
  };

  function createCard(cell) {
    const card = { id: cell.id, name: cell.name, enabled: !!cell.enabled, online: false, hasFrame: false, streaming: false, vpW: 0, natW: 0, vpMode: 'fit', fitSent: '', fitTimer: 0, fitBusy: false, fitFailAt: 0, srvFit: null, vpHoldUntil: 0, screen: null };
    if (!cell.enabled) {
      const d = el('div', 'cell placeholder');
      d.appendChild(el('div', 'ph-name', cell.name));
      d.appendChild(el('div', 'ph-sub', `${cell.id} · 端口 ${cell.port} · 待接入`));
      let host = cell.startUrl || '';
      try { host = new URL(cell.startUrl).host; } catch {}
      if (host && host !== 'about:blank') d.appendChild(el('div', 'ph-sub', host));
      card.el = d;
      grid.appendChild(d);
      return card;
    }

    const root = el('div', 'cell');
    root.tabIndex = 0;
    root.dataset.cell = cell.id;

    const head = el('div', 'cell-head');
    const dot = el('span', 'dot gray');
    const name = el('span', 'cell-name', cell.name);
    // 小图钉标签：钉住=常驻（默认前四格）；点一下钉/摘
    const PIN_SVG = '<svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true"><path d="M16 9V4h1a1 1 0 0 0 0-2H7a1 1 0 0 0 0 2h1v5c0 1.66-1.34 3-3 3v2h5.97v7l1 1 1-1v-7H19v-2c-1.66 0-3-1.34-3-3z"/></svg>';
    const bPin = el('button', 'pin-tag');
    bPin.type = 'button';
    bPin.tabIndex = -1;
    bPin.innerHTML = PIN_SVG + '<span class="pin-text">常驻</span>';
    const pinText = bPin.querySelector('.pin-text');
    const port = el('span', 'cell-port', `:${cell.port}`);
    const spacer = el('span', 'cell-spacer');
    const btns = el('div', 'cell-btns');
    // 放大按钮（仅六格均等时显示）：一键放大这一格 → 主格 1:1 清晰显示
    const bEnlarge = el('button', 'btn opt btn-enlarge', '⤢');
    bEnlarge.type = 'button';
    bEnlarge.tabIndex = -1;
    bEnlarge.title = '放大这一格（主格 1:1 显示；等同双击标题栏）';
    const bLaunch = el('button', 'btn primary', '▶');
    bLaunch.title = '在后台启动该格 Chrome（屏外，不抢焦点）';
    const bReload = el('button', 'btn opt', '↻');
    bReload.title = '刷新页面';
    const bBack = el('button', 'btn opt', '←');
    bBack.title = '后退';
    const bClose = el('button', 'btn close', '✕');
    bClose.title = '关闭该格（关掉它自己的 Chrome 实例、释放内存；登录态留在 F 盘 profile，点 ▶ 可再拉起）';
    [bEnlarge, bLaunch, bReload, bBack, bClose].forEach((b) => { b.tabIndex = -1; btns.appendChild(b); });
    head.append(dot, name, bPin, port, spacer, btns);

    const meta = el('div', 'cell-meta');
    // 地址栏：可直接输入任意网址，回车 → 该格跳转并记住为它以后启动的默认网址
    const url = el('input', 'cell-url');
    url.type = 'text';
    url.spellcheck = false;
    url.autocomplete = 'off';
    url.placeholder = '输入网址，回车跳转（会记住为该格默认网址）';
    url.value = cell.startUrl || '';
    const badge = el('span', 'cell-badge', '离线');
    meta.append(url, badge);

    const screen = el('div', 'screen');
    const canvas = el('canvas');
    canvas.width = 640;
    canvas.height = 430;
    const ctx = canvas.getContext('2d', { alpha: false });
    const overlay = el('div', 'screen-overlay', '正在接收画面…');
    screen.append(canvas, overlay);

    const foot = el('div', 'cell-foot');
    const label = el('span', 'cell-label', '');
    const stats = el('span', 'cell-stats', '');
    // 视口模式切换：适配格框（1:1）↔ 桌面宽（≈1280 桌面布局，整页按比例缩小；淘宝扫码登录等桌面页面用）
    const bVp = el('button', 'btn opt btn-vp', '适配 1:1');
    bVp.type = 'button';
    bVp.tabIndex = -1;
    foot.append(label, stats, bVp);

    root.append(head, meta, screen, foot);
    grid.appendChild(root);

    Object.assign(card, { el: root, dot, badge, url, canvas, ctx, screen, overlay, label, stats, bVp, bEnlarge, bLaunch, bReload, bBack, bClose, bPin, pinText, pinned: !!cell.pinned });

    // 画面区尺寸一变（放大/回六格/换停靠/调比例/窗口缩放）→ 通知服务端把该格页面视口调成格框大小
    try {
      card.ro = new ResizeObserver(() => scheduleFit(card));
      card.ro.observe(screen);
    } catch {}

    url.addEventListener('focus', () => { try { url.select(); } catch {} });
    url.addEventListener('click', (e) => e.stopPropagation());
    url.addEventListener('dblclick', (e) => e.stopPropagation());
    url.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') {
        e.preventDefault();
        const v = url.value.trim();
        if (!v) return;
        url.blur();
        toast(`正在跳转：${cell.name} → ${v}`);
        post(`/api/cell/${cell.id}/nav`, { url: v }).then((r) => {
          if (!r.ok) { toast('打不开：' + (r.error || '未知错误')); refresh(); return; }
          toast(`${cell.name} → ${r.url}${r.launched ? '（已自动拉起该格）' : ''}`);
          refresh();
        });
      } else if (e.key === 'Escape') {
        e.preventDefault();
        url.blur();
        refresh();
      }
    });

    bPin.addEventListener('click', async (e) => {
      e.stopPropagation();
      if (bPin.disabled) return;
      const want = !card.pinned;
      bPin.disabled = true;
      toast(want ? `正在把 ${cell.name} 钉为常驻并拉起…` : `正在摘掉 ${cell.name} 的图钉…`);
      const r = await post(`/api/cell/${cell.id}/pin`, { pinned: want });
      bPin.disabled = false;
      if (!r.ok) { toast('图钉切换失败：' + (r.error || '未知错误')); return; }
      toast(want ? `${cell.name} 已钉住（常驻）` : `${cell.name} 已摘图钉（非常驻 · 登录态保留，用到再点 ▶）`);
      refresh();
    });
    bLaunch.addEventListener('click', async (e) => {
      e.stopPropagation();
      bLaunch.disabled = true;
      toast(`正在后台拉起 ${cell.name}（屏外运行，不抢焦点）…`);
      const r = await post(`/api/cell/${cell.id}/launch`);
      if (!r.ok) toast(`${cell.name} 启动失败：${r.error || '未知错误'}`);
      bLaunch.disabled = false;
      refresh();
    });
    // 离线遮罩也可点击启动
    overlay.addEventListener('click', () => { if (!card.online) bLaunch.click(); });
    bClose.addEventListener('click', async (e) => {
      e.stopPropagation();
      await post(`/api/cell/${cell.id}/close`);
      toast(`${cell.name} 已关闭（Chrome 已退出、内存已释放；登录态保留，点 ▶ 可再拉起）`);
      refresh();
    });
    bEnlarge.addEventListener('click', (e) => { e.stopPropagation(); setMode('focus', cell.id); });
    bVp.addEventListener('click', (e) => {
      e.stopPropagation();
      if (!card.online) return;
      if (card.vpMode === 'natural') { adjustViewport(cell.id, 0, { reset: true }); return; }   // 桌面宽 → 回适配格框
      setDesktop(cell.id);                                                                     // 适配/手动 → 切桌面宽
    });
    bReload.addEventListener('click', (e) => { e.stopPropagation(); sendInput(cell.id, { t: 'nav', a: 'reload' }); });
    bBack.addEventListener('click', (e) => { e.stopPropagation(); sendInput(cell.id, { t: 'nav', a: 'back' }); });

    // 双击标题栏：六格模式 → 放大该格；主格模式 → 回到六格均等
    head.addEventListener('dblclick', (e) => {
      e.preventDefault();
      if (card.justDraggedAt && performance.now() - card.justDraggedAt < 400) return;
      if (mode === 'grid') setMode('focus', cell.id);
      else if (mainId === cell.id) setMode('grid');
      else setMain(cell.id);
    });

    wireScreen(card, cell.id);
    root.addEventListener('pointerdown', (e) => beginSideDrag(e, card, cell.id));
    return card;
  }

  function drawFrame(card, bmp) {
    const c = card.canvas;
    if (c.width !== bmp.width) c.width = bmp.width;
    if (c.height !== bmp.height) c.height = bmp.height;
    card.ctx.drawImage(bmp, 0, 0);
    bmp.close();
    if (!card.hasFrame) {
      card.hasFrame = true;
      if (card.online) card.overlay.hidden = true;
    }
  }

  // 二进制帧流（全格合一）：所有格子共用 1 条连接，帧 = 4 字节大端长度(1+N) + 1 字节格序号(对应 status.cells 顺序) + JPEG。
  // 为什么不每格一条流：Chrome 对同一 host 最多 6 条 HTTP/1.1 连接，6 格各开一条会把连接池占满，
  // /api/status、点击转发、适配视口等请求全被排队，HUD 看起来像"卡死"。合一后只占 1 条，剩 5 条给接口。
  const allStream = { started: false, streaming: false };
  async function startAllStream() {
    if (allStream.streaming) return;
    allStream.streaming = true;
    try {
      const res = await fetch('/stream-all', { cache: 'no-store' });
      if (!res.ok || !res.body) throw new Error('HTTP ' + res.status);
      const reader = res.body.getReader();
      let buf = new Uint8Array(0);
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        const merged = new Uint8Array(buf.length + value.length);
        merged.set(buf, 0);
        merged.set(value, buf.length);
        buf = merged;
        let off = 0;
        while (buf.length - off >= 5) {
          const len = ((buf[off] << 24) | (buf[off + 1] << 16) | (buf[off + 2] << 8) | buf[off + 3]) >>> 0;
          if (len > 5_000_000) throw new Error('bad frame length');
          if (buf.length - off < 4 + len) break;
          const idx = buf[off + 4];
          const jpg = buf.subarray(off + 5, off + 4 + len);
          off += 4 + len;
          const id = order[idx];
          const card = id ? cards.get(id) : null;
          if (!card || !card.canvas) continue;
          try {
            const bmp = await createImageBitmap(new Blob([jpg], { type: 'image/jpeg' }));
            drawFrame(card, bmp);
          } catch {}
        }
        if (off > 0) buf = buf.slice(off);
      }
    } catch (e) {
      console.warn('[stream-all] stream error:', e && e.message ? e.message : e);
    }
    allStream.streaming = false;
    setTimeout(startAllStream, 1500);
  }

  // 格子离线：把画布清成深色空屏（不残留最后一帧，避免"点了 ✕ 看起来像没关"）
  function clearCellFrame(card) {
    if (!card.hasFrame) return;
    card.hasFrame = false;
    try {
      const c = card.canvas;
      card.ctx.fillStyle = '#0a0e15';
      card.ctx.fillRect(0, 0, c.width, c.height);
    } catch {}
  }

  function updateCard(card, cell) {
    if (!cell.enabled || !card.canvas) return;
    const wasOnline = card.online;
    const online = cell.state === 'online';
    card.online = online;
    if (online && !wasOnline) { card.fitSent = ''; scheduleFit(card, 80); }   // 刚上线：按当前格框补发适配
    card.el.classList.toggle('offline', !online);
    if (!online) clearCellFrame(card);
    card.pinned = !!cell.pinned;
    card.bPin.classList.toggle('pinned', card.pinned);
    card.pinText.textContent = card.pinned ? '常驻' : '非常驻';
    card.bPin.title = card.pinned
      ? '常驻已钉住：点一下摘掉图钉 → 关掉该格 Chrome、不再自动启动（登录态保留在它自己的 profile，用到再点 ▶ 拉起）'
      : '非常驻（按需/轮换）：点一下钉上图钉 → 设为常驻并立刻拉起，下次开机自动启动';

    card.dot.className = 'dot ' + (online ? cell.level : 'gray');
    card.badge.className = 'cell-badge ' + (online ? cell.level : 'gray');
    card.badge.textContent = online ? (LOGIN_TEXT[cell.loginState] || cell.loginState) : '离线';

    const u = cell.url || cell.startUrl || '';
    // 正在输入时不覆盖；没聚焦时显示当前页面地址（离线则显示该格默认启动网址）
    if (document.activeElement !== card.url) card.url.value = u;
    card.url.title = `${online ? '当前页面' : '默认启动网址'}：${u}\n改网址：点这里输入新网址，回车 → 立刻跳转并记住为这格以后默认（离线格会先自动拉起；Esc 取消）`;

    card.label.textContent = online ? cell.label : (cell.error || 'Chrome 未启动');

    const vp = cell.viewport || { w: 0, h: 0 };
    if (vp.w) card.vpW = vp.w;
    if (cell.naturalWidth) card.natW = cell.naturalWidth;
    card.srvFit = cell.fitBox || null;
    // 刚在本地切过模式（桌面宽/手动）的 3 秒内，不让还没更新的 status 把模式改回去
    if (performance.now() > (card.vpHoldUntil || 0)) card.vpMode = cell.vpMode || (cell.fitBox ? 'fit' : 'natural');
    // 服务端从没收到过格框尺寸（新格/state.json 丢失）：HUD 在线时自动补发一次适配
    if (online && cell.vpMode === 'natural' && !cell.fitBox) { card.fitSent = ''; scheduleFit(card, 60); }
    const manual = card.vpMode === 'manual';
    const desktop = card.vpMode === 'natural';
    const vpTag = manual ? (vp.w < vp.h ? '竖屏·手动' : '窄屏·手动') : (card.vpMode === 'fit' ? '适配' : (desktop ? '桌面宽' : ''));
    card.stats.textContent = online
      ? `fps ${cell.fps} · ${vp.w}×${vp.h}${vpTag ? ' ' + vpTag : ''} · 帧#${cell.frameSeq}`
      : '—';
    card.stats.classList.toggle('emu', manual || desktop);
    card.stats.title = online
      ? `页面视口 ${vp.w}×${vp.h} CSS px${manual ? '（手动微调的宽度）' : (desktop ? '（桌面宽：整页按比例缩小显示，保留桌面布局）' : '（自动适配当前格框：视口 = 格子画面区，1:1 不缩放）')} · 清晰度档：${cell.screencast?.tier || '-'} · Ctrl+滚轮 / Ctrl+加减 手动调视口宽，Ctrl+0 回适配格框`
      : '';
    card.bVp.textContent = desktop ? '桌面宽' : (manual ? '手动宽' : '适配 1:1');
    card.bVp.classList.toggle('desktop', desktop);
    card.bVp.classList.toggle('manual', manual);
    card.bVp.disabled = !online;
    card.bVp.title = desktop
      ? '当前：桌面宽（≈1280 桌面布局，整页按比例缩小显示）。点击回「适配格框」1:1'
      : (manual ? '当前：手动宽度。点击切到「桌面宽」；Ctrl+0 回适配格框' : '当前：跟随格框 1:1 不缩放。点击切到「桌面宽」（≈1280 桌面布局，整页缩小显示；适合淘宝扫码登录等桌面页面）');

    if (online && card.hasFrame) {
      card.overlay.hidden = true;
      card.overlay.classList.remove('clickable');
    } else {
      card.overlay.hidden = false;
      card.overlay.textContent = online
        ? '正在接收画面…'
        : (cell.error ? `● ${cell.error}` : '● 离线：Chrome 未启动｜点 ▶ 或点这里重新拉起');
      card.overlay.classList.toggle('clickable', !online);
    }

    card.bLaunch.disabled = online;
    card.bLaunch.style.display = online ? 'none' : '';
    card.bReload.disabled = !online;
    card.bBack.disabled = !online;
    card.bClose.disabled = !online;
  }

  let refreshing = false;
  let assetVer = 0;   // 前端资源版本（服务端按 app.js/style.css/index.html 的 mtime 算）：改了前端文件后 HUD 自动刷新，不用手动 F5
  async function refresh() {
    if (refreshing) return;
    refreshing = true;
    try {
      const r = await fetch('/api/status', { cache: 'no-store' });
      const data = await r.json();
      if (data.assetVer) {
        if (assetVer && data.assetVer !== assetVer) { location.reload(); return; }
        assetVer = data.assetVer;
      }
      const ids = data.cells.map((c) => c.id);
      const orderChanged = ids.join(',') !== order.join(',');
      if (orderChanged) order = ids;
      let created = false;
      for (const cell of data.cells) {
        let card = cards.get(cell.id);
        if (!card) {
          card = createCard(cell);
          cards.set(cell.id, card);
          created = true;
        }
        updateCard(card, cell);
      }
      if (!allStream.started && order.length) { allStream.started = true; startAllStream(); }
      if (created || orderChanged) {
        if (!mainId) mainId = order.find((x) => cards.get(x)?.enabled) || order[0];
        updateLayoutButton();
        applyLayout(false);
      }
      reconcileFits();   // 视口对账：服务端 fitBox 与当前格框不一致（放大没跟上/漏发/失败/重启）→ 自动补发
      const t = new Date().toLocaleTimeString('zh-CN', { hour12: false });
      serverInfo.textContent = `服务运行 ${data.server.uptimeSec}s · 状态更新 ${t}`;
    } catch (e) {
      console.error('refresh failed:', e);
      serverInfo.textContent = '中控台服务未响应…';
    } finally {
      refreshing = false;
    }
  }

  document.getElementById('btnLaunchAll').addEventListener('click', async () => {
    const r = await fetch('/api/status', { cache: 'no-store' }).then((x) => x.json()).catch(() => null);
    if (!r) return;
    for (const c of r.cells) {
      if (c.enabled && c.state !== 'online') await post(`/api/cell/${c.id}/launch`);
    }
    toast('已尝试启动全部启用的格子');
    refresh();
  });

  refresh();
  setInterval(refresh, 1200);
})();
