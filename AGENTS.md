# AGENTS.md — 给 AI 协作者的仓库索引与规则契约

> 这份文件写给来读、改、扩展本项目的 AI 编程助手（以及想快速定位代码的人）。
> 人类用户看 `README.md` 即可，不看这份。文中行号只是参考（随提交漂移），**定位以函数名/常数名为主**。

## 1. 项目一句话

`win-workbench` 是一个纯本地的 Windows 桌面工作台，包含**两个互相独立**的组件：

| 目录 | 组件 | 技术栈 | 职责 |
|---|---|---|---|
| `sidedock/` | SideDock 停靠栏 + 悬浮球 | Python 3.10+、Pillow、纯 `ctypes` Win32 API（**不用 pywin32**） | 窗口卡片停靠栏（台前调度式）、悬浮球、九宫格小窗托盘、窗口平铺与主次工作区排布 |
| `console/` | Chrome 多格中控台 | Node.js 22+（**零 npm 依赖**，原生 `http` + 原生 `WebSocket`） | 同时拉起 N 个相互隔离 profile 的 Chrome 实例（屏外运行），用本地网页实时投屏并转发键鼠 |

两组件互不依赖：可以只运行一个。中控台放在屏幕外（默认 `-32000,-32000`）的 Chrome 窗口**不会**出现在停靠栏里（停靠栏枚举时会排除屏外窗口）。

## 2. 文件索引

### `sidedock/`

- `run_dock.py` — **启动器（推荐入口）**：`pythonw.exe -S run_dock.py` 或 `python sidedock/run_dock.py`。
  用 `-S` 跳过 site 初始化加速启动；先只 `FindWindowW("AtriumSideDock")` 检查已有实例，有则发 `0x8001` 唤回并秒退（热启动几十毫秒），没有再 `import sidedock; sidedock.main()`。
- `start-sidedock.bat` — Windows 一键启动（给不敲命令的用户）：找 `py -3`/`python` → 缺 Pillow 自动 `pip install pillow` → `pythonw` 启动 `run_dock.py`；`requirements.txt` 只有 `pillow>=9.0`。
- `sidedock.py` — 全部逻辑都在这一个文件（约 5000 行）。单文件是刻意设计：无包管理、拷走即用、AI 改起来不用跨文件追引用。**不要擅自拆成多文件包**，除非用户明确要求。

`logo64.png`（如有）是悬浮球图标；发布版中路径 `LOGO_FILE` 指向它。

### `console/`

- `server.mjs` — 本地 HTTP 服务（默认 `127.0.0.1:8788`）：每格一条 CDP 长连接收 `Page.startScreencast` JPEG 帧，以 multipart 流推给浏览器 `<img>`；接收键鼠事件转发 CDP。
  - 主要路由：`GET /api/status`、`GET /stream-all`、`GET /stream/:id`、`POST /api/input/:id`（键鼠输入）、`GET/POST /api/cell/:id/(page|eval)`、`POST /api/cell/:id/(launch|close|flag|viewport|pin|nav|fit)`、`POST /api/tier`。
- `start.mjs` — 命令行启动器：`node start.mjs up|ensure|down|status`（`up` 拉起格子 Chrome 并前台启动服务）。
- `start-console.bat` — Windows 一键启动：查 `node` → 缺 `config.json` 时跑 `init-config.mjs` → `node start.mjs up`。`init-config.mjs` 从 `config.example.json` 生成 `config.json`（不覆盖已有；`profileRoot` 默认仓库旁 `profiles/`；`chromePath` 按 `CHROME_PATH` 与常见安装路径自动探测）。
- `svc.mjs` — 服务常驻入口（分离进程用，stdout/异常写 `server.log`）；`boot.mjs` — 开机自启/静默拉起包装器（`--detach`、`--noshow`）。
- `lib/cdp.mjs` — 极简 CDP WebSocket 客户端；`lib/chrome.mjs` — 格子 Chrome 的启动/检测/关闭与配置加载（`loadConfig`、`ensureCell`、`closeCell`、`cellInfo`、`isAlive`）。
- `public/index.html`、`public/app.js`、`public/style.css` — 中控台前端；`public/selftest.html` — 自检页面。
- `config.example.json` — 配置模板，复制为 `config.json`（本机文件，已 gitignore）。关键字段：`chromePath`、`profileRoot`、`windowSize`、`windowPosition`（默认 `-32000,-32000`）、`console.port`（默认 8788）、`screencast`（JPEG 质量与分辨率上限）、`cells[]`（`id/port/profileDir/startUrl/enabled/pinned`）。
- `tools/` — 自检与性能脚本（`node tools/selftest.mjs [cellId]` 验证投屏/输入/状态）。

