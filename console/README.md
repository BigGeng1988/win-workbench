# console · Chrome 多格中控台

本地 Node 服务（零 npm 依赖，Node 22 原生 `fetch` / `WebSocket`）把多个**独立 Chrome 实例**聚合成一个网页看板。

![中控台总览](../docs/screenshots/console.png)

每个格子 = 一个独立 Chrome 进程：独立 profile、独立调试端口、`--window-position=-32000,-32000` 屏外运行。中控台通过 CDP `Page.startScreencast` 把画面投到格子里，再把鼠标 / 滚轮 / 键盘转发回对应实例。屏幕外的窗口不出现在任务栏、不抢焦点，用户自己的浏览器窗口完全不受影响。

## 特性

- **多格布局**：按窗口尺寸自动选列数，末行居中；双击 / `⤢` 放大单格，`Shift+滚轮` 调比例
- **视口 1:1 自适应**：每格页面视口宽高 = 该格画面区实际 CSS 尺寸，投屏帧像素 = 视口像素，不缩放不发虚；窗口缩放 / 布局变化 / 漏发请求时自动「对账」补发
- **桌面宽模式**：主格底栏一键在「适配 1:1」与「桌面宽（自然视口，整页缩小）」之间切换
- **不抢焦点**：启动前记录前台窗口，若被格子抢走则还原；屏外位置双保险
- **HTTP 接口**：任何本地 AI / 脚本都能通过 `GET /api/status`、`POST /api/input/:id`、`POST /api/cell/:id/fit`、`POST /api/cell/:id/viewport` 等接口操作同一批格子，画面实时同步到看板
- **直连 CDP**：也可以直接连 `http://127.0.0.1:<port>/json` 用 `Runtime.evaluate` 读 DOM / 截图 / 填表
- **登录态**：持久 profile，首次由本人在格子里扫码/验证码登录一次，之后长期保持
- **按需格子**：`pinned:false` 的格子平时不启动，点格子上的 `▶` 才拉起

## 快速开始

### 一键启动（推荐）

双击 **`start-console.bat`**：检查 Node → 首次自动运行 `init-config.mjs` 生成 `config.json`（自动探测 Chrome 路径，profile 目录放到仓库旁 `profiles/`）→ 执行 `node start.mjs up`。就绪后浏览器打开 `http://127.0.0.1:8788/`。

> 生成的 `config.json` 里格子名称/起始页是示例值（example.com 等），按需编辑后重新启动即可。

### 命令行

```bash
cd console
cp config.example.json config.json    # 或 node init-config.mjs 自动生成
# 编辑 config.json：chromePath、profileRoot、cells[].name / port / startUrl / profileDir
node start.mjs up        # 拉起常驻格子 + 启动服务 127.0.0.1:8788
```

浏览器打开 `http://127.0.0.1:8788/`。

### 命令

| 命令 | 作用 |
|---|---|
| `node start.mjs up [--cells cell-1,cell-2]` | 拉起常驻格子 Chrome + 启动中控台服务（前台常驻） |
| `node start.mjs ensure [--cells ...]` | 只拉起格子 Chrome |
| `node start.mjs down` | 关闭所有格子 Chrome（不动你自己的 Chrome） |
| `node start.mjs status` | 查看各格端口 / 页面 |
| `node boot.mjs [--detach] [--noshow]` | 后台静默拉起（开机自启用；`--detach` 派隐藏副本，`--noshow` 不开窗） |
| `node svc.mjs` | 服务入口（独立进程跑服务，日志写 `server.log`） |

开机自启（可选）：`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 加一项
`"C:\Program Files\nodejs\node.exe" "<绝对路径>\boot.mjs" --detach`。

### 配置字段

| 字段 | 说明 |
|---|---|
| `console.host / port` | 中控台服务监听地址，默认 `127.0.0.1:8788` |
| `chromePath` | Chrome 可执行文件路径 |
| `profileRoot` | profile 根目录（每个格子一个子目录，建议放非系统盘） |
| `windowSize` / `windowPosition` | 格子窗口尺寸与初始位置（默认屏外） |
| `screencast.*` | 投屏 JPEG 质量 / 最大宽高 / 主格高清档 |
| `cells[].id / name / port / profileDir / startUrl` | 格子标识、显示名、调试端口、profile 目录、起始页 |
| `cells[].enabled / pinned` | 是否启用 / 是否常驻（`pinned:false` 为按需） |
| `cells[].proxy` | 可选，单格代理（如 `http://127.0.0.1:7890`） |

## 目录说明

```
server.mjs   本地服务：/api/status、/stream-all（全格帧流）、/api/input/:id、/api/cell/:id/fit、/api/cell/:id/viewport、/api/tier 等
start.mjs    命令行入口
boot.mjs     后台启动器（开机自启）
svc.mjs      服务入口
lib/cdp.mjs      零依赖 CDP 客户端（WebSocket 封装）
lib/chrome.mjs   拉起/关闭/检测 Chrome，强制窗口留在屏外，还原前台焦点
public/          中控台页面（index.html / app.js / style.css / selftest.html）
tools/           自检（selftest.mjs）与性能/窗口位置检查脚本
```

## 使用须知

- 首次使用每格需本人扫码 / 验证码登录一次；**验证码、滑块、风控页出现时立即停手，由本人处理**。
- 本工具只做本地已登录账号的正常操作，不提供爬虫、逆向签名、自动发布、自动回复、自动改价能力；这类动作请自行确保符合平台规则。
- 格子窗口被放在虚拟屏幕外（`-32000,-32000`），属正常现象，不要手动移回。
- 若 Chrome 升级后屏外窗口行为变化，检查 `lib/chrome.mjs` 里的窗口位置强制逻辑。
