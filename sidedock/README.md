# sidedock · 台前调度式卡片停靠栏

Windows 桌面停靠栏：屏幕边缘悬浮球 / 侧边卡片，最小化窗口以「吸入卡片」动画收起，鼠标悬停展开、点击还原。

<img src="../docs/screenshots/sidedock.png" width="260" alt="SideDock 停靠栏">

## 一键启动（推荐）

双击 **`start-sidedock.bat`**：自动找 Python → 缺 Pillow 自动 `pip install pillow` → 用 `pythonw` 无黑窗启动（已在运行会唤回旧实例后秒退）。没装 Python 时窗口会停住并提示去 python.org 安装（勾选 Add to PATH）。

> `.bat` 是纯文本，可用记事本打开核对；Windows 若弹 SmartScreen，点「更多信息 → 仍要运行」。

## 依赖

- Windows 10 / 11
- Python 3.10+
- Pillow：`pip install pillow` 或 `pip install -r requirements.txt`（如已装在自定义目录，设环境变量 `SIDEDOCK_PYLIBS` 指向该目录）
- 字体：默认读取 `C:\Windows\Fonts\msyh.ttc`（微软雅黑），非中文系统可改文件顶部 `FONT` / `FONT_B`

## 运行

```bash
python run_dock.py
```

`run_dock.py` 是轻量启动器：已有实例在跑时发消息唤回并立即退出，不重复加载主模块。

首次运行会在脚本目录生成 `state.json`（位置、钉住状态等）。窗口图标可选：放一张 `logo64.png` 在脚本目录即可，没有则用默认色块。

## 功能

- 屏幕边缘悬浮球 / 侧边卡片停靠（四边可换）
- 最小化吸入动画、主窗口切换飞行、悬停弹簧放大
- 卡片右键：调小 / 固定 / 关闭；拖拽排序；滚轮切换
- 九宫格托盘：展开查看所有窗口小卡片
- **一键全钉 / 全松**：托盘里一个胶囊按钮，点一下把所有待机窗口钉住（锁死不被收起），再点一下全部松开
- 每窗状态胶囊 / 进度条；识别常见 AI 桌面进程（WorkBuddy、Antigravity、Gemini、Codex、Claude、DeepSeek 等）并显示小版视图
- 完全在屏幕外运行的窗口（如中控台的屏外 Chrome）不纳入停靠栏管理
- **平铺与主次工作区**（右键停靠栏或悬浮球打开菜单）：
  - 「一键整理」：按当前开着的窗口数量排等大网格；关窗口不自动重排
  - 「主工作区」：恢复上次那个「1 大 + 其余小窗在右」的排布
  - 平铺中单击窗口不放大（可同时操作多个窗口）；双击窗口空白处进入主次排布，双击小窗切换主窗，双击大窗空白回等大平铺
- **悬浮球左键**：第 1 下全部窗口收起露出桌面；第 2 下放回来并保持收起前的大/小排布
- **新手引导**：首次启动自动播一次 4 步聚光灯引导（点一下屏幕框下一块、讲一句；右键或 Esc 跳过），之后右键菜单「使用说明（4 步新手引导）」随时重播。详见根目录 [`README.md`](../README.md#sidedock-新手引导第一次启动自动演示点-4-下就结束)

## 可选环境变量

| 变量 | 作用 |
|---|---|
| `SIDEDOCK_PYLIBS` | 额外的 Python 依赖目录（放 Pillow） |
| `SIDEDOCK_SNAP_GLOB` | 可选，外部任务快照 JSON 的 glob（用于卡片上的任务信息） |
| `SIDEDOCK_JSONL_GLOB` | 可选，外部会话记录 JSONL 的 glob（用于卡片上的上一段回复） |

后两项不设时对应功能自动跳过，不影响主功能。

## 设计来源声明

卡片尺寸、倾斜角、透视、弹簧参数、阴影等视觉规格，对照 **Atrium 设计规范**（台前调度 / 动效 / 阴影章节）逆向还原；交互范式源自 macOS Stage Manager / Windows 11 任务视图。功能层（九宫格托盘、一键全钉/全松、每窗进度、AI 进程识别等）为本项目自行设计实现。
