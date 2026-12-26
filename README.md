# win-workbench

一套给 Windows 用的本地桌面工作台，两个独立组件：

| 组件 | 语言 / 依赖 | 干什么 |
|---|---|---|
| [`console/`](console/) · Chrome 多格中控台 | Node 22+，**零 npm 依赖** | 把 N 个独立 Chrome 实例（各自独立 profile、独立调试端口）以「格子」形式投到一个本地网页里：看得到、点得动、能转发键鼠；每个 Chrome 实例都在屏幕外后台运行，不抢焦点、不弹窗 |
| [`sidedock/`](sidedock/) · SideDock 停靠栏 | Python 3 + Pillow + Win32 API | 仿「台前调度」的窗口卡片停靠栏：屏幕边缘悬浮球 / 侧边卡片、最小化吸入动画、九宫格托盘、一键全钉/全松、四边停靠 |

两个组件互相独立，可以单独用，也可以一起用（中控台的屏外 Chrome 窗口不会出现在停靠栏里）。

## 截图

**中控台 · 多格总览**（演示数据，实际可放任意多个格子）

![中控台总览](docs/screenshots/console.png)

**中控台 · 单格放大**（主格 1:1 清晰显示，其余格收在侧边）

![单格放大](docs/screenshots/console-main.png)

**SideDock 停靠栏**（右侧卡片 + 底部九宫格托盘 + 一键「全钉 / 全松」）

<img src="docs/screenshots/sidedock.png" width="260" alt="SideDock 停靠栏">

## SideDock 新手引导（第一次启动自动演示，点 4 下就结束）

不读说明也能会用：第一次启动会弹出**聚光灯引导**，屏幕其它地方压暗，**亮起来、框住哪一块就讲哪一块**，点一下屏幕任意位置切到下一条，共 4 步（右键或 Esc 随时跳过）。以后忘了，右键停靠栏或悬浮球 →「使用说明（4 步新手引导）」随时重播。

![4 步新手引导](docs/screenshots/quickstart.png)

| 在哪操作 | 怎么用 |
|---|---|
| 侧边卡片 | 点一下 = 这个窗口放大到主区；再点 = 收起；卡片上关闭钮 = 关窗口；右键卡片 = 调小进九宫格/固定/关闭 |
| 九宫格托盘 | 不常用的窗口拖进来待机；点格子图标叫回桌面 |
| 右键菜单「一键整理」 | 按此刻开着的窗口数量排**等大网格**（2 个两栏、3 个三栏、4 个 2×2），丢弃之前手动调过的大小 |
| 右键菜单「主工作区」 | 恢复上次那个「1 个大窗 + 其余小窗在右」的主次排布 |
| 窗口右上角原生按钮 | **最小化、最大化/还原、关闭（叉）永远跟平时一样**（平铺后点最小化缩到任务栏、点最大化铺满屏幕再点还原落回原格，不被平铺覆盖） |
| 平铺中的窗口 | **单击不放大**（可同时在几个窗口间打字/发送）；**双击空白处** = 这个窗口变大、其余变小窗；双击小窗直接换它当大窗；再双击大窗空白回等大平铺 |
| 悬浮球（屏幕上的圆球） | **左键**：第 1 下全部窗口收起露出桌面，第 2 下放回来并保持刚才的大/小排布；**右键**：菜单 |

> 首次启动不想自动弹引导？在生成它的 `state.json` 里加 `"help_seen": true` 即可（或随便打开一次引导，之后就不再自动弹）。

---


## 关于「原创」的实话

