# -*- coding: utf-8 -*-
"""轻量启动器（桌面/开始菜单快捷方式、计划任务用）：pythonw.exe -S run_dock.py

  · -S 跳过 site 初始化：实测 pythonw 启动 440ms → 84ms
  · 先只加载 ctypes 检查有没有已在跑的停靠栏：
      有 → 直接发 0x8001 让旧实例把停靠栏唤回（重播露出动画 / 从隐藏恢复），本进程立刻退出
           （不导入 PIL、不编译 167KB 主模块，热启动 ≈ pythonw 启动 + 十几毫秒）
      无 / 旧实例没响应 → 再 import sidedock（走 __pycache__ 字节码缓存）走正常启动
"""
import ctypes
import ctypes.wintypes as wt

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

import sidedock
sidedock.main()
