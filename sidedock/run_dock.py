# -*- coding: utf-8 -*-
"""轻量启动器（桌面/开始菜单快捷方式、计划任务用）：pythonw.exe run_dock.py（想极速热启动可加 -S）

  · 先只加载 ctypes 检查有没有已在跑的停靠栏：
      有 → 直接发 0x8001 让旧实例把停靠栏唤回（重播露出动画 / 从隐藏恢复），本进程立刻退出
      无 / 旧实例没响应 → 再 import sidedock（走 __pycache__ 字节码缓存）走正常启动
  · 即使加了 -S（跳过 site 初始化提速），也会手动补回 site-packages，pip 装的 Pillow 照样能找到
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys

u = ctypes.windll.user32
u.FindWindowW.restype = wt.HWND
u.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
u.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t,
                                  wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
u.SendMessageTimeoutW.restype = ctypes.c_ssize_t

h = u.FindWindowW("AtriumSideDock", None)
if h:
    res = ctypes.c_size_t(0)
    if u.SendMessageTimeoutW(h, 0x8001, 0, 0, 0x0002, 1200, ctypes.byref(res)):
        raise SystemExit(0)

# -S 模式下 Python 不会自动加载 site-packages，手动补回系统和用户级 site-packages
if sys.flags.no_site:
    for _sp in (os.path.join(sys.base_prefix, "Lib", "site-packages"),):
        if os.path.isdir(_sp) and _sp not in sys.path:
            sys.path.append(_sp)
    try:
        import site
        _usp = site.getusersitepackages()
        if _usp and os.path.isdir(_usp) and _usp not in sys.path:
            sys.path.append(_usp)
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import sidedock
except ModuleNotFoundError as e:
    ctypes.windll.user32.MessageBoxW(
        None,
        "启动失败，缺少模块：%s\n\n如果是缺 Pillow，请先打开命令行运行：\npip install pillow\n然后再重新启动。" % (e.name or e),
        "SideDock 启动失败",
        0x10,
    )
    raise SystemExit(1)
sidedock.main()
