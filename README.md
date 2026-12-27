# win-workbench

> **给 Windows 用的本地桌面工作台**：像台前调度一样管窗口（SideDock 停靠栏），外加一个把多个独立 Chrome 收进网页看板的多格中控台。
> 免费开源（MIT），纯本地运行，不联网、不收集数据。

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)
![Node](https://img.shields.io/badge/node-22%2B-339933.svg)

## 它解决什么问题

- **窗口开多了乱成一团**：任务栏翻半天找不到窗口 → 侧边卡片 + 九宫格托盘，一眼看到所有窗口。
- **想同时用几个窗口干活，一操作就被放大**：平铺/主次工作区里**单击不放大**，双击空白处才把某个窗口变大、其余缩成小窗列；3、4 个窗口可以快速轮动。
- **多个 Chrome 账号/后台要同时盯**：多格中控台把 N 个独立 Chrome 放到**屏幕外**跑，一个网页里全看到、点得动，不抢你的焦点。

## 两个组件，按需选用

| 组件 | 语言 / 依赖 | 干什么 |
|---|---|---|
| [`sidedock/`](sidedock/) · **SideDock 停靠栏** | Python 3.10+ / Pillow / Win32 API | 仿「台前调度」的窗口卡片停靠栏：边缘悬浮球、侧边卡片、九宫格托盘、一键整理平铺、主工作区、4 步聚光灯新手引导 |
| [`console/`](console/) · **Chrome 多格中控台** | Node 22+，**零 npm 依赖** | 把 N 个独立 Chrome 实例（各自 profile、独立调试端口）投到一个本地网页里：看得到、点得动、能转发键鼠；Chrome 都在屏幕外后台跑，不抢焦点、不弹窗 |

两个组件互相独立，可以单独用，也可以一起用（中控台的屏外 Chrome 不会出现在停靠栏里）。

## 30 秒上手（不用敲命令）

| 想用哪个 | 怎么做 |
|---|---|
| **SideDock 停靠栏** | ① 电脑上有 Python 3.10+（没有就去 [python.org](https://www.python.org/downloads/) 装，安装时勾选 **Add python.exe to PATH**）<br>② 双击 **`sidedock\start-sidedock.bat`** —— 缺 Pillow 会自动装，装完无黑窗启动；第一次会弹 **4 步聚光灯引导**，点 4 下就会用 |
| **Chrome 多格中控台** | ① 装好 Node.js 22+（[nodejs.org](https://nodejs.org/)）<br>② 双击 **`console\start-console.bat`** —— 首次自动生成 `config.json`（自动找 Chrome、profile 放仓库旁 `profiles\`）<br>③ 就绪后浏览器打开 `http://127.0.0.1:8788/`，按需改 `console\config.json` 里的格子名称/网址 |

> 两个 `.bat` 都是纯文本脚本，右键「编辑」或用记事本打开就能看到全部内容，没有任何隐藏动作。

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
| 悬浮球（屏幕上的圆球） | **左键**：第 1 下全部窗口收起露出桌面，第 2 下放回来并保持刚才的大/小排布；**右键**：菜单（含退出） |

> 首次启动不想自动弹引导？在生成它的 `state.json` 里加 `"help_seen": true` 即可（或随便打开一次引导，之后就不再自动弹）。

## 手动启动（命令行 / 二次开发）

### SideDock

```bash
cd sidedock
pip install -r requirements.txt   # 就一个 Pillow
python run_dock.py
```

- 想建桌面快捷方式：目标填 `pythonw.exe "<路径>\sidedock\run_dock.py"`（可加 `-S` 提速，启动器已兼容 `-S` 下的 Pillow 查找）
- 首次运行会在脚本目录生成 `state.json`（位置、钉住状态等）
- 详见 [`sidedock/README.md`](sidedock/README.md)

### 中控台

```bash
cd console
node init-config.mjs              # 可选：自动生成 config.json（等价于复制 config.example.json 再改路径）
node start.mjs up                 # 拉起常驻格子 Chrome + 启动服务 127.0.0.1:8788
# 浏览器打开 http://127.0.0.1:8788/
```

- 按需改 `config.json`：格子名称 / 端口 / 起始页 / `profileDir`
- 详见 [`console/README.md`](console/README.md)

## 常见问题

<details>
<summary><b>双击 start-sidedock.bat 没反应 / 闪一下就没了？</b></summary>

- 多半是没装 Python，或安装时没勾「Add python.exe to PATH」。打开命令行输入 `python --version` 能看到版本号才算装好。
- 缺 Pillow 时脚本会自动 `pip install pillow`；如果安装失败，窗口会停住并提示你手动运行 `pip install pillow`。
- 也可以直接命令行运行 `python sidedock/run_dock.py` 看具体报错。
</details>

<details>
<summary><b>Windows 弹出「已保护你的电脑」/ SmartScreen 提示？</b></summary>

这是 Windows 对「从网上下载的、没有数字签名的脚本」的默认提醒。两个 `.bat` 都是纯文本，右键用记事本就能看完每一行；确认没问题后点「更多信息 → 仍要运行」即可。
</details>

<details>
<summary><b>SideDock 引导挡住了 / 我想再看一遍 / 想关掉它？</b></summary>

- 跳过：引导时点右键或按 Esc。
- 重播：右键停靠栏或悬浮球 →「使用说明（4 步新手引导）」。
- 彻底退出：右键停靠栏或悬浮球 →「退出」（或在任务管理器结束 `pythonw.exe`）。
</details>

<details>
<summary><b>中控台打开是空白 / 格子显示离线？</b></summary>

- 确认 `console/config.json` 里的 `chromePath` 指向你机器上的 `chrome.exe`（`init-config.mjs` 会自动探测常见路径）。
- 在 `console/` 下运行 `node start.mjs status` 看各格端口/页面状态。
- 格子 Chrome 窗口故意放在屏幕外（`-32000,-32000`），看不到窗口是正常的。
</details>

<details>
<summary><b>怎么卸载？会改系统什么东西吗？</b></summary>

- SideDock 不写注册表、不装服务：退出后删掉文件夹即可（`state.json` 在 `sidedock/` 里，一起删）。
- 中控台同样不写注册表；profile 数据在 `profiles/`（或你改过的 `profileRoot`），删掉即清。只有你自己手动加过开机自启（见 `console/README.md`）才需要顺手删那一条 `HKCU\...\Run` 项。
</details>

<details>
<summary><b>为什么杀毒软件/安全软件会提示？</b></summary>

工具大量使用 Win32 API（窗口管理、全局键鼠钩子转发给格子 Chrome），行为特征和某些外挂类似，可能被误报。代码全部公开在本仓库，可自行审查或从源码运行。
</details>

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
│  ├─ start-console.bat  一键启动（首次自动生成 config.json）
│  ├─ init-config.mjs    首次运行配置生成（自动找 Chrome、profile 放仓库旁 profiles/）
│  ├─ server.mjs     本地服务 127.0.0.1:8788（状态 API + 帧流 + 输入转发）
│  ├─ start.mjs      启动器：up / ensure / down / status
│  ├─ boot.mjs       开机自启 / 静默拉起
│  ├─ svc.mjs        服务入口（独立进程跑服务）
│  ├─ lib/           零依赖 CDP 客户端 + Chrome 拉起/屏外/焦点还原
│  ├─ public/        中控台页面（index.html / app.js / style.css）
│  ├─ tools/         自检与性能采样脚本
│  └─ config.example.json
└─ sidedock/         台前调度式停靠栏（Python + Pillow）
   ├─ start-sidedock.bat  一键启动（缺 Pillow 自动装、无黑窗）
   ├─ requirements.txt    Pillow
   ├─ sidedock.py    主程序
   └─ run_dock.py    轻量启动器
```

## 想改代码 / 让 AI 帮你改？

仓库根目录有一份 [`AGENTS.md`](AGENTS.md)，专门写给 AI 编程助手（WorkBuddy / Claude Code / Codex / Cursor 等）和二次开发者：

- 每个文件、每个核心函数在哪、管什么（文件地图 + `sidedock.py` 分区索引 + 关键全局状态表）
- 怎么无干扰自测（`--preview` 离屏渲染）与内部调试消息接口（`0x8002` 命令码对照表）
- **已经定稿的交互规则契约**（比如关窗口不重排、单击不放大、双击空白进主次工作区、按可见矩形对齐、原生三按钮不可覆盖等），改之前先看这一节，避免把用户调好的手感改丢

在支持读取 `AGENTS.md` 的 AI 工具里打开本仓库，它会自动读到这份索引。

## 系统要求

- Windows 10 / 11（大量使用 Win32 API，无跨平台计划）
- console：Node.js 22+、Google Chrome
- sidedock：Python 3.10+、Pillow

## 已知限制

- 个人自用工具，未做通用化打包；`console` 的 `config.json`、`state.json` 属本机文件，已加入 `.gitignore`。
- 屏外 Chrome 窗口依赖 `--window-position=-32000,-32000` 与 CDP `Browser.setWindowBounds` 双保险，个别 Chrome 版本行为可能变化。
- 仅用于本机已登录账号的正常操作；**不做**爬虫、逆向签名、自动发布、自动回消息、自动改价等平台红线动作；遇到验证码 / 风控页应停手由本人处理。
- 界面文案以简体中文为主，非中文系统下字体回退可能不美观。

## 反馈

- 用着有问题 / 有想要的功能：直接在本仓库开 Issue 或 PR。
- 觉得有用的话点个 **Star ⭐**，能让更多人看到它。

## License

[MIT](LICENSE) © 2026 BigGeng1988