## 3. 运行、预览与自测（改完必须做）

### 3.1 无干扰预览（最安全，先跑这个）

```bash
python sidedock/sidedock.py --preview preview.png
```

不创建任何窗口、不动用户桌面，只离屏渲染一帧停靠栏画面存成 PNG（`--edge=left|right|top|bottom` 可指定边）。发布版首次调用 Pillow 需能 import：开发机若把 Pillow 装在非默认路径，可设环境变量 `SIDEDOCK_PYLIBS=<Pillow 所在目录>`。改绘制/几何代码后先跑这个确认没报错、版式没歪。

### 3.2 运行（会作用于真实桌面，先征求用户同意）

```bash
pip install pillow
python sidedock/run_dock.py      # 或直接 python sidedock/sidedock.py
```

正常启动后：**首次运行会自动播放一次 4 步新手引导**（`state.json` 里记 `help_seen`）。重启进程默认**不会**重播引导；右键菜单「使用说明（4 步新手引导）」可随时手动打开。

### 3.3 内部调试通道（自动化测试用，重要）

停靠栏主窗口类名 `AtriumSideDock`，处理自定义消息（见 `dock_proc` 内 `msg == 0x8002` 分支）：

- 发送方式：`SendMessageTimeoutW(dock_hwnd, 0x8002, wparam, code, SMTO_ABORTIFHUNG=0x0002, timeout_ms=1500, &res)`
- `code` 取值（`lParam`）：

| code | 动作 | 备注 |
|---|---|---|
| 1 | `refresh_windows()` + 写 `debug.json` | 诊断快照，主测试读它 |
| 2 | `tile_layout()` | 等大平铺（= 一键整理） |
| 3 | `tile_minimize()` | 全部最小化收起（露桌面） |
| 4 | `tile_restore()` | 按 `TILE_RECTS` 原样还原（右键菜单项） |
| 5 | `arrange_all()` | = 一键整理 |
| 6 | `_HUMAN_INPUT[0] = time.time()` | 测试用：假装“人刚动过鼠标键盘” |
| 7 | 把 `wparam` 指定的 hwnd 从九宫格小窗放回大卡片 | 测试用 |
| 8 | `main_workspace()` | = 右键「主工作区」 |
| 9 | `probe_blank = _is_blank_point(...)` | `wparam` 打包 `(y << 32) \| x`，结果写进 `debug.json` 的 `probe_blank` |
| 10 / 11 / 12 | `show_help()` / `close_help()` / 重播新手引导 | 10=开始引导，11=关闭，12=清 `help_seen` 后立刻重播并重新写入 `help_seen=True` |
| `0x8001` 消息 | 唤回已运行的停靠栏 | 发 `0x8001`（wparam/lParam=0）而不是 `0x8002`；`run_dock.py` 热启动用的就是它 |

`debug.json`（位于运行目录 `BASE` 下）字段：`tile`（`None`/`"tile"`/`"min"`）、`focus`（聚焦大窗 hwnd 或 None）、`main`、`tile_order`、`tile_rects`（**窗口矩形**，非可见矩形）、`wins`（含 `small/pinned/resting/visible/iconic/rect`）、`tileable`、`fg`、`guide_open`、`guide_step`、`guide_n`。

也可通过 Python 直接导入模块做**离线**单测（`importlib` 加载 `sidedock.py` 文件执行，不会自动进 `main()`），直接调 `_guide_steps()`、`render_guide_frame(i)` 等纯函数验证几何和文案，不动桌面。

## 4. `sidedock.py` 代码结构索引