- **代码**：两个组件的代码都是本项目从零写的，没有拷贝任何第三方项目源码。开发过程是作者提需求、定交互、在真机上反复调优，AI（WorkBuddy）辅助编写与重构。
- **设计灵感**：
  - `sidedock` 的卡片形态、弹簧参数、阴影/透视规格对照 **Atrium 设计规范**（台前调度 / 动效 / 阴影章节）逆向还原，概念源头是 macOS Stage Manager / Windows 11 任务视图——**不是首创概念**，是在这个交互范式上叠加了自己的功能层（九宫格托盘、一键全钉/全松、每窗进度条、AI 进程识别等）。
  - `console` 的「多实例隔离浏览器 + 统一看板」形态在市面上已有同类（防关联浏览器、云浏览器、browser-use 一类工具）。本项目的差异点是：**单机零依赖、屏外运行不抢焦点、每格视口按格框 1:1 自适应（不缩放不糊）、人机同格协作**（人扫码/点最后一步，AI 在同一格操作）。
- 如果要用在法律/宣传场景，建议表述为「独立实现的原创代码，设计参考 Atrium 规范与 Stage Manager 交互范式」，不要写「完全原创、无任何参考」。

## 目录

```
win-workbench/
├─ AGENTS.md        给 AI 编程助手/二次开发者的仓库索引、调试接口与交互规则契约
├─ docs/screenshots/ 截图（含 4 步新手引导图）
├─ console/          Chrome 多格中控台（Node 零依赖）
│  ├─ server.mjs     本地服务 127.0.0.1:8788（状态 API + 帧流 + 输入转发）
│  ├─ start.mjs      启动器：up / ensure / down / status
│  ├─ boot.mjs       开机自启 / 静默拉起
│  ├─ svc.mjs        服务入口（独立进程跑服务）
│  ├─ lib/           零依赖 CDP 客户端 + Chrome 拉起/屏外/焦点还原
│  ├─ public/        中控台页面（index.html / app.js / style.css）
│  ├─ tools/         自检与性能采样脚本
│  └─ config.example.json
└─ sidedock/         台前调度式停靠栏（Python + Pillow）
   ├─ sidedock.py    主程序
   └─ run_dock.py    轻量启动器
```

## 快速开始

### console

```bash
cd console
cp config.example.json config.json    # 按需改格子名称 / 端口 / 起始页 / profileDir
node start.mjs up                     # 拉起常驻格子 Chrome + 启动服务
# 浏览器打开 http://127.0.0.1:8788/
```

详见 [`console/README.md`](console/README.md)。

### sidedock

```bash
pip install pillow
python sidedock/run_dock.py
```

详见 [`sidedock/README.md`](sidedock/README.md)。

## 想改代码 / 让 AI 帮你改？

仓库根目录有一份 [`AGENTS.md`](AGENTS.md)，专门写给 AI 编程助手（WorkBuddy / Claude Code / Codex / Cursor 等）和二次开发者：

- 每个文件、每个核心函数在哪、管什么（文件地图 + `sidedock.py` 分区索引 + 关键全局状态表）
- 怎么无干扰自测（`--preview` 离屏渲染）与内部调试消息接口（`0x8002` 命令码对照表）
- **已经定稿的交互规则契约**（比如关窗口不重排、单击不放大、双击空白进主次工作区、按可见矩形对齐等），改之前先看这一节，避免把用户调好的手感改丢

在支持读取 `AGENTS.md` 的 AI 工具里打开本仓库，它会自动读到这份索引。


## 系统要求

- Windows 10 / 11（大量使用 Win32 API，无跨平台计划）
- console：Node.js 22+、Google Chrome
- sidedock：Python 3.10+、Pillow

## 已知限制

- 个人自用工具，未做通用化打包；`console` 的 `config.json`、`state.json` 属本机文件，已加入 `.gitignore`。
- 屏外 Chrome 窗口依赖 `--window-position=-32000,-32000` 与 CDP `Browser.setWindowBounds` 双保险，个别 Chrome 版本行为可能变化。
- 仅用于本机已登录账号的正常操作；**不做**爬虫、逆向签名、自动发布、自动回消息、自动改价等平台红线动作；遇到验证码 / 风控页应停手由本人处理。

## License

[MIT](LICENSE)