| 区域 | 起始行（参考） | 内容与关键函数 |
|---|---|---|
| Win32 常量/结构体/函数签名 | ~63 | 所有 `user32/gdi32/dwmapi/ole32` 声明、`WNDPROC` 回调类型、`BITMAPINFOHEADER` 等 |
| 状态持久化 | ~389 | `load_state` / `save_state` / `STATE`：`state.json` 存 `edge`、`ball_x/ball_y`、`hidden`、`pin_*`、`help_seen` 等 |
| 字体/绘制工具 | ~412 | `font(size, bold)`（微软雅黑，带缓存）；颜色、圆角工具 |
| 任务数据轮询 | ~539 | `poll_tasks` / `poll_worker`：后台线程读任务 JSONL（`JSONL_GLOB` 环境变量可配，不配置则任务面板为空），不碰主线程 |
| 窗口枚举与快照缓存 | ~641 | `enum_candidates`（802）、`refresh_windows`（870）、`_dbg_dump`（969）、`on_desk(w)`；全局 `WINS` 列表、排除 `Atrium*` 类名 |
| 几何 | ~1019 | `compute_geo` / `sync_geo` / `workarea`（796）/ `card_target` / `card_rect_local` / `tray_rect`；`GEO` 对象（`win_x/win_y/ow/oh/box_x/main_rect/tray_y_exp` 等），`main_rect` 为扣除停靠栏后的主工作区矩形 |
| 3D 投影 / 图标 / 卡片贴图 | ~1184~1650 | Atrium 风格透视卡片渲染、应用图标提取、卡片状态胶囊（「已打开 / 已收起」，依据 `on_desk` 实时状态） |
| 面板小部件 / 动画 / 合成 | ~1669~1935 | 停靠栏主画面 `render_overlay` |
| Genie 飞入动画 | ~1938 | 最小化吸入卡片动画、DIB 表面缓存（`genie_surface`） |
| 悬浮球 | ~2397 | `show_ball`（绘制并 `update_layered` 贴图）、`raise_ball`（引导打开时暂停置顶） |
| 命中测试与动作 | ~2479~2650 | `hit`、卡片点击 `promote`（2600）、`batch_promote`（多选）、`close_window`、`arrange_all`（= `tile_layout`） |
| **平铺/主次排布核心** | **~2657~3020** | 见下方「5. 核心函数地图」 |
| 快照线程 | ~3219 | `snap_worker`：后台抓窗口缩略图缓存到 `SNAPS`（不在主线程 `PrintWindow`） |
| 主循环 `tick` / 自动主窗口 | ~3219~3660 | `tick`（3252 段，60fps 帧节拍）、`auto_main_step`（3256）、`dock_proc`（3688，含 `0x8001`/`0x8002` 消息处理与右键菜单 cmd） |
| 窗口过程与右键菜单 | ~3660 | `close_window`（WM_CLOSE 优雅关闭）、菜单构建（`201` 一键整理、`204` 主工作区、`205` 全部暂时收起/还原窗口、`206` 使用说明、`202` 隐藏停靠栏、`203` 退出、`300-303` 停靠位置）、`ball_proc`（悬浮球左键 `ball_cycle`、右键菜单） |
| **新手引导** | ~3977 | `_guide_steps`（3983）、`render_guide_frame`（4045）、`guide_render_current`、`guide_next`（4132）、`help_proc`（4142）、`show_help`（4167）、`close_help`（4206）；全局 `HELPW`、`_GUIDE` |
| 前台/最小化事件钩子 | ~4530 | `reg_class`、`on_foreground`（忽略 `Atrium*` 自家窗口与任务栏；平铺态下直接 return 不 promote）、`on_minimize` |
| 平铺态双击「空白」判定 | ~4708 | `_uia_hit`（UIA `ElementFromPoint` + `ControlType/Name`）、`_msaa_hit`（`AccessibleObjectFromPoint` 角色）、`_is_blank_point` |
| 平铺态鼠标交互 | ~4820 | `_tile_mouse_up`、`_apply_tile_queue`（主循环里执行双击/拖拽结果）、`ll_kb`、`ll_mouse`（低层鼠标钩子） |
| 程序入口 | ~4942 | `main()`：`--preview` 分支、单实例唤回、创建 `DOCK/BALLW/GENW` 分层窗口、装钩子、首次引导判断、`60fps` 主消息循环 |

### 关键全局状态（改排布逻辑前先看这张表）

- `TILE_STATE`：`None`（普通舞台态）/ `"tile"`（平铺中，含等大与聚焦）/ `"min"`（从平铺全部收起露桌面）。
- `TILE_FOCUS`：当前聚焦大窗的 hwnd；`None` 表示等大网格。
- `TILE_ORDER`：平铺顺序（聚焦态是 `[大窗, 其余...]`）。`TILE_RECTS`：各窗口应处的**窗口矩形**（含隐形边框，守护按它比对 `GetWindowRect`）。
- `_FOCUS_MEM[0]`：「主工作区」记忆的上次大窗（切回等大平铺不清）。
- `_MIN_SAVED_FOCUS[0]`：本次收起露桌面前是否聚焦、大窗是谁（悬浮球第二下据此还原形态）。
- `_TILE_DRAGGING`：用户按着左键期间**真的拖动了**的窗口 hwnd 集合；`_TILE_USER_TS`：用户最近拖拽时刻；`_TILE_FIX_T`：守护拉回节流（0.5s）。
- `_TILE_MOUSE["down"]` / `_TILE_Q` / `_TILE_LASTCLICK`：钩子 → 主循环的鼠标队列与双击识别（0.5s、位移 ≤8px）。
- `RESTING`：内部“已收起”标记（仅作辅助判断，显示状态以 `on_desk` 真实窗口状态为准）。
- `SUPPRESS`：时间戳，在此之前 `on_foreground` 不做 promote（避免程序自己设位后被当作用户切换）。
- `HIDDEN`：停靠栏隐藏（悬浮球仍在）。

## 5. 交互契约（已和产品主人逐条确认，除非用户明确要求，禁止改回去）

1. **关窗口不自动重排**：平铺态下关掉或最小化某个窗口，剩下的窗口**原地不动**（位置大小不变）；新开的窗口也不自动塞进格子。只有用户明确点「一键整理」/「平铺」才按当前数量重排。
   - 实现要点：`tick` 里**没有**自动重排（`_TILE_REFLOW_AT` 保持 0）；要查 `_tileable()` 一律以真实窗口状态判断，并先看是否调了 `refresh_windows()`。
2. **「一键整理」= 等大平铺**（`tile_layout`）：按此刻开着的可平铺窗口数量排 `_tile_grid`（1 满屏、2 两栏、3 三栏、4 2×2、5 上 3 下 2 拉宽铺满、6 3×2）；**丢弃**用户手动调过的大小（清 `_TILE_USER_TS` 与 `_TILE_DRAGGING`）；从 `"min"` 态调用会先 `ShowWindow(9)` 还原 `TILE_ORDER` 内窗口再平铺；连点两次结果一致。
3. **悬浮球左键（`ball_cycle`）两态循环**：
   - `TILE_STATE == "tile"` → `tile_minimize()`（全部最小化露桌面，记 `_MIN_SAVED_FOCUS[0] = TILE_FOCUS`）。
   - 其它态（含 `"min"`）→ 先 `tile_layout()` 把窗口放回来；若 `_MIN_SAVED_FOCUS` 非空则再 `tile_focus(它)`，**恢复收起前的大/小主次排布**（若该大窗已被关，`tile_focus` 返回 False，保持等大平铺）。
4. **右键「主工作区」（`main_workspace`）**：恢复 `_FOCUS_MEM` 记住的大窗为大的「1 大 + 其余小」布局；记忆失效时退回进入前的 `MAIN`、再退回 `TILE_ORDER` 第一个。当前不在平铺态（普通态或 min 态）会先 `tile_layout()` 再 `tile_focus(target)`。在 `tile_focus` 成功末尾更新 `_FOCUS_MEM[0] = hwnd`。
5. **平铺态单击不放大**：用户会在 3~4 个窗口间交替打字/点发送/点搜索，单击任何位置（含输入框、按钮、标题栏、空白）都**绝不**触发 promote 或布局变化；`on_foreground` 在 `TILE_STATE is not None` 时直接 return。
6. **双击语义**（`_apply_tile_queue`，位移 ≤10 且 ≤0.5s、≤8px 内算双击）：
   - `TILE_FOCUS is None`（等大态）：双击空白（`_is_blank_point` 为 True）→ `tile_focus(hwnd)`。
   - `hwnd == TILE_FOCUS`（已是大窗）：双击它的空白 → `tile_layout()` 回等大平铺。
   - 其它窗口（旁边的小窗）：双击它**任意位置**（不看空白与否）→ `tile_focus(hwnd)`，快速轮动换主窗。
7. **聚焦布局几何（`tile_focus`）**：大窗在左，右侧一列小窗；`m = g = 6`，`sw = round((inner_w - g) * 0.24)`（下限 140），`big_w = inner_w - sw - g`；`k` 个小窗平分 `inner_h`（整除余数摊给前几个，高度差 ≤1px），小窗列上沿/下沿与主区齐平 = 与大窗齐平。
8. **可见矩形对齐（重要，踩过坑）**：Win10/11 窗口 `GetWindowRect` 含隐形边框（Chromium 系常左/右/下各 7px，有的应用是 0）。排布时**先按肉眼可见矩形计算目标**（所有缝 6px、四边齐平），再用 `_win_insets`（`DwmGetWindowAttribute` 的 `DWMWA_EXTENDED_FRAME_BOUNDS = 9`）和 `_winrect_for_visible` 把各窗口自己的隐形边框补回去再 `SetWindowPos`。直接按 `GetWindowRect` 对齐会出现大窗和小窗之间缝 13px、底部不齐的“没对齐感”。
9. **平铺守护只认“真拖拽”**：`tick` 守护在左键按着期间，只有当窗口矩形相对 `TILE_RECTS` 变化 **>2px 且非 `IsZoomed`** 才记入 `_TILE_DRAGGING`（单击后程序自变大/最大化不算用户摆位，松手后拉回格子）。松手（`dist > 10` 或 `_TILE_DRAGGING` 中有记录）把当前真实矩形写进 `TILE_RECTS`，守护之后按新值保持；若被拖到屏幕边缘吸成最大化（`IsZoomed`），不吸收，拉回其格子。左键按着期间守护一律不动手。
10. **空白判定宁可不动也不误触（`_is_blank_point`）**：UIA `ControlType` 在 `_UIA_CONTENT_TYPES`（Button/Edit/Text/Hyperlink/ListItem/TabItem 等具体控件）→ False；UIA 返回空名容器时再用 `_msaa_hit` 看角色（在 `_MSAA_CONTENT_ROLES` → False）；两个接口都读不到 → False。UIA/MSAA 调用较重，**只在双击那一帧的主循环里调用一次**，绝不在低层鼠标钩子回调里调用。
11. **普通舞台态的 promote**：非平铺态点卡片/前台切换走 `promote(hwnd)`（主区大窗口 + 其余收后），`auto_main_step` 在主窗口被关掉/收起时把下一张开着的窗口顶上来（`AUTO_MAIN_HOLD`/`CLOSE_HOLD` 时除外）。平铺态完全绕过这套。
12. **使用说明 = 4 步交互式聚光灯引导**（不是纯文字说明卡，用户明确否掉了大段文字方案）：全屏半透明压暗 + 在当前目标区域挖洞加蓝色发光框，旁边挂小气泡，**点左键任意处下一步**、右键或 Esc 直接跳过；共 4 步（① 卡片 ② 九宫格 ③ 悬浮球 ④ 主工作区排布规则），4 下内点完结束。首次启动自动播一次（`state.json` 的 `help_seen`），之后只从右键菜单手动开。
    - 引导窗口类名 `AtriumHelpWin`（`Atrium` 前缀保证不被 `enum_candidates` 收进卡片列表），`on_foreground` 显式忽略 `Atrium*` 类名窗口；引导期间 `raise_ball` 直接返回，防止悬浮球盖住引导遮罩被误点。
    - 改文案只改 `_guide_steps()`；框选位置分别来自 `card_rect_local`（卡片）、`tray_rect`（托盘）、`GetWindowRect(BALLW)`（球）、`GEO.main_rect`（主区）。

13. **原生三按钮不可覆盖（用户明确要求）**：平铺/聚焦态下，窗口自己的最小化、最大化/还原、关闭（叉）必须保持系统原生行为——最小化进任务栏（不吸进卡片/九宫格、不播 genie、其余窗口不动）；最大化保持最大化（守护绝不拉回格子，保留 `TILE_RECTS` 原格子坐标供还原按钮自动落回原位）；关闭直接关窗（其余窗口不动）。点「一键整理」「主工作区」仍是显式重排指令，会把最大化窗口收回重排。除非用户明确要求，禁止改回去。


## 6. 常见坑与工程约定

- **纯 ctypes，无第三方依赖**：除 Pillow 外不要引入 pywin32 / comtypes 等新依赖；COM 调用（UIA）用现成 `_GUID`/`_VAR`/`_vcall` 手写 vtable 索引的写法（`_uia_hit` 可参考）。低层钩子回调里只做 O(1) 记录 + 入队，重活（移窗、UIA、布局）全部交给 `tick` 主循环通过 `_TILE_Q` 消费。
- **`WINS` 缓存 1 秒才刷新一次**：任何遍历“当前开着的窗口”的批量操作（平铺、聚焦、收起）开头必须先 `refresh_windows()`，否则刚打开的窗口会被漏掉。
- **`SetWindowPos` 用 `0x0414`**（`SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOSENDCHANGING`）绕过应用最小宽度限制；贴图用 `update_layered(hwnd, img, x, y)`（内部缓存 32bpp DIB，`genie_surface` 按尺寸缓存最多 6 个表面，缓存可能被驱逐——分层窗口内容已被系统拷贝，驱逐安全）。
- **右键菜单 cmd 编号**：`201` 一键整理（`arrange_all`）、`204` 主工作区（`main_workspace`）、`205` 全部暂时收起 / 还原窗口（`tile_minimize` / `tile_restore`）、`206` 使用说明（`show_help`）、`202` 隐藏/显示停靠栏、`203` 退出、`300-303` 停靠位置（左/右/上/下）。`dock_proc` 里右键菜单分发有两处（菜单非模态分支与 `TrackPopupMenu` 返回后分支），**改菜单项时两处一起改**，并同步检查球右键菜单（`ball_proc`）。
- **测试纪律（很重要，别踩）**：
  - 真实桌面上测试时，**绝不往不属于自己的窗口发 `WM_CLOSE`**；清理测试窗口只关自己开的那个 hwnd（不要用写死的 hwnd 名单——Electron 应用会重建窗口句柄，且用户可能正开着同名新窗口）。
  - 不要假设固定窗口数量（用户会随时开关窗口）；断言按实际 `tile_order` / `tileable` 动态计算；每次 `dock_ctl` 式发消息后等待并确认 `debug.json` 已刷新（`send(1)` 后 `sleep ≥0.2s` 再读）。
  - 读屏幕像素验证对齐时，记得 `vis` 若定义为 `(left, top, width, height)` 就不能当右/下边界用。
  - 本机为中文 Windows，Bash 环境里直接 `powershell` 调用可能被安全策略拦截；需要跑系统交互测试就写成 `.py` 文件用 `python` 执行。
- **发布包与开发版差异**：本仓库 `sidedock.py` 为公开版，路径全部相对化（`BASE = 脚本所在目录`），Pillow 搜索路径走环境变量 `SIDEDOCK_PYLIBS`，快照/JSONL 路径走 `SIDEDOCK_SNAP_GLOB` / `SIDEDOCK_JSONL_GLOB`（默认空 = 关闭对应功能，不硬编码任何用户目录）。移植时保持这一约定，不要写回个人绝对路径，也不要写入真实 token / 密码 / 客户数据。

## 7. `console/` 排布与协作速查

- 起停：`cd console && cp config.example.json config.json && node start.mjs up`（Windows cmd/PowerShell 用 `copy` 代替 `cp`）。自检：`node tools/selftest.mjs`。
- 改前端（格子布局/视口自适应）看 `public/app.js` 与 `server.mjs` 的 `/api/cell/:id/fit|viewport`；改 Chrome 拉起参数/屏外逻辑看 `lib/chrome.mjs`；CDP 协议交互集中在 `lib/cdp.mjs` 和 `server.mjs`。
- 边界原则（README 亦声明）：中控台用于本机已登录账号的正常协作（人扫码/点最后一步，AI 在同一格操作），**不要**往代码里加爬虫、绕过验证码/风控、自动发布或批量自动操作账号的逻辑；遇到验证码应立即停手交给人处理。
