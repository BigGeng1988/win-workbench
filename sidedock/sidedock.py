# -*- coding: utf-8 -*-
"""SideDock v5 —— 台前调度式卡片停靠栏 + 悬浮球（纯本地、零 token、单进程）
底子（按 Atrium 设计规范 §15 台前调度 / §8 动效 / §5 阴影 逆向还原）：
  · 卡片 176×112，绕竖轴转 22°（朝屏幕中间一侧在远处，视距 340），圆角 8，阴影下移 6
  · 应用图标 32 在框外缘（离外缘 10，与前窗下角齐平）；卡片间距 36，离屏幕边缘 24，工作区居中
  · 悬停：卡片转到 7°、放大 6%（弹簧 0.42s ζ0.86）；按下 0.97
  · 移位：弹簧 0.42s ζ0.86；出现/离开：临界阻尼 0.30s，缩放 0.9→1、透明度 0→1
  · 从屏幕边缘滑出：380ms 三次缓出、每张晚 32ms、56°→22°；收回 210ms
  · 最小化：窗口画面被“吸进”卡片（smoothstep 收束 + 末端 14% 淡出，560ms）；还原倒放，86% 处恢复窗口，落地 150ms 淡出
  · 主窗口切换：0.30s 三次缓出飞行
我们叠加的功能层（全部保留）：WorkBuddy 小版视图（任务+上一回复+输入框）、每窗各自进度条/状态胶囊、
  九宫格托盘、右键调小·固定·关闭、拖拽排序、滚轮、四边停靠、悬浮球、AI 守护
"""
import ctypes, ctypes.wintypes as wt, json, os, sys, time, glob, math, threading, gc, bisect
BASE = os.path.dirname(os.path.abspath(__file__))
_PYLIBS = os.environ.get("SIDEDOCK_PYLIBS")
if _PYLIBS:
    sys.path.insert(0, _PYLIBS)
try:
    from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageFilter
except ImportError:
    ctypes.windll.user32.MessageBoxW(None, "SideDock 需要 Pillow 图像库才能运行。\n请先打开命令行运行：pip install pillow\n装好后重新双击启动即可。", "SideDock 缺少 Pillow", 0x10)
    raise SystemExit(1)

STATE_FILE = os.path.join(BASE, "state.json")
LOGO_FILE = os.path.join(BASE, "logo64.png")
SNAP_GLOB = os.environ.get("SIDEDOCK_SNAP_GLOB", "")
JSONL_GLOB = os.environ.get("SIDEDOCK_JSONL_GLOB", "")
FONT = r"C:\Windows\Fonts\msyh.ttc"
FONT_B = r"C:\Windows\Fonts\msyhbd.ttc"
AI_KEYS = ("workbuddy", "antigravity", "gemini", "aionui", "aioncore", "codex", "claude", "deepseek", "dsh", "chatgpt", "openai", "muse")
AUTO_STASH_AI_PAGE = True    # True=AI 自己后台打开的文件夹/网页收进九宫格；你亲手点开的永远留在桌面（判定看键鼠输入时间，不看前台窗口是谁）
START_T = time.time()           # 本进程启动时刻：启动后前 5 秒的首轮枚举不收纳任何已存在窗口（重启停靠栏不能把桌面上的文件夹/浏览器收走）
HUMAN_OPEN_IDLE_S = 6.0     # 窗口冒出来前 6 秒内你真实按过鼠标键/键盘键（低层钩子记录，不含软件模拟）→ 算你点开的；否则算 AI 自己打开的
_HUMAN_INPUT = [0.0]         # 最近一次真人硬件键鼠输入的时刻（秒；低层钩子维护）
def _human_idle_s():
    """距上次真人硬件键鼠输入过了多少秒（用低层钩子记的，不用 GetLastInputInfo——启动 Chrome 会把后者清零）"""
    return time.time() - _HUMAN_INPUT[0] if _HUMAN_INPUT[0] else 999.0

# ---- 台前调度规格（逐项对照 Atrium 源码 stage_paint.cpp / stage_layout.cpp / stage_merge.h / genie_mesh.h）----
CARD_W, CARD_H, CARD_GAP = 176, 112, 36          # kStageBoxW / kStageBoxH / kStageSlotGap
ICON_S, ICON_STEP, EDGE_M = 32, 24, 24           # kIcon / 图标错开 24 / kStageEdge
ROT_REST, HOVER_TILT_K, ROT_COME = 22.0, 0.7, 34.0   # kTilt / kHoverTilt / kComeTilt
KEYSTONE = 0.45                                  # kKeystone：视点落在卡片与条带中心之间 0.45 处
PERSP_D = 340.0                                  # kDepth
HOVER_SCALE, PRESS_SCALE = 0.06, 0.03            # 1 + 0.06*hv；按下 0.97
WIN_W_V, WIN_H_H = 284, 264
TRAY_W, TRAY_H_COL, TRAY_H_EXP = 176, 40, 148
CELL_W, CELL_H, CELL_GAP = 52, 34, 4
SPR_LAYOUT = (224.0, 25.7)     # kGlide 0.42s ζ0.86（闭式解弹簧）
SPR_APPEAR_W = 2 * math.pi / 0.30   # kFadeSpring 0.30s 临界阻尼
REVEAL_IN, REVEAL_OUT, REVEAL_STAGGER = 0.38, 0.21, 0.032
GENIE_FLIGHT, GENIE_DISSOLVE, GENIE_SETTLE = 0.56, 0.16, 0.11   # kGenieFlightMs / kGenieDissolveMs / kGenieRestoreSettleMs
GENIE_ROWS = 48                                  # kGenieGridRows
MAX_CARDS = 6                                    # kMaxEntries
BALL, BSH = 56, 12

# Atrium 色板
ACCENT = (10, 132, 255, 255)
ACCENT_D = (0, 114, 224, 255)
GREEN = (48, 209, 88, 255)
ORANGE = (255, 159, 10, 255)
RED = (224, 53, 43, 255)
INK = (29, 29, 31, 255)
SEC = (110, 110, 115, 255)
TER = (161, 161, 166, 255)
VIOLET = (94, 92, 230, 255)

# ---------------- Win32 ----------------
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
try:
    ctypes.windll.winmm.timeBeginPeriod(1)   # 1ms 定时器精度，动画节拍不再被 15.6ms 取整
except Exception:
    pass

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
HOOKPROC = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)

user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetParent.argtypes = [wt.HWND]
user32.GetParent.restype = wt.HWND
user32.GetDC.restype = wt.HDC
user32.GetDC.argtypes = [wt.HWND]
user32.GetWindowDC.restype = wt.HDC
user32.GetWindowDC.argtypes = [wt.HWND]
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE),
                                       wt.HDC, ctypes.POINTER(wt.POINT), wt.DWORD, ctypes.c_void_p, wt.DWORD]
user32.UpdateLayeredWindow.restype = wt.BOOL
user32.CreatePopupMenu.restype = ctypes.c_void_p
user32.CreatePopupMenu.argtypes = []
user32.AppendMenuW.argtypes = [ctypes.c_void_p, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.AppendMenuW.restype = wt.BOOL
user32.TrackPopupMenu.argtypes = [ctypes.c_void_p, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, ctypes.c_void_p]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.DestroyMenu.argtypes = [ctypes.c_void_p]
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.IsZoomed.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetForegroundWindow.restype = wt.HWND
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wt.HANDLE
user32.SetCursor.argtypes = [wt.HANDLE]
class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT), ("ptMinPosition", wt.POINT),
                ("ptMaxPosition", wt.POINT), ("rcNormalPosition", wt.RECT)]


user32.GetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.GetWindowPlacement.restype = wt.BOOL
user32.SetWinEventHook.argtypes = [wt.DWORD, wt.DWORD, wt.HMODULE, HOOKPROC, wt.DWORD, wt.DWORD, wt.DWORD]
user32.SetWinEventHook.restype = wt.HANDLE
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
user32.PrintWindow.restype = wt.BOOL
user32.SetCapture.argtypes = [wt.HWND]
user32.SetCapture.restype = wt.HWND
user32.ReleaseCapture.argtypes = []
LLHOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, LLHOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HANDLE
user32.CallNextHookEx.argtypes = [wt.HANDLE, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wt.HANDLE]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
dwmapi.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
kernel32.GetCurrentProcess.restype = wt.HANDLE
kernel32.SetPriorityClass.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.SetPriorityClass.restype = wt.BOOL
dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


def ulw_bytes(hwnd, data, w, h, x, y, alpha=255):
    """把 BGRA 预乘像素字节直接推给分层窗口（alpha=整窗恒定透明度，免逐像素淡出）"""
    screen = user32.GetDC(0)
    memdc = gdi32.CreateCompatibleDC(screen)
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(screen, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    n = w * h * 4
    ctypes.memmove(bits, data, n if len(data) >= n else len(data))
    old = gdi32.SelectObject(memdc, hbmp)
    pt_dst = wt.POINT(int(x), int(y))
    pt_src = wt.POINT(0, 0)
    size = wt.SIZE(w, h)
    blend = BLENDFUNCTION(0, 0, max(0, min(255, int(alpha))), 1)
    ok = user32.UpdateLayeredWindow(hwnd, screen, ctypes.byref(pt_dst), ctypes.byref(size), memdc,
                                    ctypes.byref(pt_src), 0, ctypes.byref(blend), 2)
    gdi32.SelectObject(memdc, old)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(memdc)
    user32.ReleaseDC(0, screen)
    return ok


def encode_to_mem(im, addr, rawmode, maxbytes=None):
    """把 PIL 图按 raw 编码逐块直接写进目标内存 addr：比 tobytes()+memmove 少一次整图拷贝（7MB 图 6.4ms → 1.7ms）"""
    if im.mode != "RGBa" and rawmode == "RGBa":
        rawmode = "BGRa" if im.mode == "RGBA" else rawmode
    im.load()
    e = Image._getencoder(im.mode, "raw", rawmode)
    try:
        e.setimage(im.im, (0, 0, im.width, im.height))
        bufsize = max(65536, im.width * 4)
        off = 0
        mm = ctypes.memmove
        while True:
            _n, err, data = e.encode(bufsize)
            if data:
                ln = len(data)
                if maxbytes is not None and off + ln > maxbytes:
                    ln = maxbytes - off
                if ln > 0:
                    mm(addr + off, data, ln)
                    off += ln
            if err:
                break
        return off
    finally:
        e.cleanup()


def update_layered(hwnd, img, x, y, alpha=255):
    """RGBA/RGBa → 预乘 BGRA 一趟编码进持久 DIB（免 tobytes 大 bytes + 每帧建 DIB）→ ULW"""
    w, h = img.size
    g = genie_surface(w, h)
    if img.mode == "RGBa":
        encode_to_mem(img, g[3], "RGBa", w * h * 4)
    else:
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        encode_to_mem(img, g[3], "BGRa", w * h * 4)   # BGRa 打包器：一趟完成 预乘 + R/B 互换
    return dib_present(hwnd, g, x, y, alpha)


# ---- 持久 DIB 画布（genie 层）：逐行直接写像素，省掉「新建大画布 + paste + tobytes + 二次 memmove」四道拷贝 ----
_GDIB = {}


def genie_surface(w, h):
    """按尺寸缓存一张 top-down 32bpp DIB（预乘 BGRA），返回 (hbmp, memdc, old, addr, w, h)"""
    g = _GDIB.get((w, h))
    if g is None:
        if len(_GDIB) >= 6:
            for k, v in list(_GDIB.items()):
                gdi32.SelectObject(v[1], v[2])
                gdi32.DeleteObject(v[0])
                gdi32.DeleteDC(v[1])
            _GDIB.clear()
        screen = user32.GetDC(0)
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(screen, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        memdc = gdi32.CreateCompatibleDC(screen)
        old = gdi32.SelectObject(memdc, hbmp)
        user32.ReleaseDC(0, screen)
        g = (hbmp, memdc, old, bits.value, w, h)
        _GDIB[(w, h)] = g
    return g


def dib_present(hwnd, g, x, y, alpha=255):
    """把持久 DIB 推给分层窗口（整窗恒定透明度交给 ULW，免逐像素淡出）"""
    screen = user32.GetDC(0)
    pt_dst = wt.POINT(int(x), int(y))
    pt_src = wt.POINT(0, 0)
    size = wt.SIZE(g[4], g[5])
    blend = BLENDFUNCTION(0, 0, max(0, min(255, int(alpha))), 1)
    ok = user32.UpdateLayeredWindow(hwnd, screen, ctypes.byref(pt_dst), ctypes.byref(size), g[1],
                                    ctypes.byref(pt_src), 0, ctypes.byref(blend), 2)
    user32.ReleaseDC(0, screen)
    return ok


def dib_put_image(w, h, img):
    """整幅 PIL 图 → 尺寸 w×h 的持久 DIB（预乘 BGRA），返回 DIB 元组"""
    g = genie_surface(w, h)
    if img.size != (w, h):
        img = img.resize((w, h), Image.BILINEAR)
    if img.mode == "RGBa":
        encode_to_mem(img, g[3], "RGBa", w * h * 4)
    else:
        encode_to_mem(img.convert("RGBA"), g[3], "BGRa", w * h * 4)
    return g


def log_err():
    try:
        import traceback
        open(os.path.join(BASE, "err.log"), "a", encoding="utf-8").write(
            time.strftime("%H:%M:%S ") + traceback.format_exc() + "\n")
    except Exception:
        pass


def grab_screen():
    W, H = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    hdc = user32.GetDC(0)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, W, H)
    old = gdi32.SelectObject(memdc, bmp)
    gdi32.BitBlt(memdc, 0, 0, W, H, hdc, 0, 0, 0x00CC0020 | 0x40000000)
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = W
    bmi.biHeight = -H
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    buf = ctypes.create_string_buffer(W * H * 4)
    gdi32.GetDIBits(memdc, bmp, 0, H, buf, ctypes.byref(bmi), 0)
    gdi32.SelectObject(memdc, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(memdc)
    user32.ReleaseDC(0, hdc)
    return Image.frombuffer("RGB", (W, H), buf, "raw", "BGRX", 0, 1).copy()


def capture_window(hwnd):
    """PrintWindow 抓窗口画面（含边框），返回 RGB 图"""
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w < 40 or h < 30 or w > 4000 or h > 3000:
        return None
    hdc = user32.GetWindowDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    ok = user32.PrintWindow(hwnd, mem, 2)
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    gdi32.SelectObject(mem, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    if not ok:
        return None
    im = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
    lo, hi = im.convert("L").getextrema()
    if hi - lo < 4:
        return None
    return im


# ---------------- 状态 ----------------
def load_state():
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        return {}


def save_state():
    try:
        json.dump(STATE, open(STATE_FILE, "w", encoding="utf-8"))
    except Exception:
        pass


STATE = load_state()
EDGE = STATE.get("edge", "left")
if EDGE not in ("left", "right", "top", "bottom"):
    EDGE = "left"
DOCK_HIDDEN = bool(STATE.get("hidden", False))
BALL_X = int(STATE.get("ball_x", 0))
BALL_Y = int(STATE.get("ball_y", 0))

# ---------------- 字体 / 绘制工具 ----------------
_FC = {}


def font(size, bold=False):
    k = (size, bold)
    if k not in _FC:
        p = FONT_B if bold else FONT
        try:
            _FC[k] = ImageFont.truetype(p, size, index=1)
        except Exception:
            try:
                _FC[k] = ImageFont.truetype(p, size)
            except Exception:
                _FC[k] = ImageFont.load_default()
    return _FC[k]


_RM = {}
_RR = {}


def rmask(w, h, r, ss=4):
    k = (w, h, r)
    if k not in _RM:
        m = Image.new("L", (w * ss, h * ss), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), r * ss, fill=255)
        _RM[k] = m.resize((w, h), Image.LANCZOS)
    return _RM[k]


def rrect(w, h, r, fill=None, outline=None, width=1, ss=3):
    k = (w, h, r, fill, outline, width)
    if k in _RR:
        return _RR[k]
    if len(_RR) > 600:
        _RR.clear()
    im = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), r * ss, fill=fill, outline=outline, width=width * ss if outline else 0)
    try:
        out = im.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA")
    except Exception:
        out = im.resize((w, h), Image.LANCZOS)
    _RR[k] = out
    return out


def hgrad(w, h, c1, c2, r=0):
    k = ("hg", w, h, c1, c2, r)
    if k in _RR:
        return _RR[k]
    a = Image.new("RGBA", (w, h), c1)
    b = Image.new("RGBA", (w, h), c2)
    m = Image.linear_gradient("L").rotate(90, expand=True).resize((w, h), Image.BILINEAR)
    g = Image.composite(b, a, m)
    if r:
        g.putalpha(rmask(w, h, r))
    _RR[k] = g
    return g


def vgrad(w, h, c1, c2):
    a = Image.new("RGBA", (w, h), c1)
    b = Image.new("RGBA", (w, h), c2)
    m = Image.linear_gradient("L").resize((w, h), Image.BILINEAR)
    return Image.composite(b, a, m)


def fit(s, f, maxw):
    s = " ".join((s or "").split())
    if not s:
        return ""
    if f.getlength(s) <= maxw:
        return s
    lo, hi = 0, len(s)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if f.getlength(s[:mid] + "…") <= maxw:
            lo = mid
        else:
            hi = mid - 1
    return (s[:lo] + "…") if lo > 0 else "…"


def wrap(s, f, maxw, maxlines):
    s = " ".join((s or "").split())
    lines, cur, i = [], "", 0
    while i < len(s):
        ch = s[i]
        if f.getlength(cur + ch) <= maxw:
            cur += ch
            i += 1
        else:
            if not cur:
                cur = ch
                i += 1
            lines.append(cur)
            cur = ""
            if len(lines) == maxlines:
                last = lines[-1]
                while last and f.getlength(last + "…") > maxw:
                    last = last[:-1]
                lines[-1] = last + "…"
                return lines
    if cur:
        lines.append(cur)
    return lines


def smoothstep(a, b, x):
    if a == b:
        return 0.0 if x < a else 1.0
    t = max(0.0, min(1.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def ease_out_cubic(k):
    k = max(0.0, min(1.0, k))
    return 1 - (1 - k) ** 3


def ease_out(k):
    k = max(0.0, min(1.0, k))
    return 1 - (1 - k) ** 3


# ---------------- 任务数据 ----------------
TASKS = {}
LAST_SIG = None
REPLY = ""
REPLY_SIG = None


def _read_tail(path, max_bytes):
    """只读文件尾部（jsonl 可能很大，整读会卡主线程）"""
    try:
        sz = os.path.getsize(path)
        with open(path, "rb") as f:
            if sz > max_bytes:
                f.seek(sz - max_bytes)
                f.readline()
            data = f.read()
        return data.decode("utf-8", errors="replace")
    except Exception:
        return ""


def poll_tasks():
    """后台线程调用：整体替换 TASKS / REPLY 引用，主线程读取永远一致；不再阻塞渲染帧"""
    global TASKS, LAST_SIG, REPLY, REPLY_SIG
    now = time.time()
    tasks = dict(TASKS)
    try:
        c = glob.glob(SNAP_GLOB)
        if c:
            snap = max(c, key=os.path.getmtime)
            st = os.stat(snap)
            sig = (st.st_mtime_ns, st.st_size)
            if sig != LAST_SIG:
                LAST_SIG = sig
                items = (json.load(open(snap, encoding="utf-8")).get("items") or [])
                seen = {it.get("id"): it for it in items if isinstance(it, dict) and it.get("id")}
                for tid, t in list(tasks.items()):
                    if tid not in seen and t["state"] == "working":
                        tasks[tid] = dict(t, state="done", done_at=now)
                for tid, it in seen.items():
                    stt = "working" if str(it.get("state", "")).lower() in ("working", "running", "in_progress") else "done"
                    old = tasks.get(tid) or {}
                    d = {"title": it.get("title") or "未命名任务", "state": stt,
                         "done_at": old.get("done_at") if stt == "done" else None,
                         "updated": it.get("updatedAt") or 0}
                    if stt == "done" and not d["done_at"]:
                        d["done_at"] = now
                    tasks[tid] = d
    except Exception:
        pass
    for k in [k for k, v in tasks.items() if v["state"] == "done" and now - (v["done_at"] or now) > 900]:
        tasks.pop(k, None)
    TASKS = tasks
    try:
        fs = glob.glob(JSONL_GLOB)
        if fs:
            jp = max(fs, key=os.path.getmtime)
            st = os.stat(jp)
            sig = (jp, st.st_mtime_ns, st.st_size)
            if sig != REPLY_SIG:
                REPLY_SIG = sig
                lines = _read_tail(jp, 700000).splitlines()[-900:]
                for ln in reversed(lines):
                    if '"assistant"' not in ln:
                        continue
                    try:
                        d = json.loads(ln)
                    except Exception:
                        continue
                    if d.get("type") == "message" and d.get("role") == "assistant":
                        cc = d.get("content")
                        if isinstance(cc, list):
                            txt = "".join(x.get("text", "") for x in cc if isinstance(x, dict) and x.get("type") in ("output_text", "text"))
                            txt = txt.replace("**", "").replace("`", "").replace("#", "").replace(">", "")
                            txt = " ".join(txt.split())
                            if txt:
                                REPLY = txt[:160]
                                break
    except Exception:
        pass


def poll_worker():
    """任务状态/上一回复轮询放后台：实测主线程整读 jsonl 一次要 120ms，是每秒一次卡顿的元凶。
    动画期间让路（json.loads 全程占 GIL，会让主线程的 PIL resize 排队等 GIL → 帧时间翻倍）"""
    while True:
        try:
            if time.time() < BUSY_UNTIL[0] + 0.05:
                time.sleep(0.05)
                continue
            poll_tasks()
        except Exception:
            pass
        time.sleep(0.4)


def task_rows():
    work = sorted([v for v in TASKS.values() if v["state"] == "working"], key=lambda v: -(v.get("updated") or 0))
    done = sorted([v for v in TASKS.values() if v["state"] == "done"], key=lambda v: -(v.get("done_at") or 0))
    return work + done


# ---------------- 窗口枚举 ----------------
EXE_CACHE = {}
WINS = []
MAIN = None
SUPPRESS = 0.0
RING_OFF = 0       # 循环分页偏移（StageScroll offset_）
FRAME = 0
DRAG = None
DOCK = None
BALLW = None
GENW = None
HOVER = {}
PRESS = {}
POS = {}          # hwnd -> [x, y, vx, vy] 当前动画位置（卡片中心，窗口局部坐标）
ENTER = {}        # hwnd -> 出现时间
RESTING = set()   # 最小化进停靠栏的窗口
NORMAL_RECT = {}  # hwnd -> 最小化前的窗口矩形
MIN_PENDING = {}
SNAPS = {}        # hwnd -> PIL RGB
SNAP_VER = {}
ANIM = None
GENIE = None
GENIE_HOLD = None
GENIE_FADE = None
RESTACK_PENDING = None   # 还原落地后把其余窗口挪回主区的待办 (x,y,w,h,hwnd,t0)
RESTORING = {}           # hwnd -> 截止时间：还原调用交给后台线程做，这期间别把主窗口当成“被收起了”
SHOWN = True       # 条带是否处于“露出”状态
REVEAL_START = 0.0
REVEAL_FROM = 0.0
HIDDEN = DOCK_HIDDEN
TRAY_HOV = 0.0
TRAY_PIN = False         # 九宫格被点了一下“钉住”：固定展开（再点一下取消固定、缩小）
TRAY_HOVER_OFF = False   # 点掉固定后，鼠标还停在九宫格上时先不因悬停再弹开（光标离开后恢复悬停展开）
_GENIE_WAS = False
TILE_STATE = None        # 悬浮球平铺三态：None=普通 / "tile"=等大平铺中 / "min"=平铺后暂时全部收起（露桌面）
TILE_RECTS = {}          # hwnd -> (x, y, w, h) 平铺/收起时的位置（还原用）
TILE_ORDER = []          # 平铺/收起的窗口顺序
TILE_RAW = False         # "min" 是否由普通状态直接收起（还原后回普通状态，而不是回平铺态）
TILE_FOCUS = None        # 平铺态“聚焦放大”的大窗 hwnd（None=等大网格；非 None=它大、其余缩成旁边一列小窗）
_MIN_SAVED_FOCUS = [None]   # 全部暂收露桌面时，记住收起前是不是「1 大 + 小窗列」：是的话悬浮球第二下还原成同样的主次排布
_FOCUS_MEM = [None]         # 「主工作区」记忆：上一次聚焦大窗的 hwnd（切回等大平铺也留着；它已不在桌面时退回前台窗口）
_TILE_FIX_T = {}         # hwnd -> 上次被“平铺守护”拉回格子的时间（防抖动节流）
_TILE_MOUSE = {"down": None}   # 平铺态下的一次鼠标按下记录 {x, y, hwnd}（UP 时判断是点击还是拖拽）
_TILE_Q = []                  # 钩子投给主循环处理的平铺交互队列
_TILE_USER_TS = {}             # hwnd -> 用户最近拖动它的时刻（守护据此放行）
_TILE_DRAGGING = {}            # hwnd -> 最近一次“按着左键期间窗口真的被拖动了”的时刻（只认真拖拽，不把单击后的程序自变当成用户摆位）
_TILE_LASTCLICK = {"hwnd": None, "x": 0, "y": 0, "t": 0.0}   # 上一次“单击”（非拖拽）的记录，用来识别双击
_PROBE_BLANK = [None]     # 调试接口 lp=9 的命中测试结果（测试脚本用）
_ON_DESK_SIG = [None]           # 上一帧各卡片 on_desk 状态（变化即触发重绘）
_TILE_REFLOW_AT = [0.0]        # 平铺态检测到窗口被关掉/最小化后，计划重排的时刻（0.25s 合并连续关闭）
BULK_MIN_UNTIL = 0.0     # 批量最小化期间不播 genie 动画
LAST_FG = None           # 上一个前台窗口（判断是不是 AI 打开了文件夹）
AI_FOLDER = {}           # hwnd -> 最近一次被收进卡片的时间（AI 打开的新文件夹窗口，短时间内被 Explorer 再次激活要再收一次）
_AI_TRACE = []          # 诊断：AI 文件夹判定轨迹（最多留 200 条）
AUTO_MAIN_HOLD = False   # 主窗口被任务栏收起时置 True：舞台不自动换主窗口（保持系统原生叠放）
CLOSE_HOLD = False       # 用户从停靠栏 ✕ 关掉主窗口后置 True：只关这一个，不自动把别的窗口顶到主区（可以连着关几个 ✕）；用户主动点开某个窗口（promote）才解除
_BALL_TOP_T = [0.0]      # 上次把悬浮球提到最上层的时间
CARD_SEL = set()         # 多选（按住 Ctrl 点右侧卡片）选中的窗口 hwnd
PIN_ALLOW = {}           # hwnd -> 截止时间：用户点开的“钉在九宫格”的窗口，允许显示；切走后再自动收回格子
PIN_SMALL_PIDS = set()   # {(pid, exe)}：钉在九宫格里的应用进程（它自己再弹出新窗口也直接收回格子）
PIN_EXES = set()         # {exe 小写}：按应用记住的钉子——停靠栏/电脑重启后 pid 变了也认得（同 exe 的新窗口照样收回格子）
try:                     # 钉子跨停靠栏重启保留（state.json 记着 pid+exe，停靠栏重启/重新登录后还是钉在格子里）
    for _pe in STATE.get("pin_pids", []):
        PIN_SMALL_PIDS.add((int(_pe[0]), str(_pe[1])))
except Exception:
    PIN_SMALL_PIDS = set()
try:
    for _px in STATE.get("pin_exes", []):
        PIN_EXES.add(str(_px).lower())
    for _pe in STATE.get("pin_pids", []):
        PIN_EXES.add(str(_pe[1]).lower())
except Exception:
    pass
TRAY_EXP = False
LLHOOK = None
_last_refresh = 0.0
_last_poll = 0.0
DIRTY = True
HOVER_CLOSE = None   # 指针压在关闭钮上的卡片 hwnd
HOVER_CELL = None    # 指针悬停的九宫格格子 hwnd（显示右上角关闭小叉）
HOVER_CELL_CLOSE = None   # 指针压在九宫格关闭小叉上的 hwnd
HOVER_PINALL = False      # 指针悬停在九宫格头部「全钉 / 全松」按钮上
DROP_TRAY = False    # 正在把卡片拖进九宫格（高亮托盘）
BUSY_UNTIL = [0.0]   # 动画进行中：暂停后台抓图，避免抢 GIL/CPU
_TASK_SIG = [None]   # 任务/回复签名（后台线程轮询后由主线程比对重绘）
LAST_ACT = {}        # 最近一次鼠标动作（写进 live.json 便于排查）
_PROF = {}           # 分段耗时累加（--perf 时写进 perf.log）
_PERF_ON = False     # 性能日志开关（main 里按 --perf / ATRIUM_PERF 设定）
_CNT = {}            # 事件计数（精灵重建/清缓存等，--perf 时写进 perf.log）
_CURP = {}           # 当前这一帧的分段耗时（慢帧日志用）


def prof_add(k, t0):
    d = time.perf_counter() - t0
    _PROF[k] = _PROF.get(k, 0.0) + d
    _CURP[k] = _CURP.get(k, 0.0) + d


def cnt_add(k, n=1):
    _CNT[k] = _CNT.get(k, 0) + n


def set_prio(cls):
    """进程优先级（genie 飞行期间 0x80 HIGH，结束回 0x20 NORMAL）"""
    try:
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), cls)
    except Exception:
        pass


def exe_of(hwnd):
    if hwnd in EXE_CACHE:
        return EXE_CACHE[hwnd]
    name = ""
    try:
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        hp = kernel32.OpenProcess(0x1000, False, pid.value)
        if hp:
            buf = ctypes.create_unicode_buffer(520)
            sz = wt.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(sz)):
                name = os.path.basename(buf.value).lower()
            kernel32.CloseHandle(hp)
    except Exception:
        pass
    EXE_CACHE[hwnd] = name
    return name


def is_ai(hwnd):
    return any(k in exe_of(hwnd) for k in AI_KEYS)


def is_wb(w):
    return "workbuddy" in w["exe"]


def app_info(exe):
    if "workbuddy" in exe:
        return "W", "WorkBuddy", (10, 132, 255)
    if "antigravity" in exe:
        return "A", "Antigravity", (94, 92, 230)
    if "chrome" in exe:
        return "C", "Chrome", (66, 133, 244)
    if "gemini" in exe:
        return "G", "Gemini", (66, 133, 244)
    if exe == "explorer.exe":
        return "E", "文件资源管理器", (255, 159, 10)
    if "wechat" in exe or "weixin" in exe:
        return "微", "微信", (48, 209, 88)
    n = (exe or "?").replace(".exe", "")
    return (n[:1].upper() or "?"), n[:14], (128, 138, 168)


def workarea():
    wa = wt.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(wa), 0)
    return wa


def enum_candidates():
    out = []
    EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(h, l):
        try:
            if h == DOCK or h == BALLW or h == GENW or not user32.IsWindowVisible(h):
                return True
            iconic = bool(user32.IsIconic(h))
            ex = user32.GetWindowLongPtrW(h, -20)
            if ex & 0x00000080 or ex & 0x00000008:
                return True
            if user32.GetWindow(h, 4):
                return True
            c = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(h, c, 64)
            if c.value.startswith("Atrium") or c.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                return True
            t = ctypes.create_unicode_buffer(260)
            user32.GetWindowTextW(h, t, 260)
            if not t.value.strip():
                return True
            ck = ctypes.c_int(0)
            dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(ck), 4)
            if ck.value:
                return True
            if iconic:
                # 已最小化的窗口：只有“正常应用窗口”（最小化前在屏内、showCmd 是最小化）才收进来，
                # 这样停靠栏重启/开机后，之前最小化的窗口仍以“已收起”卡片出现在侧栏，点一下能还原
                wp_ = WINDOWPLACEMENT()
                wp_.length = ctypes.sizeof(WINDOWPLACEMENT)
                if not user32.GetWindowPlacement(h, ctypes.byref(wp_)):
                    return True
                if wp_.showCmd not in (2, 7):
                    return True
                rr = wp_.rcNormalPosition
                if rr.right - rr.left < 140 or rr.bottom - rr.top < 90 or rr.left < -5000 or rr.top < -5000:
                    return True
            else:
                r = wt.RECT()
                user32.GetWindowRect(h, ctypes.byref(r))
                if r.right - r.left < 140 or r.bottom - r.top < 90:
                    return True
                # 完全在屏幕外的窗口（中控台格子的屏外 Chrome、后台隐藏窗口）不归停靠栏管：
                # 不进卡片、不抢主区、不会被 promote 拽到桌面上来
                try:
                    _vx0 = user32.GetSystemMetrics(76); _vy0 = user32.GetSystemMetrics(77)
                    _vw = user32.GetSystemMetrics(78); _vh = user32.GetSystemMetrics(79)
                    if _vw > 0 and _vh > 0:
                        _vx1, _vy1 = _vx0 + _vw, _vy0 + _vh
                    else:
                        _vx0, _vy0, _vx1, _vy1 = 0, 0, 1920, 1080
                    if r.right <= _vx0 - 200 or r.bottom <= _vy0 - 200 or r.left >= _vx1 + 200 or r.top >= _vy1 + 200:
                        # 例外：WorkBuddy 国内/国际版被应用自己挪到屏外（收进托盘 / 更新重启后停在 -32000，又没走系统最小化）
                        # 时照样收进停靠栏当“已收起”卡片，点一下能拉回主区；否则它既不在桌面上、又进不了卡片，窗口就彻底找不回来（2026-12-25 国际版踩过）
                        if exe_of(h).lower() not in ("workbuddy-app.exe", "workbuddyai-app.exe"):
                            return True
                        RESTING.add(h)
                except Exception:
                    pass
            out.append(h)
        except Exception:
            pass
        return True
    user32.EnumWindows(EnumProc(cb), 0)
    return out


def refresh_windows():
    global WINS, DIRTY
    cur = enum_candidates()
    have = {w["hwnd"] for w in WINS if w["ok"]}
    changed = False
    for w in WINS:
        if w["hwnd"] not in cur:
            w["ok"] = False
            changed = True
    for h in cur:
        if h not in have:
            title = ctypes.create_unicode_buffer(260)
            user32.GetWindowTextW(h, title, 260)
            w = {"hwnd": h, "exe": exe_of(h), "title": title.value, "pinned": False, "small": False, "ok": True}
            WINS.append(w)
            ENTER[h] = time.time()
            # 钉在九宫格里的应用（同一进程）又弹出新窗口：直接收进格子待机，不占桌面、不抢前台
            try:
                if (PIN_SMALL_PIDS or PIN_EXES) and w["exe"] != "explorer.exe" and (
                        (_pid_of(h), w["exe"]) in PIN_SMALL_PIDS or w["exe"].lower() in PIN_EXES):
                    w["small"] = True
                    w["pinned"] = True
                    _pin_pid_add(w)
                    _stash_pinned_small(h, clear_main=False)
            except Exception:
                pass
            # AI 打开的文件夹 / 浏览器页面（后台弹出、没抢到前台）：静默收进九宫格待机（不进侧栏卡片）
            try:
                if (AUTO_STASH_AI_PAGE and time.time() - START_T >= 5.0 and not w["small"] and not user32.IsIconic(h) and h not in RESTING and MAIN != h and _is_ai_page(h)):
                    _fg = user32.GetForegroundWindow()
                    if _fg != h and _human_idle_s() > HUMAN_OPEN_IDLE_S:   # 只收“你没在动手时自己冒出来”的；你刚按键点鼠标打开的绝对不动
                        w["small"] = True
                        RESTING.add(h)
                        MIN_PENDING.pop(h, None)
                        user32.ShowWindow(h, 6)
                        DIRTY = True
            except Exception:
                pass
            if user32.IsIconic(h):
                RESTING.add(h)
                try:
                    wp_ = WINDOWPLACEMENT()
                    wp_.length = ctypes.sizeof(WINDOWPLACEMENT)
                    if user32.GetWindowPlacement(h, ctypes.byref(wp_)):
                        rr = wp_.rcNormalPosition
                        NORMAL_RECT[h] = (rr.left, rr.top, rr.right - rr.left, rr.bottom - rr.top)
                except Exception:
                    pass
            changed = True
        # 关掉系统自带的最小化/还原过渡，用我们自己的动效
        try:
            on = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(h, 3, ctypes.byref(on), 4)
        except Exception:
            pass
    n0 = len(WINS)
    WINS = [w for w in WINS if w["ok"]]
    for hv in list(RESTING):
        if hv not in cur:
            RESTING.discard(hv)
            MIN_PENDING.pop(hv, None)
    for hv in list(AI_FOLDER):
        if hv not in cur:
            AI_FOLDER.pop(hv, None)
    for hv in list(CARD_SEL):
        if hv not in cur or not any(w["hwnd"] == hv and not w["small"] for w in WINS):
            CARD_SEL.discard(hv)
            changed = True
    for hv in list(PIN_ALLOW):
        if hv not in cur:
            PIN_ALLOW.pop(hv, None)
    try:
        _pin_pids_prune()
    except Exception:
        pass
    if len(WINS) != n0:
        changed = True
    WINS.sort(key=lambda w: 0 if w["pinned"] else 1)
    if changed:
        DIRTY = True
    dump_live()


def dump_live():
    """把运行态写一份到 live.json（调试/自动化测试用；每秒一次，很小；只在正式实例里写）"""
    if DOCK is None:
        return
    try:
        d = {"main": MAIN, "ring": RING_OFF, "edge": EDGE, "tile": TILE_STATE, "shown": [w["hwnd"] for w in disp_wins()],
             "sel": sorted(CARD_SEL), "tray_pin": TRAY_PIN, "tray_open": tray_expanded(), "last": LAST_ACT,
             "pin_small": [w["hwnd"] for w in WINS if w["small"] and w["pinned"]], "ai_folder": sorted(AI_FOLDER.keys()),
             "pin_pids": sorted([list(p) for p in PIN_SMALL_PIDS]),
             "wins": [{"hwnd": w["hwnd"], "title": w["title"][:40], "exe": w["exe"], "small": w["small"],
                       "pinned": w["pinned"], "resting": w["hwnd"] in RESTING} for w in WINS]}
        json.dump(d, open(os.path.join(BASE, "live.json"), "w", encoding="utf-8"))
    except Exception:
        pass


def _dbg_dump():
    """诊断快照（调试用）：真实窗口状态 + 停靠栏内部状态"""
    try:
        wins = []
        for w in WINS:
            hv = w["hwnd"]
            r = wt.RECT()
            ok = bool(user32.IsWindow(hv))
            if ok:
                user32.GetWindowRect(hv, ctypes.byref(r))
            wins.append({"hwnd": hv, "exe": w["exe"], "title": w["title"][:40], "small": w["small"], "pinned": w["pinned"],
                         "resting": hv in RESTING, "alive": ok,
                         "visible": bool(user32.IsWindowVisible(hv)) if ok else False,
                         "iconic": bool(user32.IsIconic(hv)) if ok else False,
                         "rect": (r.left, r.top, r.right - r.left, r.bottom - r.top) if ok else None})
        d = {"now": time.time(), "tile": TILE_STATE, "focus": TILE_FOCUS, "main": MAIN, "suppress_in": round(max(0.0, SUPPRESS - time.time()), 2),
             "resting": sorted(RESTING), "tileable": [w["hwnd"] for w in _tileable()], "tile_rects": TILE_RECTS,
             "tile_order": TILE_ORDER, "fg": user32.GetForegroundWindow(), "wins": wins, "ai_trace": _AI_TRACE[-120:],
             "probe_blank": _PROBE_BLANK[0],
             "guide_open": bool(HELPW and user32.IsWindow(HELPW)),
             "guide_step": (_GUIDE["i"] if HELPW else -1),
             "guide_n": len(_GUIDE["steps"])}
        json.dump(d, open(os.path.join(BASE, "debug.json"), "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        log_err()


def on_desk(w):
    """窗口此刻是不是真的正开在桌面上（可见、没最小化、窗口还在）——不看 RESTING 名单（可能残留）。
    用于卡片上的「已打开 / 已收起」标识：绿点+亮=正开着，灰点+压暗=已收起。"""
    try:
        hv = w["hwnd"]
        if not user32.IsWindow(hv) or user32.IsIconic(hv) or not user32.IsWindowVisible(hv):
            return False
        r = wt.RECT()
        if not user32.GetWindowRect(hv, ctypes.byref(r)) or r.left < -10000:
            return False
        return True
    except Exception:
        return False


def big_wins():
    return [w for w in WINS if not w["small"]]


def small_wins():
    return [w for w in WINS if w["small"]]


# ---------------- 几何 ----------------
class Geo:
    pass


GEO = None
_GEO_KEY = None


def compute_geo(n_big, tray_open=False):
    """Atrium stage_layout.cpp Layout()：条带宽 244（24+176+44），最多 6 个框，框间距 36，居中；循环分页。
    tray_open：九宫格有成员（常驻展开）时，卡片列表要让出展开后的高度，避免卡片被托盘压住。"""
    wa = workarea()
    ww, wh = wa.right - wa.left, wa.bottom - wa.top
    g = Geo()
    g.wa = wa
    g.n_all = n_big
    if EDGE in ("left", "right"):
        g.orient = "v"
        g.axis = "y"
        g.ow, g.oh = WIN_W_V, wh
        g.win_x = 0 if EDGE == "left" else wa.right - WIN_W_V
        g.win_y = wa.top
        g.dir = 1 if EDGE == "left" else -1
        g.box_x = EDGE_M if EDGE == "left" else WIN_W_V - EDGE_M - CARD_W
        g.box_y = 0
        g.tray_x = EDGE_M if EDGE == "left" else WIN_W_V - EDGE_M - TRAY_W
        g.tray_y_exp = g.oh - EDGE_M - TRAY_H_EXP
        g.tray_y_col = g.oh - EDGE_M - TRAY_H_COL
        g.menu_x = EDGE_M if EDGE == "left" else WIN_W_V - EDGE_M - 36
        g.menu_y = 24
        g.list_a, g.list_b = 24 + 46, (g.tray_y_exp if tray_open else g.tray_y_col) - 12
        g.pitch = CARD_H + CARD_GAP
        span = g.list_b - g.list_a
    else:
        g.orient = "h"
        g.axis = "x"
        g.ow, g.oh = ww, WIN_H_H
        g.win_x = wa.left
        g.win_y = wa.top if EDGE == "top" else wa.bottom - WIN_H_H
        g.dir = 1 if EDGE == "top" else -1
        g.box_y = EDGE_M if EDGE == "top" else WIN_H_H - EDGE_M - CARD_H
        g.box_x = 0
        g.tray_x = g.ow - EDGE_M - TRAY_W
        g.tray_y_exp = g.oh - EDGE_M - TRAY_H_EXP
        g.tray_y_col = g.oh - EDGE_M - TRAY_H_COL
        g.menu_x = EDGE_M
        g.menu_y = EDGE_M if EDGE == "top" else g.oh - EDGE_M - 36
        g.list_a, g.list_b = 24 + 46, g.tray_x - 12
        g.pitch = CARD_W + CARD_GAP
        span = g.list_b - g.list_a
    # 九宫格展开时条带“收一收”：先压缩卡片间距把全部卡片放进可用高度（不压到九宫格），实在放不下才减少可见张数
    if tray_open:
        mfit = min(n_big, MAX_CARDS)
        if mfit > 0 and mfit * g.pitch - CARD_GAP > span:
            pneed = (span + CARD_GAP) / float(mfit)
            if pneed >= CARD_H + 6:
                g.pitch = pneed
    # 容量 = clamp((可用 + 间距) / 节距, 1, 6)
    g.cap = max(1, min(MAX_CARDS, int((span + CARD_GAP) / g.pitch + 1e-6)))
    g.area = g.cap * g.pitch - CARD_GAP
    m = min(n_big, g.cap)
    used = (m * g.pitch - CARD_GAP) if m else 0
    g.used = used
    g.start = g.list_a + (g.area - used) // 2
    g.strip_cy = g.list_a + g.area / 2.0
    g.win_w, g.win_h = g.ow, g.oh
    if EDGE == "left":
        g.main_rect = (wa.left + WIN_W_V + 4, wa.top + 6, wa.right - (wa.left + WIN_W_V + 4) - 8, wh - 12)
    elif EDGE == "right":
        g.main_rect = (wa.left + 8, wa.top + 6, (wa.right - WIN_W_V - 4) - (wa.left + 8), wh - 12)
    elif EDGE == "top":
        y_ = wa.top + WIN_H_H + 4
        g.main_rect = (wa.left + 6, y_, ww - 12, wa.bottom - y_ - 8)
    else:
        y2_ = wa.bottom - WIN_H_H - 4
        g.main_rect = (wa.left + 6, wa.top + 6, ww - 12, y2_ - (wa.top + 6))
    return g


def sync_geo(force=False):
    global GEO, _GEO_KEY
    n = len(big_wins())
    wa = workarea()
    tray_open = tray_expanded()   # 九宫格展开（悬停 / 钉住 / 有成员在外面）时卡片条带自动收一收让位
    key = (EDGE, n, tray_open, wa.left, wa.top, wa.right, wa.bottom)
    if force or key != _GEO_KEY or GEO is None:
        _GEO_KEY = key
        GEO = compute_geo(n, tray_open)


def disp_wins():
    """循环分页后的可见卡片列表（StageScroll：offset 取模，环形）"""
    base = big_wins()
    n = len(base)
    if n == 0 or GEO is None:
        return []
    off = RING_OFF % n
    ring = base[off:] + base[:off]
    return ring[:GEO.cap]


def card_target(i):
    """第 i 张卡片（显示序）的静止中心（窗口局部坐标）"""
    g = GEO
    if g.orient == "v":
        return g.box_x + CARD_W / 2.0, g.start + i * g.pitch + CARD_H / 2.0
    return g.start + i * g.pitch + CARD_W / 2.0, g.box_y + CARD_H / 2.0


def card_rect_local(i):
    cx, cy = card_target(i)
    return (cx - CARD_W / 2.0, cy - CARD_H / 2.0, cx + CARD_W / 2.0, cy + CARD_H / 2.0)


def tray_rect():
    g = GEO
    h = TRAY_H_EXP if tray_expanded() else TRAY_H_COL
    y = g.tray_y_exp if tray_expanded() else g.tray_y_col
    return (g.tray_x, y, g.tray_x + TRAY_W, y + h)


def tray_hold():
    """九宫格是否“占着位置”必须保持展开：只要有一个成员在格子外（显示中 / 主区 / 正在飞入飞出 / 等着起飞），
    九宫格就保持展开；所有成员都缩回格子里待机（RESTING）才允许收起成胶囊（鼠标悬停仍可临时展开）。"""
    sw = small_wins()
    if not sw:
        return False
    for w in sw:
        hv = w["hwnd"]
        if hv not in RESTING or hv in MIN_PENDING:
            return True
    if GENIE and any(w["hwnd"] == GENIE.get("hwnd") for w in sw):
        return True
    if GENIE_HOLD and any(w["hwnd"] == GENIE_HOLD.get("hwnd") for w in sw):
        return True
    if GENIE_FADE and any(w["hwnd"] == GENIE_FADE.get("hwnd") for w in sw):
        return True
    return False


def tray_expanded():
    return tray_hold() or TRAY_PIN or (TRAY_HOV > 0.35 and not TRAY_HOVER_OFF)


def grid_rect(i):
    x1, y1, x2, y2 = tray_rect()
    r, c = divmod(i, 3)
    gx = x1 + (TRAY_W - (3 * CELL_W + 2 * CELL_GAP)) // 2
    gy = y1 + 22
    x = gx + c * (CELL_W + CELL_GAP)
    y = gy + r * (CELL_H + CELL_GAP)
    return (x, y, x + CELL_W, y + CELL_H)


def tray_pinall_rect():
    """九宫格头部右侧「全钉 / 全松」按钮的矩形（窗口局部坐标）：一键把九宫格里所有小窗口全钉住 / 全松开"""
    x1, y1, x2, y2 = tray_rect()
    return (x2 - 8 - 48, y1 + 3, x2 - 8, y1 + 20)


def menu_rect():
    return (GEO.menu_x, GEO.menu_y, GEO.menu_x + 36, GEO.menu_y + 36)


# ---------------- 3D 投影（Atrium Tilt() 4×4 矩阵的解析展开） ----------------
def project_rel(x, y, cy, angle, k):
    """卡片局部点 (x,y)（相对卡片中心，未缩放）→ 相对卡片中心的屏幕偏移（已乘 k）。
    矩阵：Translation(-cx,-cy,0)·RotationY(angle)·Translation(cx-ox,cy-oy,z)·Perspective(depth)·Translation(ox,oy,0)
    ox=cx，oy=cy+KEYSTONE*(strip_cy-cy)；z=0。"""
    rad = math.radians(angle)
    cs, sn = math.cos(rad), math.sin(rad)
    dy = KEYSTONE * (GEO.strip_cy - cy)
    x1 = x * cs
    z1 = -x * sn
    Y = y - dy
    w = 1.0 - z1 / PERSP_D
    return (x1 / w) * k, (Y / w + dy) * k


def project_corners(cx, cy, angle, k):
    """卡片四角（TL,TR,BR,BL）相对卡片中心的偏移"""
    w2, h2 = CARD_W / 2.0, CARD_H / 2.0
    return [project_rel(sx * w2, sy * h2, cy, angle, k) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def homography(dst, src):
    A, B = [], []
    for (x, y), (u, v) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -x * u, -y * u]); B.append(u)
        A.append([0, 0, 0, x, y, 1, -x * v, -y * v]); B.append(v)
    n = 8
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(A[r][i]))
        A[i], A[p] = A[p], A[i]
        B[i], B[p] = B[p], B[i]
        piv = A[i][i] or 1e-9
        for r in range(i + 1, n):
            f = A[r][i] / piv
            if f:
                for c in range(i, n):
                    A[r][c] -= f * A[i][c]
                B[r] -= f * B[i]
    X = [0.0] * n
    for i in range(n - 1, -1, -1):
        s = B[i] - sum(A[i][c] * X[c] for c in range(i + 1, n))
        X[i] = s / (A[i][i] or 1e-9)
    return X


# ---------------- 图标 ----------------
ICON_CACHE = {}


def spinner_img(size, angle, color=ACCENT, width=2):
    k = ("sp", size, angle // 30, color, width)
    if k in ICON_CACHE:
        return ICON_CACHE[k]
    ss = 4
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pad = width * ss
    d.arc((pad, pad, S - pad - 1, S - pad - 1), (angle - 135) % 360, (angle + 135) % 360, fill=color, width=width * ss)
    out = im.convert("RGBa").resize((size, size), Image.LANCZOS).convert("RGBA")
    ICON_CACHE[k] = out
    return out


def check_img(size=13, color=GREEN):
    k = ("ck", size, color)
    if k in ICON_CACHE:
        return ICON_CACHE[k]
    ss = 4
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, S - 1, S - 1), fill=color)
    w = max(2, int(size * 0.16)) * ss
    pts = [(S * 0.27, S * 0.52), (S * 0.44, S * 0.68), (S * 0.74, S * 0.34)]
    d.line(pts, fill=(255, 255, 255, 255), width=w, joint="curve")
    out = im.convert("RGBa").resize((size, size), Image.LANCZOS).convert("RGBA")
    ICON_CACHE[k] = out
    return out


def send_btn(size=36):
    k = ("send", size)
    if k in ICON_CACHE:
        return ICON_CACHE[k]
    ss = 3
    S = size * ss
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).ellipse((0, 0, S - 1, S - 1), fill=255)
    g = hgrad(S, S, ACCENT, VIOLET).copy()
    g.putalpha(m)
    d = ImageDraw.Draw(g)
    lw = max(2, int(size * 0.11)) * ss
    d.line([(S * 0.50, S * 0.70), (S * 0.50, S * 0.32)], fill=(255, 255, 255, 255), width=lw)
    d.line([(S * 0.34, S * 0.47), (S * 0.50, S * 0.30), (S * 0.66, S * 0.47)], fill=(255, 255, 255, 255), width=lw, joint="curve")
    out = g.convert("RGBa").resize((size, size), Image.LANCZOS).convert("RGBA")
    ICON_CACHE[k] = out
    return out


def logo_img(size):
    k = ("logo", size)
    if k in ICON_CACHE:
        return ICON_CACHE[k]
    try:
        im = Image.open(LOGO_FILE).convert("RGBA").resize((size, size), Image.LANCZOS)
    except Exception:
        im = rrect(size, size, size // 4, fill=ACCENT)
    ICON_CACHE[k] = im
    return im


def badge_img(letter, color, size=15, radius=None):
    k = ("badge", letter, color, size, radius)
    if k in ICON_CACHE:
        return ICON_CACHE[k]
    r = radius if radius is not None else max(3, size // 3)
    col = tuple(color)
    if len(col) == 3:
        col = col + (255,)
    elif len(col) != 4:
        col = col[:3] + (255,)
    im = rrect(size, size, r, fill=col).copy()
    d = ImageDraw.Draw(im)
    f = font(max(8, int(size * 0.62)), True)
    bb = f.getbbox(letter)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    d.text(((size - tw) / 2 - bb[0], (size - th) / 2 - bb[1] - 0.5), letter, font=f, fill=(255, 255, 255, 255))
    ICON_CACHE[k] = im
    return im


def dots_img(size=22, color=(255, 255, 255, 240)):
    k = ("dots", size, color)
    if k in ICON_CACHE:
        return ICON_CACHE[k]
    ss = 4
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = S * 0.085
    for cx in (0.30, 0.50, 0.70):
        d.ellipse((S * cx - r, S * 0.5 - r, S * cx + r, S * 0.5 + r), fill=color)
    out = im.convert("RGBa").resize((size, size), Image.LANCZOS).convert("RGBA")
    ICON_CACHE[k] = out
    return out


def pin_img(size=13):
    k = ("pin", size)
    if k in ICON_CACHE:
        return ICON_CACHE[k]
    ss = 4
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((S * 0.22, S * 0.10, S * 0.78, S * 0.62), fill=ORANGE)
    d.polygon([(S * 0.34, S * 0.54), (S * 0.66, S * 0.54), (S * 0.52, S * 0.86), (S * 0.48, S * 0.86)], fill=(235, 150, 30, 255))
    out = im.convert("RGBa").resize((size, size), Image.LANCZOS).convert("RGBA")
    ICON_CACHE[k] = out
    return out


# ---------------- 卡片表面 (352x224 = 176x112 @2x) ----------------
SW, SH = CARD_W * 2, CARD_H * 2
SURF_CACHE = {}


def draw_wb_mini2(rows, frame, reply):
    """WorkBuddy 小版视图（2x：352×224）"""
    W, H = SW, SH
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    im.alpha_composite(vgrad(W, H, (252, 253, 255, 255), (242, 244, 252, 255)))
    lw = 140
    left = Image.new("RGBA", (lw, H), (240, 243, 252, 255))
    la = Image.new("L", (W, H), 0)
    ImageDraw.Draw(la).rectangle((0, 0, lw - 1, H), fill=255)
    lf = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    lf.paste(left, (0, 0))
    lf.putalpha(ImageChops.multiply(la, rmask(W, H, 24)))
    im.alpha_composite(lf)
    d = ImageDraw.Draw(im)
    f_h = font(17, True)
    f_t = font(19)
    f_s = font(17)
    d.text((20, 13), "任务", font=f_h, fill=(118, 126, 150, 255))
    y = 44
    if not rows:
        d.text((20, 52), "暂无任务", font=f_t, fill=TER)
    for i, v in enumerate(rows[:3]):
        if v["state"] == "working":
            if i == 0:
                im.alpha_composite(rrect(lw - 16, 38, 12, fill=(220, 232, 255, 255)), (10, y - 2))
                d = ImageDraw.Draw(im)
            im.alpha_composite(spinner_img(22, (frame * 12) % 360, ACCENT, 3), (22, y + 7))
        else:
            im.alpha_composite(check_img(22, GREEN), (22, y + 7))
        d = ImageDraw.Draw(im)
        d.text((52, y + 4), fit(v["title"], f_t, lw - 60), font=f_t, fill=INK if v["state"] == "working" else SEC)
        y += 40
    if len(rows) > 3:
        d.text((52, y + 2), "+%d 个任务" % (len(rows) - 3), font=f_s, fill=TER)
    d.line((lw, 20, lw, H - 20), fill=(224, 229, 243, 255), width=2)
    rx = lw + 16
    d.text((rx, 13), "上一个回复", font=f_h, fill=(118, 126, 150, 255))
    lines = wrap(reply or "（暂无回复）", f_t, W - rx - 14, 3)
    ly = 44
    for ln in lines:
        d.text((rx, ly), ln, font=f_t, fill=INK if reply else TER)
        ly += 28
    py1, py2 = H - 62, H - 14
    px2 = W - 52
    im.alpha_composite(rrect(px2 - rx, py2 - py1, 22, fill=(255, 255, 255, 255), outline=(206, 216, 246, 255), width=2), (rx, py1))
    d = ImageDraw.Draw(im)
    d.text((rx + 18, py1 + 10), "输入消息…", font=f_s, fill=(158, 166, 190, 255))
    im.alpha_composite(send_btn(36), (px2 - 42, py1 + 5))
    return im


def card_surface(w, rows, n_work, reply, frame):
    """返回 352x224 RGBA 卡片表面（带圆角与描边）"""
    wb = is_wb(w)
    hv = w["hwnd"]
    ver = SNAP_VER.get(hv, 0)
    need_anim = wb and any(v["state"] == "working" for v in rows)
    ck = ("surf", hv, ver, len(rows), reply[:20], (frame % 30) if need_anim else 0)
    if ck in SURF_CACHE:
        return SURF_CACHE[ck]
    if wb:
        surf = draw_wb_mini2(rows, frame, reply)
    else:
        snap = SNAPS.get(hv)
        if snap is not None:
            surf = cover(snap, SW, SH).convert("RGBA")
        else:
            letter, label, col = app_info(w["exe"])
            surf = vgrad(SW, SH, (240, 243, 252, 255), (228, 233, 247, 255))
            surf.alpha_composite(badge_img(letter, col, 44, 12), ((SW - 44) // 2, 62))
            d = ImageDraw.Draw(surf)
            d.text((SW // 2, 116), fit(label, font(16), SW - 48), font=font(16), fill=SEC, anchor="ma")
            d.text((SW // 2, 142), "读取画面中…", font=font(12), fill=TER, anchor="ma")
    surf = surf.copy()
    surf.putalpha(ImageChops.multiply(surf.getchannel("A"), rmask(SW, SH, 16)))
    # 细描边
    ov = Image.new("RGBA", (SW, SH), (0, 0, 0, 0))
    ImageDraw.Draw(ov).rounded_rectangle((1, 1, SW - 2, SH - 2), 16, outline=(255, 255, 255, 70), width=2)
    surf = Image.alpha_composite(surf, ov)
    if len(SURF_CACHE) > 40:
        SURF_CACHE.clear()
    SURF_CACHE[ck] = surf
    return surf


def cover(img, tw, th):
    """等比裁切铺满"""
    iw, ih = img.size
    sc = max(tw / iw, th / ih)
    nw, nh = max(tw, int(iw * sc + 0.5)), max(th, int(ih * sc + 0.5))
    im = img.resize((nw, nh), Image.BILINEAR)
    ox, oy = (nw - tw) // 2, (nh - th) // 2
    return im.crop((ox, oy, ox + tw, oy + th))


def contain(img, tw, th, bg=(30, 32, 44, 255)):
    iw, ih = img.size
    sc = min(tw / iw, th / ih)
    nw, nh = max(1, int(iw * sc)), max(1, int(ih * sc))
    im = img.resize((nw, nh), Image.BILINEAR)
    out = Image.new("RGBA", (tw, th), bg)
    out.alpha_composite(im.convert("RGBA"), ((tw - nw) // 2, (th - nh) // 2))
    return out


# ---------------- 卡片贴图（3D 投影 + 阴影 + 图标 + 状态胶囊） ----------------
SPR_W, SPR_H = 300, 290
SPR_CX, SPR_CY = 150, 150
SPR_CACHE = {}


SURF_PM = {}


def surf_premul(surf):
    """卡片表面 → 预乘 RGBa（缓存；预乘后做透视变换比先转 RGBA 再预乘快 3 倍）"""
    key = id(surf)
    e = SURF_PM.get(key)
    if e is not None and e[0] is surf:
        return e[1]
    pm = surf.convert("RGBa")
    if len(SURF_PM) > 60:
        SURF_PM.clear()
    SURF_PM[key] = (surf, pm)
    return pm


def render_card_sprite(w, angle, k, cy, rows, n_work, reply, frame, main, hover, close_a, close_hot=False, sel=False):
    """angle: 已带方向的角度（右=负）；k: 组缩放（0.9→1、悬停 1.06、按下 0.97）；cy: 卡片中心的窗口 y（用于 keystone）"""
    g = GEO
    hv = w["hwnd"]
    minimized = hv in RESTING
    wb = is_wb(w)
    surf = card_surface(w, rows, n_work, reply, frame)
    q = [(SPR_CX + dx, SPR_CY + dy) for dx, dy in project_corners(0, cy, angle, k)]
    xs = [p[0] for p in q]
    ys = [p[1] for p in q]
    bx0, by0 = int(math.floor(min(xs))) - 2, int(math.floor(min(ys))) - 2
    bx1, by1 = int(math.ceil(max(xs))) + 2, int(math.ceil(max(ys))) + 2
    bw, bh = bx1 - bx0, by1 - by0
    dst = [(p[0] - bx0, p[1] - by0) for p in q]
    src = [(0, 0), (SW, 0), (SW, SH), (0, SH)]
    co = homography(dst, src)
    try:
        out_pm = surf_premul(surf).transform((bw, bh), Image.PERSPECTIVE, co, Image.BILINEAR, fillcolor=(0, 0, 0, 0))
        out = out_pm.convert("RGBA")
    except Exception:
        out = surf.resize((bw, bh), Image.BILINEAR)
    # 阴影：投影多边形下移 6（kShadowDrop），α 0.5（半分辨率模糊再放大，快 4 倍）
    sw_, sh_ = bw + 24, bh + 24
    poly = [(p[0] - bx0 + 12, p[1] - by0 + 12 + 6) for p in q]
    mask = Image.new("L", (max(1, sw_ // 2), max(1, sh_ // 2)), 0)
    ImageDraw.Draw(mask).polygon([(p[0] * 0.5, p[1] * 0.5) for p in poly], fill=128)
    mask = mask.filter(ImageFilter.GaussianBlur(3.5)).resize((sw_, sh_), Image.BILINEAR)
    sh = Image.new("RGBA", (sw_, sh_), (16, 20, 48, 0))
    sh.putalpha(mask)
    spr = Image.new("RGBA", (SPR_W, SPR_H), (0, 0, 0, 0))
    spr.alpha_composite(sh, (bx0 - 12, by0 - 12))
    spr.alpha_composite(out, (bx0, by0))
    # 高光描边
    d = ImageDraw.Draw(spr)
    d.line([(p[0], p[1]) for p in q] + [q[0]], fill=(255, 255, 255, 60), width=1, joint="curve")
    # 主窗口（当前打开着的大窗口）：蓝色描边，和卡片下方“主窗口”标签对应，一眼看出这张卡就是开着的那个
    if main and not minimized and not sel:
        d.line([(p[0], p[1]) for p in q] + [q[0]], fill=(10, 132, 255, 235), width=2, joint="curve")
    # 多选选中态：蓝色描边 + 内上角勾选徽标（与关闭钮对称）
    if sel:
        d.line([(p[0], p[1]) for p in q] + [q[0]], fill=ACCENT, width=3, joint="curve")
        d.line([(p[0], p[1]) for p in q] + [q[0]], fill=(255, 255, 255, 90), width=1, joint="curve")
        cc = q[0] if (g.orient == "h" or g.dir < 0) else q[1]
        vx_, vy_ = SPR_CX - cc[0], SPR_CY - cc[1]
        vl_ = math.hypot(vx_, vy_) or 1.0
        bx_, by_ = cc[0] + vx_ / vl_ * 18.0, cc[1] + vy_ / vl_ * 18.0
        rr_ = 11
        bsh = Image.new("RGBA", (rr_ * 2 + 8, rr_ * 2 + 8), (0, 0, 0, 0))
        ImageDraw.Draw(bsh).ellipse((4, 4, 4 + 2 * rr_, 4 + 2 * rr_), fill=(10, 30, 70, 120))
        spr.alpha_composite(bsh.filter(ImageFilter.GaussianBlur(2)), (int(round(bx_ - rr_ - 4)), int(round(by_ - rr_ - 2))))
        bimg = Image.new("RGBA", (rr_ * 2 + 8, rr_ * 2 + 8), (0, 0, 0, 0))
        bd_ = ImageDraw.Draw(bimg)
        bd_.ellipse((4, 4, 4 + 2 * rr_, 4 + 2 * rr_), fill=ACCENT, outline=(255, 255, 255, 235), width=2)
        bd_.line((4 + rr_ * 0.50, 4 + rr_ * 1.00, 4 + rr_ * 0.86, 4 + rr_ * 1.36, 4 + rr_ * 1.50, 4 + rr_ * 0.60),
                 fill=(255, 255, 255, 255), width=3, joint="curve")
        spr.alpha_composite(bimg, (int(round(bx_ - rr_ - 4)), int(round(by_ - rr_ - 4))))
    # 应用图标（Atrium PaintEntryIcons：外缘内侧 10，与前方窗口外下角齐平再上 6，32px）
    letter, label, col = app_info(w["exe"])
    isz = ICON_S
    if g.orient == "v":
        outer_x = -g.dir * CARD_W / 2.0            # 右停靠(dir=-1)：外缘在 +88
        ix = (CARD_W / 2.0 - 10) * (-g.dir)        # 相对卡片中心：右=+78，左=-78
        bx, by = project_rel(outer_x, CARD_H / 2.0, cy, angle, 1.0)   # 外缘下角的投影（未缩放）
        icx = SPR_CX + ix * k
        icy = SPR_CY + (by - 6.0) * k
    else:
        outer_y = -g.dir * CARD_H / 2.0
        iy = (CARD_H / 2.0 - 10) * (-g.dir)
        bx, by = project_rel(CARD_W / 2.0, outer_y, cy, angle, 1.0)
        icx = SPR_CX + (bx - 6.0) * k
        icy = SPR_CY + iy * k
    ic = badge_img(letter, col, isz, 8)
    shd = rrect(isz, isz, 8, fill=(18, 22, 54, 110)).filter(ImageFilter.GaussianBlur(3))
    spr.alpha_composite(shd, (int(round(icx - isz / 2.0)), int(round(icy - isz / 2.0 + 3))))
    spr.alpha_composite(ic, (int(round(icx - isz / 2.0)), int(round(icy - isz / 2.0))))
    # 悬停关闭钮（Atrium PaintClose：卡片外上角 24px 圆钮，随悬停淡入；指针压上去时变红提示“点了就关”）
    if close_a > 0.02:
        cx_, cy_ = close_pos_sprite(angle, k, cy)
        r = 12
        ca = int(255 * max(0.0, min(1.0, close_a)))
        btn = Image.new("RGBA", (r * 2 + 8, r * 2 + 8), (0, 0, 0, 0))
        fill_c = (255, 226, 226, ca) if close_hot else (250, 250, 252, ca)
        ImageDraw.Draw(btn).ellipse((4, 4, 4 + 2 * r, 4 + 2 * r), fill=fill_c)
        bd = ImageDraw.Draw(btn)
        bd.ellipse((4, 4, 4 + 2 * r, 4 + 2 * r), outline=(0, 0, 0, int(ca * 0.14)), width=1)
        m_ = 8
        xc = (208, 48, 48, ca) if close_hot else (60, 60, 67, ca)
        bd.line((m_ + 2, m_ + 2, 4 + 2 * r - m_ - 2, 4 + 2 * r - m_ - 2), fill=xc, width=2)
        bd.line((4 + 2 * r - m_ - 2, m_ + 2, m_ + 2, 4 + 2 * r - m_ - 2), fill=xc, width=2)
        spr.alpha_composite(btn, (int(round(cx_ - r - 4)), int(round(cy_ - r - 4))))
    if w.get("pinned"):
        spr.alpha_composite(pin_img(14), (SPR_CX + 80, SPR_CY - 66))
    # —— 开关状态区分（只按明暗 + 下方胶囊文字，不画任何圆点/额外圆圈）——
    # 已开在桌面的窗口：右侧卡片压暗（灰）——桌面上已经看得见了；收起待机的窗口：卡片正常亮——提醒你它在等你点开
    if on_desk(w):
        a = spr.getchannel("A")
        veil = Image.new("RGBA", spr.size, (18, 22, 34, 255))
        veil.putalpha(a.point(lambda v: int(v * 0.52)))
        spr = Image.alpha_composite(spr, veil)
    return spr


def close_pos_sprite(angle, k, cy):
    """关闭钮圆心（精灵坐标）：卡片外上角（右停靠=右上角、左停靠=左上角、横排=右上角）"""
    g = GEO
    q = [(SPR_CX + dx, SPR_CY + dy) for dx, dy in project_corners(0, cy, angle, k)]
    if g.orient == "v":
        return q[1] if g.dir < 0 else q[0]
    return q[1]


def close_pos_local(i, w, now):
    """关闭钮圆心（停靠窗局部坐标），供 hit 命中测试"""
    cx, cy, angle, k, opacity, rv = card_pose(i, w, now)
    sx_, sy_ = close_pos_sprite(angle, k, cy)
    return cx + sx_ - SPR_CX, cy + sy_ - SPR_CY


def get_card_sprite(w, angle, k, cy, rows, n_work, reply, frame, main, hover, close_a, close_hot=False, sel=False):
    hv = w["hwnd"]
    wb = is_wb(w)
    cyk = round(cy / 20.0) * 20.0      # keystone 只取决于卡片在条带中的纵向位置，按 20px 分档缓存（平移时少重建）
    ang = round(angle * 10.0) / 10.0   # 0.1° 一档
    kq = round(k * 200.0) / 200.0      # 0.005 一档（≈0.5px，肉眼无感但少建一半精灵）
    ck = (hv, ang, kq, cyk, SNAP_VER.get(hv, 0), len(rows), reply[:20],
          (frame % 30) if wb else 0, main, hover, round(close_a, 1), close_hot, w.get("pinned"), hv in RESTING, w["title"], sel, on_desk(w))
    if ck in SPR_CACHE:
        return SPR_CACHE[ck]
    cnt_add("spr")
    spr = render_card_sprite(w, ang, kq, cyk, rows, n_work, reply, frame, main, hover, close_a, close_hot, sel)
    if len(SPR_CACHE) >= 220:
        for _k in list(SPR_CACHE.keys())[:70]:   # 只淘汰最老的 1/3，别把整套卡片的精灵一锅端（否则下一帧全部重建 → 掉帧）
            SPR_CACHE.pop(_k, None)
        cnt_add("evict")
    SPR_CACHE[ck] = spr
    return spr


PILL_CACHE = {}


def pill_img(w, rows, n_work, frame, main, k, wb, minimized):
    """状态胶囊（我们的功能层）：独立于卡片精灵绘制，卡片移动/旋转时胶囊始终清晰且不被相邻卡片遮挡"""
    cw = int(round(CARD_W * min(1.0, k + 0.02) / 4.0)) * 4   # 4px 一档：悬停缩放/滑行时胶囊不必每 1px 重建
    ch = 26
    v0 = rows[0] if rows else None
    key = (w["hwnd"], cw, n_work, main, wb, minimized, on_desk(w), (frame % 30) if n_work else 0,
           v0["title"] if v0 else "", v0["state"] if v0 else "", len(rows))
    if key in PILL_CACHE:
        return PILL_CACHE[key]
    cnt_add("pill")
    im = rrect(cw, ch, 13, fill=(20, 22, 34, 168), outline=(255, 255, 255, 30), width=1).copy()
    d = ImageDraw.Draw(im)
    f = font(11)
    if wb:
        if rows:
            if v0["state"] == "working":
                im.alpha_composite(spinner_img(12, (frame * 12) % 360, (255, 255, 255, 240), 2), (9, 6))
            else:
                im.alpha_composite(check_img(12, GREEN), (9, 6))
            d = ImageDraw.Draw(im)
            extra = "  +%d" % (len(rows) - 1) if len(rows) > 1 else ""
            d.text((26, 5), fit(v0["title"] + extra, f, cw - 40), font=f, fill=(255, 255, 255, 245))
        else:
            d.text((12, 5), "空闲中", font=f, fill=(255, 255, 255, 200))
        bx1, bx2, by = 10, cw - 10, ch - 5
        span = bx2 - bx1
        d.rounded_rectangle((bx1, by, bx2, by + 3), 1, fill=(255, 255, 255, 60))
        if n_work > 0:
            seg = max(26, span // 3)
            pos = (frame * 7) % (span + seg) - seg
            s1, s2 = max(0, pos), min(span, pos + seg)
            if s2 - s1 > 2:
                d.rounded_rectangle((bx1 + s1, by, bx1 + s2, by + 3), 1, fill=ACCENT)
        elif rows:
            d.rounded_rectangle((bx1, by, bx2, by + 3), 1, fill=GREEN)
    else:
        letter, label, col = app_info(w["exe"])
        # minimized 参数传入的是「not on_desk(w)」：True=收起待机（卡片亮），False=已开在桌面（卡片压暗）
        st = "已收起" if minimized else "已打开"
        d.text((11, 5), fit(label, f, cw - 78), font=f, fill=(255, 255, 255, 240))
        d.text((cw - 10, 5), st, font=f, fill=(255, 255, 255, 200), anchor="ra")
    if len(PILL_CACHE) >= 120:
        for _k in list(PILL_CACHE.keys())[:40]:
            PILL_CACHE.pop(_k, None)
    PILL_CACHE[key] = im
    return im



# ---------------- 面板小部件 ----------------
TRAY_CACHE = {}


def menu_btn_img(hover):
    k = ("menu", hover)
    if k in TRAY_CACHE:
        return TRAY_CACHE[k]
    im = rrect(36, 36, 18, fill=(20, 22, 34, 175 if hover else 140), outline=(255, 255, 255, 50), width=1).copy()
    im.alpha_composite(dots_img(22, (255, 255, 255, 245)), (7, 7))
    TRAY_CACHE[k] = im
    return im


def status_pill(n_work, n_win):
    k = ("spill", n_work, n_win)
    if k in TRAY_CACHE:
        return TRAY_CACHE[k]
    txt = "%d 个任务进行中" % n_work if n_work else "%d 个窗口" % n_win
    f = font(11)
    tw = int(f.getlength(txt))
    w = tw + (34 if n_work else 22)
    im = rrect(w, 28, 14, fill=(20, 22, 34, 150), outline=(255, 255, 255, 40), width=1)
    TRAY_CACHE[k] = (im, txt, w)
    return TRAY_CACHE[k]


def cell_img(w):
    """九宫格里的小窗缩略图（52x34 圆角）"""
    snap = SNAPS.get(w["hwnd"])
    if is_wb(w):
        cell = hgrad(CELL_W, CELL_H, (226, 234, 255, 255), (208, 214, 250, 255), 8).copy()
        cell.alpha_composite(spinner_img(14, (FRAME * 12) % 360, ACCENT, 2), ((CELL_W - 14) // 2, (CELL_H - 14) // 2))
    elif snap is not None:
        cell = cover(snap, CELL_W, CELL_H).convert("RGBA")
        cell.putalpha(rmask(CELL_W, CELL_H, 8))
    else:
        letter, label, col = app_info(w["exe"])
        cell = rrect(CELL_W, CELL_H, 8, fill=col + (235,)).copy()
        cell.alpha_composite(badge_img(letter, (255, 255, 255, 60), 18, 5), ((CELL_W - 18) // 2, (CELL_H - 18) // 2))
    return cell


def cell_x_img(hot):
    """九宫格格子的关闭小叉（悬停格子时出现在右上角；指针压在叉上变红）"""
    k = ("cellx", hot)
    if k in TRAY_CACHE:
        return TRAY_CACHE[k]
    s = 18
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    fill = (216, 56, 52, 250) if hot else (250, 250, 252, 248)
    ink = (255, 255, 255, 255) if hot else (60, 60, 67, 255)
    d.ellipse((1, 1, s - 2, s - 2), fill=fill, outline=(0, 0, 0, 36 if not hot else 0), width=1)
    m = 6
    d.line((m, m, s - 1 - m, s - 1 - m), fill=ink, width=2)
    d.line((s - 1 - m, m, m, s - 1 - m), fill=ink, width=2)
    TRAY_CACHE[k] = im
    return im


def tray_pinall_img(all_pinned, hot):
    """九宫格头部「全钉 / 全松」按钮：未全钉=深色胶囊+橙色图钉+「全钉」；已全钉=橙色胶囊+「全松」（再点一下全松开）"""
    k = ("traypinall", all_pinned, hot)
    if k in TRAY_CACHE:
        return TRAY_CACHE[k]
    bw, bh = 48, 17
    if all_pinned:
        im = rrect(bw, bh, 8, fill=(255, 159, 10, 255 if hot else 232), outline=(255, 210, 140, 255 if hot else 200), width=1).copy()
        d = ImageDraw.Draw(im)
        f = font(10, True)
        bb = f.getbbox("全松")
        d.text(((bw - (bb[2] - bb[0])) / 2.0 - bb[0], (bh - (bb[3] - bb[1])) / 2.0 - bb[1] - 1.2), "全松", font=f, fill=(38, 26, 8, 255))
    else:
        im = rrect(bw, bh, 8, fill=(255, 255, 255, 62 if hot else 30), outline=(255, 159, 10, 235) if hot else (255, 255, 255, 78), width=1).copy()
        im.alpha_composite(pin_img(10), (5, 3))
        d = ImageDraw.Draw(im)
        d.text((18, 2), "全钉", font=font(10, True), fill=(255, 255, 255, 245))
    TRAY_CACHE[k] = im
    return im


def tray_img(now):
    """九宫格托盘（收起=单行胶囊，展开=3x3）；拖卡片进来时高亮成“投放区”"""
    expanded = tray_expanded()
    x1, y1, x2, y2 = tray_rect()
    w, h = x2 - x1, y2 - y1
    drop = DROP_TRAY
    im = rrect(w, h, 16, fill=(20, 22, 34, 150), outline=ACCENT if drop else ((10, 132, 255, 150) if TRAY_PIN else (255, 255, 255, 46)), width=2 if drop else 1).copy()
    d = ImageDraw.Draw(im)
    f = font(11)
    if not expanded:
        sw = spinner_img(12, (FRAME * 12) % 360, ACCENT, 2) if any(v["state"] == "working" for v in TASKS.values()) else None
        tx = 14 + (18 if sw else 0)
        if sw is not None:
            im.alpha_composite(sw, (14, 14))
            d = ImageDraw.Draw(im)
        _tt = ("松开收进九宫格" if drop else
               ("九宫格 · %d 个待机" % len(small_wins()) if small_wins() else "九宫格 · 右键卡片调小"))
        d.text((tx, 11), _tt, font=f, fill=(255, 255, 255, 225))
        return im
    d.text((14, 8), "九宫格", font=font(11, True), fill=(255, 255, 255, 235))
    _sws = small_wins()
    if _sws:
        # 头部右侧：一键「全钉 / 全松」（九宫格里有待机窗口时才显示）
        _bim = tray_pinall_img(all(z.get("pinned") for z in _sws), HOVER_PINALL)
        im.alpha_composite(_bim, (w - 8 - _bim.width, 3))
        d = ImageDraw.Draw(im)
    elif drop:
        d.text((w - 12, 8), "松开收进来", font=font(10), fill=ACCENT, anchor="ra")
    for i in range(9):
        r = grid_rect(i)
        rx, ry = r[0] - x1, r[1] - y1
        im.alpha_composite(rrect(CELL_W, CELL_H, 8, fill=(255, 255, 255, 22), outline=(255, 255, 255, 60), width=1), (rx, ry))
    for i, sw_ in enumerate(small_wins()[:9]):
        r = grid_rect(i)
        rx, ry = r[0] - x1, r[1] - y1
        hv_ = sw_["hwnd"]
        main = hv_ == MAIN
        im.alpha_composite(cell_img(sw_), (rx, ry))
        if on_desk(sw_):
            # 已经开在桌面上的：格子里压暗（桌面上已经能看见它了）；还在小窗里待机的：保持亮
            im.alpha_composite(rrect(CELL_W, CELL_H, 8, fill=(14, 18, 30, 130)), (rx, ry))
        im.alpha_composite(rrect(CELL_W, CELL_H, 8, fill=None, outline=ACCENT if main else (255, 255, 255, 120), width=2 if main else 1), (rx, ry))
        if sw_.get("pinned"):
            # 小钉子：左上角橙色图钉（钉在格子里，不自动弹出、不来回串）；悬停时加橙圈提示可点掉
            im.alpha_composite(rrect(16, 16, 8, fill=(20, 22, 34, 210), outline=(255, 159, 10, 220) if HOVER_CELL == hv_ else None, width=1), (rx + 3, ry + 3))
            im.alpha_composite(pin_img(11), (rx + 5, ry + 5))
        elif HOVER_CELL == hv_ and HOVER_CELL_CLOSE != hv_:
            # 悬停格子时左上角出现“小钉子”按钮：点一下钉住（以后它自己弹出来会被收回格子）
            im.alpha_composite(rrect(16, 16, 8, fill=(250, 250, 252, 242), outline=(0, 0, 0, 46), width=1), (rx + 3, ry + 3))
            im.alpha_composite(pin_img(11), (rx + 5, ry + 5))
        if HOVER_CELL == hv_ or HOVER_CELL_CLOSE == hv_:
            im.alpha_composite(cell_x_img(HOVER_CELL_CLOSE == hv_), (rx + CELL_W - 5 - 9, ry + 5 - 9))
    return im


# ---------------- 动画状态 ----------------
def ensure_pos(hv, cx, cy):
    if hv not in POS:
        POS[hv] = [cx, cy, 0.0, 0.0]


def spring_to(cur, vel, tgt, k, c, dt):
    a = (tgt - cur) * k - vel * c
    vel += a * dt
    cur += vel * dt
    return cur, vel


def appear_val(t0, now):
    """临界阻尼 0.30s 阶跃响应"""
    t = max(0.0, now - t0)
    w = SPR_APPEAR_W
    return 1.0 - (1.0 + w * t) * math.exp(-w * t)


def cur_reveal(now):
    """当前露出进度（用于中途打断：从当前位置转向新目标）"""
    if SHOWN:
        t = max(0.0, min(1.0, (now - REVEAL_START) / REVEAL_IN))
        return REVEAL_FROM + (1.0 - REVEAL_FROM) * ease_out_cubic(t)
    t = max(0.0, min(1.0, (now - REVEAL_START) / REVEAL_OUT))
    return REVEAL_FROM * (1.0 - t * t)


def reveal_val(i, now):
    """Atrium Reveal()：出现 380ms 三次缓出、自上而下每张晚 32ms；收回 210ms t²，全部一起"""
    if SHOWN:
        delay = REVEAL_STAGGER * i if REVEAL_FROM < 0.01 else 0.0
        t = max(0.0, min(1.0, (now - REVEAL_START - delay) / REVEAL_IN))
        return REVEAL_FROM + (1.0 - REVEAL_FROM) * ease_out_cubic(t)
    t = max(0.0, min(1.0, (now - REVEAL_START) / REVEAL_OUT))
    return REVEAL_FROM * (1.0 - t * t)


def card_pose(i, w, now):
    """Atrium PaintEntry 的位姿：返回 (cx, cy, angle, k, opacity, rv)"""
    g = GEO
    hv = w["hwnd"]
    tx, ty = card_target(i)
    ensure_pos(hv, tx, ty)
    p = POS[hv]
    hp = max(0.0, min(1.0, HOVER.get(hv, 0.0)))
    pp = max(0.0, min(1.0, PRESS.get(hv, 0.0)))
    ap = max(0.0, min(1.0, appear_val(ENTER.get(hv, now - 5), now)))
    rv = reveal_val(i, now)
    opacity = ap * max(0.0, min(1.0, rv * 1.6))
    k = (0.9 + 0.1 * ap) * (1.0 + HOVER_SCALE * hp) * (1.0 - PRESS_SCALE * pp)
    angle = g.dir * (ROT_REST * (1.0 - HOVER_TILT_K * hp) + ROT_COME * (1.0 - rv))
    if g.orient == "v":
        span = (g.ow - g.box_x + 24) if g.dir < 0 else (g.box_x + CARD_W + 24)
        cx, cy = p[0] - g.dir * span * (1.0 - rv), p[1]
    else:
        span = (g.oh - g.box_y + 24) if g.dir < 0 else (g.box_y + CARD_H + 24)
        cx, cy = p[0], p[1] - g.dir * span * (1.0 - rv)
    return cx, cy, angle, k, opacity, rv


# ---------------- 合成一帧 ----------------
def render_overlay(now, hover_menu=False, preview=False):
    g = GEO
    img = Image.new("RGBA", (g.ow, g.oh), (0, 0, 0, 0))
    rows = task_rows()
    n_work = sum(1 for v in TASKS.values() if v["state"] == "working")
    # 菜单按钮 + 状态胶囊
    img.alpha_composite(menu_btn_img(hover_menu), (g.menu_x, g.menu_y))
    pill, txt, pw = status_pill(n_work, len(WINS))
    px = g.menu_x + 42 if (EDGE in ("left", "top", "bottom")) else g.menu_x - 6 - pw
    img.alpha_composite(pill, (px, g.menu_y + 4))
    d = ImageDraw.Draw(img)
    if n_work:
        img.alpha_composite(spinner_img(12, (FRAME * 12) % 360, ACCENT, 2), (px + 10, g.menu_y + 12))
        d = ImageDraw.Draw(img)
        d.text((px + 27, g.menu_y + 11), txt, font=font(11), fill=(255, 255, 255, 240))
    else:
        d.text((px + 11, g.menu_y + 11), txt, font=font(11), fill=(255, 255, 255, 215))
    # 卡片（Atrium PaintEntry：悬停/按下的画在最上面）
    shown = disp_wins()
    order = list(range(len(shown)))
    order.sort(key=lambda i: (2.0 if (DRAG and DRAG["w"]["hwnd"] == shown[i]["hwnd"]) else 0.0)
               + HOVER.get(shown[i]["hwnd"], 0.0) + PRESS.get(shown[i]["hwnd"], 0.0))
    for i in order:
        w = shown[i]
        hv = w["hwnd"]
        cx, cy, angle, k, opacity, rv = card_pose(i, w, now)
        if opacity <= 0.004:
            continue
        hp = max(0.0, min(1.0, HOVER.get(hv, 0.0)))
        hot = (hv == HOVER_CLOSE) and not DRAG
        close_a = 1.0 if hot else (hp if (not DRAG and rv > 0.98) else 0.0)
        spr = get_card_sprite(w, angle, k, cy, rows, n_work, REPLY, FRAME, hv == MAIN, hp > 0.5, close_a, hot, hv in CARD_SEL)
        if opacity < 0.995:
            spr = spr.copy()
            spr.putalpha(spr.getchannel("A").point(lambda v, a=opacity: int(v * a)))
        px, py = int(round(cx - SPR_CX)), int(round(cy - SPR_CY))
        x0, y0 = max(px, 0), max(py, 0)
        x1, y1 = min(px + SPR_W, g.ow), min(py + SPR_H, g.oh)
        if x1 > x0 and y1 > y0:
            img.alpha_composite(spr, dest=(x0, y0), source=(x0 - px, y0 - py, x1 - px, y1 - py))
    # 状态胶囊：所有卡片之后单独一层（不被相邻卡片压住，动画时也始终清晰）
    for i, w in enumerate(shown):
        hv = w["hwnd"]
        cx, cy, angle, k, opacity, rv = card_pose(i, w, now)
        if opacity <= 0.01:
            continue
        pim = pill_img(w, rows, n_work, FRAME, hv == MAIN, round(k * 100.0) / 100.0, is_wb(w), not on_desk(w))
        if opacity < 0.995:
            pim = pim.copy()
            pim.putalpha(pim.getchannel("A").point(lambda v, a=opacity: int(v * a)))
        px, py = int(round(cx - pim.width / 2.0)), int(round(cy + CARD_H / 2.0 * k + 8))
        x0, y0 = max(px, 0), max(py, 0)
        x1, y1 = min(px + pim.width, g.ow), min(py + pim.height, g.oh)
        if x1 > x0 and y1 > y0:
            img.alpha_composite(pim, dest=(x0, y0), source=(x0 - px, y0 - py, x1 - px, y1 - py))
    # 九宫格托盘画在卡片/胶囊之上（展开时卡片条带已自动收一收让位；过渡的几帧里也保证九宫格不被卡片压住）
    timg = tray_img(now)
    tr = tray_rect()
    img.alpha_composite(timg, (tr[0], tr[1]))
    # 从九宫格往外拖时的“幽灵”格子（跟随光标，松手落在条带即移回大卡片）
    if DRAG and DRAG.get("moved") and DRAG.get("from") == "cell":
        _pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(_pt))
        gx, gy = _pt.x - GEO.win_x - CELL_W // 2, _pt.y - GEO.win_y - CELL_H // 2
        gh = cell_img(DRAG["w"])
        img.alpha_composite(gh, (max(0, min(g.ow - CELL_W, gx)), max(0, min(g.oh - CELL_H, gy))))
    return img


# ---------------- Genie 动画（Atrium genie_mesh.h 连续网格的逐行等价实现） ----------------
def infer_genie_dir(fr, to):
    ww = max(1.0, fr[2]); wh = max(1.0, fr[3])
    wcx = fr[0] + fr[2] / 2.0; wcy = fr[1] + fr[3] / 2.0
    icx = to[0] + to[2] / 2.0; icy = to[1] + to[3] / 2.0
    vertical = abs(icy - wcy) * ww >= abs(icx - wcx) * wh
    if vertical:
        return True, (1.0 if icy >= wcy else -1.0)
    return False, (1.0 if icx >= wcx else -1.0)


def genie_rows(fr, to, t, rows=GENIE_ROWS):
    """Atrium ComputeGenieRows：a=沿方向坐标，lo/hi=横向范围；fr→to 为屏幕坐标矩形"""
    vert, sign = infer_genie_dir(fr, to)
    wL, wT, wR, wB = fr[0], fr[1], fr[0] + fr[2], fr[1] + fr[3]
    iL, iT, iR, iB = to[0], to[1], to[0] + to[2], to[1] + to[3]
    icx = 0.5 * (iL + iR); icy = 0.5 * (iT + iB)
    if vert:
        a0 = wT if sign > 0 else -wB
        a1 = wB if sign > 0 else -wT
        b0, b1 = wL, wR
        aEnd = sign * icy
        iconHalf = 0.35 * max(0.0, iR - iL)
        iconMid = icx
    else:
        a0 = wL if sign > 0 else -wR
        a1 = wR if sign > 0 else -wL
        b0, b1 = wT, wB
        aEnd = sign * icx
        iconHalf = 0.35 * max(0.0, iB - iT)
        iconMid = icy
    bend = smoothstep(0.0, 0.42, t)
    slide = smoothstep(0.12, 1.0, t)
    a = []
    for r in range(rows + 1):
        v = r / rows
        u = max(0.0, min(1.0, slide * 1.9 - (1.0 - v) * 0.9))   # kLead = 0.9
        base = a0 + v * (a1 - a0)
        ar = base + (aEnd - base) * (u * u * (3.0 - 2.0 * u))
        if r > 0:
            ar = max(a[r - 1], ar)
        a.append(ar)
    lo = []; hi = []
    aDen = max(1.0, aEnd - a0)
    for r in range(rows + 1):
        uSide = max(0.0, min(1.0, (a[r] - a0) / aDen))
        kk = bend * smoothstep(0.0, 1.0, uSide)
        l = b0 + (iconMid - iconHalf - b0) * kk
        h = b1 + (iconMid + iconHalf - b1) * kk
        if h < l:
            l = h = 0.5 * (l + h)
        lo.append(l); hi.append(h)
    return vert, sign, a, lo, hi


def genie_prep(sprite):
    """窗口画面 → 预乘 + R/B 互换的 RGBa：其原始字节就是 DIB 需要的 BGRA 预乘（后续分带裁剪/缩放/粘贴全程零转换）"""
    pm = sprite.convert("RGBa")
    r, g, b, a = pm.split()
    return Image.merge("RGBa", (b, g, r, a))


_ZERO_CACHE = {}


def _zero_rgba(w, h):
    k = (w, h)
    z = _ZERO_CACHE.get(k)
    if z is None:
        z = Image.new("RGBa", (w, h), (0, 0, 0, 0))
        _ZERO_CACHE.clear()
        _ZERO_CACHE[k] = z
    return z


GENIE_GEO_ROWS = 96     # 连续映射的几何采样行数（网格单元只做分段线性近似，不再决定画面分块）
GENIE_CELL = 36          # 网格单元沿轴向高度（px）：越小轮廓越顺
GENIE_COLS = 8           # 横向列数
GENIE_THREADS = 8        # 并行线程（PIL transform 放开 GIL；按小任务动态派活，避免大带拖尾）
GENIE_TASK_AREA = 100000 # 单个任务的目标面积（px）：太碎会多出 GIL 串行的建网格/粘贴开销


def genie_frame(spm, fr, to, t, rows=None, canvas=None, bands=None, filt=None):
    """连续网格变形（PIL MESH 透视单元 + 越界采样=透明）：fr→to 屏幕矩形，t：0=窗口原样，1=收进目标。
    spm：genie_prep 过的预乘画面（RGBa）；返回 (RGBa 图, x, y) 或 (None, 0, 0)。
    连续 dest→src 映射（v 沿轴向分段线性、横向 lo/hi 连续插值），用 MESH 单元逼近：轮廓是平滑曲线、内容无接缝；
    每个单元只截取自己的横向范围，切成小任务按面积从大到小动态派给多线程（transform 期间释放 GIL）。"""
    if rows is None:
        rows = GENIE_GEO_ROWS
    t = max(0.0, min(1.0, t))
    vert, sign, a, lo, hi = genie_rows(fr, to, t, rows)
    if a[-1] - a[0] < 2.0:
        return None, 0, 0
    xs = (fr[0], fr[0] + fr[2], to[0], to[0] + to[2])
    ys = (fr[1], fr[1] + fr[3], to[1], to[1] + to[3])
    x0 = int(math.floor(min(xs))) - 2; y0 = int(math.floor(min(ys))) - 2
    x1 = int(math.ceil(max(xs))) + 2; y1 = int(math.ceil(max(ys))) + 2
    bw, bh = x1 - x0, y1 - y0
    P = [sign * v for v in a]
    if P[0] <= P[-1]:
        Q = P; V = [r / rows for r in range(rows + 1)]; LO = lo; HI = hi
    else:
        Q = P[::-1]; V = [1.0 - r / rows for r in range(rows + 1)]; LO = lo[::-1]; HI = hi[::-1]
    qmin, qmax = Q[0], Q[-1]
    SW0, SH0 = spm.width - 1, spm.height - 1

    def at_axis(q):
        """屏幕轴坐标 q → (v, lo, hi)：v∈[0,1] 源图轴向位置，lo/hi 横向范围（屏幕坐标）"""
        if q < qmin or q > qmax:
            return None
        i = bisect.bisect_right(Q, q) - 1
        if i < 0:
            i = 0
        elif i > rows - 1:
            i = rows - 1
        while i < rows - 1 and Q[i + 1] <= Q[i]:
            i += 1
        d = Q[i + 1] - Q[i]
        f = 0.0 if d <= 0 else (q - Q[i]) / d
        return (V[i] + f * (V[i + 1] - V[i]),
                LO[i] + f * (LO[i + 1] - LO[i]),
                HI[i] + f * (HI[i + 1] - HI[i]))

    if vert:
        ax_b = [y0 + min(bh, r * GENIE_CELL) for r in range((bh + GENIE_CELL - 1) // GENIE_CELL + 1)]
        lat_b = [x0 + (bw * c) // GENIE_COLS for c in range(GENIE_COLS + 1)]
    else:
        ax_b = [x0 + min(bw, r * GENIE_CELL) for r in range((bw + GENIE_CELL - 1) // GENIE_CELL + 1)]
        lat_b = [y0 + (bh * c) // GENIE_COLS for c in range(GENIE_COLS + 1)]
    n_ax = len(ax_b) - 1
    n_lat = len(lat_b) - 1
    info = [at_axis(q) for q in ax_b]

    def corner(i, j):
        inf = info[i]
        q = ax_b[i]; lat = lat_b[j]
        if inf is None:
            # 轴范围外：按边界处的斜率线性外推（不能直接丢到 v=-1，否则跨边界的那个网格单元会把真实内容挤出画面）
            span = max(1.0, qmax - qmin)
            if q < qmin:
                v0 = -(qmin - q) / span
                l0, h0 = LO[0], HI[0]
            else:
                v0 = 1.0 + (q - qmax) / span
                l0, h0 = LO[-1], HI[-1]
        else:
            v0, l0, h0 = inf
        d0 = h0 - l0
        u = (lat - l0) / d0 if d0 > 1e-6 else (-1.0 if lat < l0 else 2.0)
        if u < -4.0:
            u = -4.0
        elif u > 5.0:
            u = 5.0
        if vert:
            return (u * SW0, v0 * SH0)
        return (v0 * SW0, u * SH0)

    grid = [[corner(i, j) for j in range(n_lat + 1)] for i in range(n_ax + 1)]
    _t1 = time.perf_counter()
    if canvas is not None and canvas.size == (bw, bh):
        out = canvas
        out.paste(_zero_rgba(bw, bh), (0, 0))
    else:
        out = Image.new("RGBa", (bw, bh), (0, 0, 0, 0))
    _CURP["g_ze"] = _CURP.get("g_ze", 0.0) + (time.perf_counter() - _t1)

    # 任务：(估计面积, 轴向单元 i, 横向单元 [ja, jb))：每个任务只 transform 自己那块紧贴轮廓的小矩形
    tasks = []
    for i in range(n_ax):
        i0 = info[i]; i1 = info[i + 1]
        if i0 is None and i1 is None:
            continue
        if i0 is not None and i1 is not None:
            lmin = min(i0[1], i1[1]); hmax = max(i0[2], i1[2])
        else:
            t_ = i0 if i0 is not None else i1
            lmin = t_[1]; hmax = t_[2]
        ja = 0
        while ja < n_lat and lat_b[ja + 1] <= lmin:
            ja += 1
        jb = n_lat
        while jb > ja and lat_b[jb - 1] >= hmax:
            jb -= 1
        if jb <= ja:
            continue
        a_len = ax_b[i + 1] - ax_b[i]
        l_len = lat_b[jb] - lat_b[ja]
        if a_len < 1 or l_len < 1:
            continue
        g = int(math.ceil(a_len * l_len / float(GENIE_TASK_AREA)))
        if g > jb - ja:
            g = jb - ja
        if g < 1:
            g = 1
        for k in range(g):
            ja_k = ja + (jb - ja) * k // g
            jb_k = ja + (jb - ja) * (k + 1) // g
            tasks.append((a_len * (lat_b[jb_k] - lat_b[ja_k]), i, ja_k, jb_k))
    tasks.sort(reverse=True)

    def run(task):
        _, i, ja, jb = task
        g0 = grid[i]; g1 = grid[i + 1]
        if vert:
            ya = ax_b[i] - y0; yb = ax_b[i + 1] - y0
            la0 = lat_b[ja] - x0; lb1 = lat_b[jb] - x0
            mesh = []
            for j in range(ja, jb):
                la = lat_b[j] - x0; lb = lat_b[j + 1] - x0
                ul = g0[j]; ll = g1[j]; lr = g1[j + 1]; ur = g0[j + 1]
                mesh.append(((la - la0, ya, lb - la0, yb),
                             (ul[0], ul[1], ll[0], ll[1], lr[0], lr[1], ur[0], ur[1])))
            out.paste(spm.transform((lb1 - la0, yb - ya), Image.MESH, mesh, Image.BILINEAR), (la0, ya))
        else:
            xa = ax_b[i] - x0; xb = ax_b[i + 1] - x0
            ta0 = lat_b[ja] - y0; tb1 = lat_b[jb] - y0
            mesh = []
            for j in range(ja, jb):
                la = lat_b[j] - y0; lb = lat_b[j + 1] - y0
                ul = g0[j]; ll = g0[j + 1]; lr = g1[j + 1]; ur = g1[j]
                mesh.append(((0, la - ta0, xb - xa, lb - ta0),
                             (ul[0], ul[1], ll[0], ll[1], lr[0], lr[1], ur[0], ur[1])))
            out.paste(spm.transform((xb - xa, tb1 - ta0), Image.MESH, mesh, Image.BILINEAR), (xa, ta0))

    n_thr = min(GENIE_THREADS, len(tasks)) if (bw * bh > 160000 and len(tasks) > 1) else 1
    if n_thr <= 1:
        for tk in tasks:
            run(tk)
    else:
        lock = threading.Lock()
        nxt = [0]

        def worker():
            while True:
                with lock:
                    k = nxt[0]
                    if k >= len(tasks):
                        return
                    nxt[0] = k + 1
                run(tasks[k])

        ths = [threading.Thread(target=worker) for _ in range(n_thr)]
        for th in ths:
            th.start()
        for th in ths:
            th.join()
    return out, x0, y0


def present_image(hwnd, img, w, h, x, y, alpha=255):
    """PIL 图 → 持久 DIB（直写编码）→ ULW"""
    g = genie_surface(w, h)
    if img.mode == "RGBa":
        encode_to_mem(img, g[3], "RGBa", w * h * 4)
    else:
        encode_to_mem(img if img.mode == "RGBA" else img.convert("RGBA"), g[3], "BGRa", w * h * 4)
    return dib_present(hwnd, g, x, y, alpha)


def genie_sprite_for(hwnd, w_, h_):
    """窗口画面，按窗口宽等比缩到 ≤520 宽（快照本身 520~560 宽：取原生分辨率，飞行时只经一次双线性放大，最顺滑）"""
    sc = min(1.0, 520.0 / max(1, w_))
    tw, th = max(1, int(w_ * sc)), max(1, int(h_ * sc))
    snap = SNAPS.get(hwnd)
    if snap is not None:
        return cover(snap, tw, th).convert("RGBA")
    if "workbuddy" in EXE_CACHE.get(hwnd, ""):
        return cover(draw_wb_mini2(task_rows(), FRAME, REPLY), tw, th).convert("RGBA")
    # 没有快照时的兜底：纯色平铺（旧版用 rrect 超采样圆角，900x640 要 100ms+，是 genie 起步卡顿的元凶）
    return Image.new("RGBA", (tw, th), (236, 240, 252, 255))


def genie_in_target(w):
    """最小化 genie 飞入的目标矩形（屏幕坐标）：九宫格成员 → 它自己的格子；侧栏窗口 → 它的卡片"""
    g = GEO
    if w.get("small"):
        sw = small_wins()
        i = sw.index(w) if w in sw else 0
        r = grid_rect(i)
        return (g.win_x + r[0], g.win_y + r[1], r[2] - r[0], r[3] - r[1])
    shown = disp_wins()
    try:
        i = shown.index(w)
    except ValueError:
        i = 0
    cx, cy = card_target(i)
    return (g.win_x + cx - CARD_W / 2.0, g.win_y + cy - CARD_H / 2.0, CARD_W, CARD_H)


def start_genie_in(hwnd, rect):
    global GENIE
    if not DOCK or HIDDEN:
        return
    w = next((z for z in WINS if z["hwnd"] == hwnd), None)
    if w is None:      # WINS 是每秒刷新的，正常不会缺；缺了才现刷（省掉起飞帧里 10ms+ 的枚举）
        refresh_windows()
        w = next((z for z in WINS if z["hwnd"] == hwnd), None)
        if w is None:
            return
    sync_geo()
    to = genie_in_target(w)
    _t0 = time.perf_counter()
    spr = genie_sprite_for(hwnd, rect[2], rect[3])
    prof_add("g_spr", _t0)
    _t0 = time.perf_counter()
    spm = genie_prep(spr)
    prof_add("g_prep", _t0)
    set_prio(0x80)       # 飞行这 0.56s 提优先级，别被后台进程抢 CPU 掉帧
    GENIE = {"mode": "in", "sprite": spr, "spm": spm, "from": rect, "to": to, "t0": time.time(),
             "dur": GENIE_FLIGHT, "hwnd": hwnd}
    if _PERF_ON:
        try:
            open(os.path.join(BASE, "perf.log"), "a", encoding="utf-8").write("  genie-in fr=%s to=%s spm=%s\n" % (rect, to, spm.size))
        except Exception:
            pass


def start_genie_out(w, src_rect):
    global GENIE
    mx, my, mw, mh = GEO.main_rect
    to = (mx, my, mw, mh)
    _t0 = time.perf_counter()
    spr = genie_sprite_for(w["hwnd"], mw, mh)
    prof_add("g_spr", _t0)
    _t0 = time.perf_counter()
    spm = genie_prep(spr)
    prof_add("g_prep", _t0)
    set_prio(0x80)
    GENIE = {"mode": "out", "sprite": spr, "spm": spm, "from": src_rect, "to": to, "t0": time.time(),
             "dur": GENIE_FLIGHT, "hwnd": w["hwnd"], "restored": False}
    if _PERF_ON:
        try:
            open(os.path.join(BASE, "perf.log"), "a", encoding="utf-8").write("  genie-out fr=%s to=%s spm=%s\n" % (src_rect, to, spm.size))
        except Exception:
            pass


def _restore_worker(hwnd, rect):
    """还原 86% 处的三个调用（ShowWindow 实测 3~10ms 会卡住主线程一帧）放后台线程做"""
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        user32.SetWindowPos(hwnd, 0, rect[0], rect[1], rect[2], rect[3], 0x0014 | 0x0010)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        log_err()


def tick_genie(now):
    global GENIE, GENIE_HOLD, SUPPRESS, RESTACK_PENDING
    if not GENIE:
        return False
    G = GENIE
    e = (now - G["t0"]) / G["dur"]
    if G["mode"] == "out" and not G["restored"] and e >= 0.86:
        G["restored"] = True
        hwnd = G["hwnd"]
        x, y, w, h = G["to"]
        RESTORING[hwnd] = time.time() + 1.5
        threading.Thread(target=_restore_worker, args=(hwnd, (x, y, w, h)), daemon=True).start()
        # 其余窗口归位到主区（8ms 左右）不卡在飞行帧里做：落地后飞行层只剩淡出，再挪
        RESTACK_PENDING = (x, y, w, h, hwnd, now)
        SUPPRESS = time.time() + 1.0
    if e >= 1.0:
        if G["mode"] == "out":
            # 落地：画面停在落点（=窗口矩形），等 110ms 让窗口自己画出内容，再用 160ms 平滑淡出。
            # 停留帧直接从最后一帧画布里裁出落点矩形（最后一帧 t'≤0.1，形变 <2%，边缘差几像素露出的也是同一窗口）；
            # 万一离得太远再精确重算 t'=0 终帧。只做编码不做 resize（原先整图 resize 是 44ms 尖峰）
            tw, th = max(1, int(G["to"][2])), max(1, int(G["to"][3]))
            hold_dib = None
            try:
                _t0 = time.perf_counter()
                cv = G.get("canvas")
                if cv is not None and G.get("last_tp", 1.0) <= 0.12:
                    cx0 = int(round(G["to"][0])) - G["fx"]
                    cy0 = int(round(G["to"][1])) - G["fy"]
                    if cx0 >= 0 and cy0 >= 0 and cx0 + tw <= cv.width and cy0 + th <= cv.height:
                        hold_dib = dib_put_image(tw, th, cv.crop((cx0, cy0, cx0 + tw, cy0 + th)))
                if hold_dib is None:
                    fimg, fx, fy = genie_frame(G["spm"], G["to"], G["from"], 0.0, canvas=cv)
                    if fimg is not None:
                        cx0 = int(round(G["to"][0])) - fx
                        cy0 = int(round(G["to"][1])) - fy
                        hold_dib = dib_put_image(tw, th, fimg.crop((cx0, cy0, cx0 + tw, cy0 + th)))
                prof_add("g_hold", _t0)
            except Exception:
                log_err()
                hold_dib = None
            if hold_dib is None:
                hold_dib = dib_put_image(tw, th, G["sprite"])
            GENIE_HOLD = {"dib": hold_dib, "pos": (G["to"][0], G["to"][1]), "t0": now, "hwnd": G["hwnd"]}
            GENIE = None
            set_prio(0x20)
            return True
        GENIE = None
        set_prio(0x20)
        if GENW:
            user32.ShowWindow(GENW, 0)
        return True
    # Atrium：最小化（in）窗口→卡片：t=0→1 收进卡片中心，末段 14% 淡出；
    # 还原（out）卡片→窗口：同一张网格反向播放（t'=1-t，从卡片处的细条展开到铺满主区），全程不透明，
    # 到 86% 真实窗口在下方就位，落地后由 GENIE_HOLD 停留 110ms 再 160ms 淡出揭开
    t = max(0.0, min(1.0, e))
    _t0 = time.perf_counter()
    if G["mode"] == "out":
        opacity = 1.0
        G["last_tp"] = 1.0 - t
        img, x, y = genie_frame(G["spm"], G["to"], G["from"], 1.0 - t, canvas=G.get("canvas"))
    else:
        opacity = 1.0 - smoothstep(0.86, 1.0, t)
        img, x, y = genie_frame(G["spm"], G["from"], G["to"], t, canvas=G.get("canvas"))
    if img is not None:
        G["canvas"] = img
        G["fx"], G["fy"] = x, y
    prof_add("g_frm", _t0)
    if img is not None and GENW:
        user32.ShowWindow(GENW, 4)
        _t0 = time.perf_counter()
        present_image(GENW, img, img.width, img.height, x, y, alpha=int(255 * opacity))
        raise_ball()
        prof_add("g_ulw", _t0)
    if _PERF_ON:
        try:
            _n = time.perf_counter()
            _iv = (_n - G.get("_lp", _n)) * 1000
            G["_lp"] = _n
            open(os.path.join(BASE, "perf.log"), "a", encoding="utf-8").write(
                "  f %s t=%.3f iv=%.1f frm=%.1f ze=%.1f ulw=%.1f\n" % (
                    G["mode"], t, _iv, _CURP.get("g_frm", 0) * 1000, _CURP.get("g_ze", 0) * 1000,
                    _CURP.get("g_ulw", 0) * 1000))
        except Exception:
            pass
    return True


def tick_genie_hold(now):
    """还原落地后的停留（kGenieRestoreSettleMs=110ms）+ 淡出（kGenieDissolveMs=160ms，smoothstep）"""
    global GENIE_HOLD, GENIE_FADE
    if GENIE_HOLD:
        if now - GENIE_HOLD["t0"] < GENIE_SETTLE:
            return True
        GENIE_FADE = {"dib": GENIE_HOLD["dib"], "pos": GENIE_HOLD["pos"], "t0": now, "hwnd": GENIE_HOLD.get("hwnd")}
        GENIE_HOLD = None
        return True
    if not GENIE_FADE:
        return False
    F = GENIE_FADE
    k = (now - F["t0"]) / GENIE_DISSOLVE
    if k >= 1.0:
        GENIE_FADE = None
        if GENW:
            user32.ShowWindow(GENW, 0)
        return False
    a = 1.0 - smoothstep(0.0, 1.0, k)
    if GENW:
        dib_present(GENW, F["dib"], F["pos"][0], F["pos"][1], alpha=int(255 * a))
    return True


# ---------------- 悬浮球 ----------------
BALL_CACHE = {}


def ball_base():
    W = BALL + 2 * BSH
    if "base" in BALL_CACHE:
        return BALL_CACHE["base"]
    im = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    s1 = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    ImageDraw.Draw(s1).rounded_rectangle((BSH, BSH + 4, BSH + BALL, BSH + BALL + 4), 18, fill=(40, 50, 140, 96))
    s1 = s1.filter(ImageFilter.GaussianBlur(6))
    im.alpha_composite(s1)
    im.alpha_composite(logo_img(BALL), (BSH, BSH))
    BALL_CACHE["base"] = im
    return im


def ball_img(hover_k, working, frame):
    k = ("ball", round(hover_k, 2), working, (frame % 30) if working else 0)
    if k in BALL_CACHE:
        return BALL_CACHE[k]
    base = ball_base()
    W = base.width
    s = 1.0 + 0.10 * hover_k
    if s > 1.005:
        nw = int(round(W * s))
        im = base.resize((nw, nw), Image.BICUBIC)
    else:
        im = base.copy()
    if hover_k > 0.3:
        bs = int(BALL * s)
        im.alpha_composite(rrect(bs, bs, 18, fill=None, outline=(255, 255, 255, int(220 * hover_k)), width=2),
                           ((im.width - bs) // 2, (im.height - bs) // 2))
    if working:
        bx, by = im.width - 26, 2
        im.alpha_composite(rrect(20, 20, 10, fill=(255, 255, 255, 246), outline=(226, 232, 250, 255), width=1), (bx, by))
        im.alpha_composite(spinner_img(13, (frame * 12) % 360, ACCENT, 2), (bx + 3, by + 3))
    if len(BALL_CACHE) > 40:
        BALL_CACHE.clear()
        BALL_CACHE["base"] = base
    BALL_CACHE[k] = im
    return im


BALL_H = 0.0
BALL_STATE = {"hover": False, "down": None, "moved": False}


def raise_ball():
    """悬浮球永远压在停靠栏/缩略框/genie 层之上（始终点得到）"""
    hw = globals().get("HELPW")
    if hw and user32.IsWindow(hw) and user32.IsWindowVisible(hw):
        # 新手引导期间让引导遮罩盖在最上面，避免用户点到悬浮球触发收起/平铺
        return
    if BALLW:
        try:
            user32.SetWindowPos(BALLW, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        except Exception:
            pass


def show_ball(frame=0):
    global BALL_X, BALL_Y
    if not BALLW:
        return
    if BALL_X <= 0 or BALL_Y <= 0:
        wa = workarea()
        BALL_X = wa.right - BALL - 26
        BALL_Y = wa.bottom - 26 - TRAY_H_COL - 16 - BALL
    rows = task_rows()
    working = any(v["state"] == "working" for v in rows)
    img = ball_img(BALL_H, working, frame)
    s = img.width
    update_layered(BALLW, img, BALL_X + BALL // 2 - s // 2 - BSH, BALL_Y + BALL // 2 - s // 2 - BSH)
    raise_ball()


def ball_hit(sx, sy):
    return BALL_X <= sx <= BALL_X + BALL and BALL_Y <= sy <= BALL_Y + BALL


# ---------------- 命中测试 ----------------
def hit(lx, ly, now):
    """窗口局部坐标命中：('card'|'close', w, i) / ('menu'|'tray', None, -1) / ('cell', w, i) / (None,None,-1)"""
    mr = menu_rect()
    if mr[0] <= lx <= mr[2] and mr[1] <= ly <= mr[3]:
        return ("menu", None, -1)
    tr = tray_rect()
    if tr[0] <= lx <= tr[2] and tr[1] <= ly <= tr[3]:
        if tray_expanded():
            sw = small_wins()[:9]
            # 头部右侧「全钉 / 全松」按钮（一键把九宫格里所有小窗口全钉住 / 全松开）
            if sw:
                pr = tray_pinall_rect()
                if pr[0] <= lx <= pr[2] and pr[1] <= ly <= pr[3]:
                    return ("traypinall", None, -1)
            # 先测格子的关闭小叉（格子右上角圆钮，半径 8 + 容差）
            for i, w in enumerate(sw):
                r = grid_rect(i)
                ccx, ccy = r[2] - 5.0, r[1] + 5.0
                if (lx - ccx) ** 2 + (ly - ccy) ** 2 <= 10.0 ** 2:
                    return ("cellclose", w, i)
            # 格子的“小钉子”按钮（格子左上角圆钮）：点一下钉住 / 取消钉住
            for i, w in enumerate(sw):
                r = grid_rect(i)
                ccx, ccy = r[0] + 5.0, r[1] + 5.0
                if (lx - ccx) ** 2 + (ly - ccy) ** 2 <= 10.0 ** 2:
                    return ("cellpin", w, i)
            for i, w in enumerate(sw):
                r = grid_rect(i)
                if r[0] <= lx <= r[2] and r[1] <= ly <= r[3]:
                    return ("cell", w, i)
        return ("tray", None, -1)
    shown = disp_wins()
    # 先测关闭钮（在卡片外上角，半径 12 + 4 容差）：命中即保持该卡悬停，按钮不会闪没
    for i in range(len(shown) - 1, -1, -1):
        w = shown[i]
        cx, cy, angle, k, opacity, rv = card_pose(i, w, now)
        if opacity < 0.25 or rv < 0.9:
            continue
        ccx, ccy = close_pos_local(i, w, now)
        if (lx - ccx) ** 2 + (ly - ccy) ** 2 <= 17.0 ** 2:
            return ("close", w, i)
    for i in range(len(shown) - 1, -1, -1):
        w = shown[i]
        cx, cy, angle, k, opacity, rv = card_pose(i, w, now)
        if opacity < 0.25:
            continue
        half_w = CARD_W / 2.0 * k + 6
        top = cy - CARD_H / 2.0 * k - 8
        bot = cy + CARD_H / 2.0 * k + 34
        if cx - half_w <= lx <= cx + half_w and top <= ly <= bot:
            return ("card", w, i)
    return (None, None, -1)


# ---------------- 动作 ----------------
def wheel_steps(steps):
    """StageScroll::Wheel：循环分页（环形），每格 120；每张卡保留当前位置，弹簧滑向新槽位"""
    global RING_OFF, DIRTY
    base = big_wins()
    n = len(base)
    if n < 2 or not steps:
        return False
    RING_OFF = (RING_OFF - steps) % n
    DIRTY = True
    return True


def minimize_window(w):
    """再点一下主窗口卡片 → 缩回去（最小化；钩子接管，genie 吸入卡片）"""
    global MAIN, SUPPRESS
    hv = w["hwnd"]
    if MAIN == hv:
        MAIN = None
    SUPPRESS = time.time() + 0.4
    user32.ShowWindow(hv, 6)


def set_edge(e):
    global EDGE, REVEAL_START, REVEAL_FROM, SHOWN, HIDDEN, RING_OFF
    now = time.time()
    REVEAL_FROM = cur_reveal(now) if SHOWN else 0.0
    REVEAL_START = now
    SHOWN = True
    HIDDEN = False
    EDGE = e
    STATE["edge"] = e
    STATE["hidden"] = False
    save_state()
    POS.clear()
    RING_OFF = 0
    sync_geo(force=True)
    if DOCK:
        user32.ShowWindow(DOCK, 4)
        img = render_overlay(now)
        update_layered(DOCK, img, GEO.win_x, GEO.win_y)
        raise_ball()
    DIRTY = True


def toggle_hidden():
    global HIDDEN, REVEAL_START, REVEAL_FROM, SHOWN
    now = time.time()
    if not HIDDEN:
        HIDDEN = True
        REVEAL_FROM = cur_reveal(now)
        REVEAL_START = now
        SHOWN = False
    else:
        HIDDEN = False
        REVEAL_FROM = 0.0
        REVEAL_START = now
        SHOWN = True
        if DOCK:
            user32.ShowWindow(DOCK, 4)
            raise_ball()
    STATE["hidden"] = HIDDEN
    save_state()
    DIRTY = True


def promote(hwnd, restore_from=None, anim=True):
    """把窗口放到主区域；若最小化则先走 genie 还原动画"""
    global MAIN, SUPPRESS, ANIM, DIRTY, AUTO_MAIN_HOLD, CLOSE_HOLD
    if not hwnd or not user32.IsWindow(hwnd):
        return
    if TILE_STATE is not None:
        tile_reset()
    AI_FOLDER.pop(hwnd, None)
    AUTO_MAIN_HOLD = False
    CLOSE_HOLD = False      # 用户主动点开某个窗口 → 解除“关窗后不自动换主窗口”的保持
    DIRTY = True
    if user32.IsIconic(hwnd) and restore_from is not None:
        MAIN = hwnd
        SUPPRESS = time.time() + 1.2
        start_genie_out(next((w for w in WINS if w["hwnd"] == hwnd), {"hwnd": hwnd}), restore_from)
        return
    MAIN = hwnd
    RESTING.discard(hwnd)   # 进了主区就不再是“已收起”（屏外停靠态还原时不会触发 MINIMIZEEND，只能在这清）
    if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    x, y, w, h = main_rect()
    SUPPRESS = time.time() + 0.8
    if anim:
        r = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        if r.left < -10000 or r.top < -10000:
            anim = False    # 屏外停靠态（WorkBuddy 被挪到 -32000 之类）：直接摆到位，不从屏幕外飞进来
        else:
            ANIM = {"hwnd": hwnd, "from": (r.left, r.top, r.right - r.left, r.bottom - r.top), "to": (x, y, w, h),
                    "t0": time.time(), "dur": 0.30}
    if not anim:
        user32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0014 | 0x0010)
    user32.SetForegroundWindow(hwnd)
    for o in WINS:
        if o["hwnd"] != hwnd:
            if o["small"] and o["pinned"]:
                # 别的钉子窗口还露在外面 → 换主窗口时立刻收回它的格子（不等异步前台钩子）
                if user32.IsWindow(o["hwnd"]) and user32.IsWindowVisible(o["hwnd"]) and not user32.IsIconic(o["hwnd"]):
                    _stash_pinned_small(o["hwnd"], clear_main=False)
                continue
            if not user32.IsIconic(o["hwnd"]):
                user32.SetWindowPos(o["hwnd"], wt.HWND(1), x, y, w, h, 0x0010)
                RESTING.discard(o["hwnd"])   # 已被叠到主窗口后面（仍在桌面显示），不是“已收起”


def main_rect():
    return GEO.main_rect


def arrange_all():
    """一键整理：把此刻桌面上所有开着的普通窗口按实际数量排成网格平铺
    （3 个开着的就排三栏、2 个就两栏、4 个就 2×2…），不再只放大一个、把其余窗口叠在后面。"""
    if HIDDEN:
        toggle_hidden()
    tile_layout()


# ---------------- 一键平铺（悬浮球三态循环） ----------------
def _tileable():
    """当前真正摆在桌面上的普通窗口：一律按 Windows 的真实状态判断
    （活着 / 可见 / 没最小化 / 尺寸正常 / 没跑到屏幕外），不看 small / RESTING 这些内部标记——
    标记会残留或滞后（比如文件夹被当成“AI 打开的”收进九宫格、或某窗口 small 了但实际还摆在桌面上），
    按标记过滤就会出现“桌面上明明 3 个窗口，平铺只排了 2 个”的怪事。
    只排除：九宫格钉子（UniClash 等，钉住就是要它待机不参与）。"""
    out = []
    try:
        vx0 = user32.GetSystemMetrics(76); vy0 = user32.GetSystemMetrics(77)
        vw = user32.GetSystemMetrics(78); vh = user32.GetSystemMetrics(79)
        vx1, vy1 = (vx0 + vw, vy0 + vh) if vw > 0 and vh > 0 else (0, 0, 1920, 1080)
    except Exception:
        vx0, vy0, vx1, vy1 = 0, 0, 1920, 1080
    for w in WINS:
        hv = w["hwnd"]
        if w["pinned"]:
            continue
        if not user32.IsWindow(hv) or user32.IsIconic(hv) or not user32.IsWindowVisible(hv):
            continue
        r = wt.RECT()
        if not user32.GetWindowRect(hv, ctypes.byref(r)):
            continue
        if r.right - r.left < 140 or r.bottom - r.top < 90:
            continue
        if r.right <= vx0 - 200 or r.bottom <= vy0 - 200 or r.left >= vx1 + 200 or r.top >= vy1 + 200:
            continue
        out.append(w)
    return out


def _win_insets(hv):
    """窗口的“隐形边框”（DWM 扩展边框）：GetWindowRect 比肉眼看到的窗口多出来的那圈
    （Win10/11 上常见左/右/下各 7px，而且各应用不一样：Antigravity 有 7px，WorkBuddy 系是 0）。
    排版一律按“肉眼可见矩形”算，再把各自隐形边框补回去，肉眼看到的缝才真正等宽、上下左右才真正对称。"""
    try:
        wr = wt.RECT()
        if not user32.GetWindowRect(hv, ctypes.byref(wr)):
            return (0, 0, 0, 0)
        er = wt.RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(hv, 9, ctypes.byref(er), ctypes.sizeof(er)) != 0:
            return (0, 0, 0, 0)
        l = max(0, er.left - wr.left); t = max(0, er.top - wr.top)
        r = max(0, wr.right - er.right); b = max(0, wr.bottom - er.bottom)
        if l > 40 or t > 40 or r > 40 or b > 40 or er.right - er.left < 60 or er.bottom - er.top < 60:
            return (0, 0, 0, 0)
        return (l, t, r, b)
    except Exception:
        return (0, 0, 0, 0)


def _winrect_for_visible(hv, vis):
    """把“肉眼可见矩形 (x, y, w, h)”换算成 SetWindowPos 要填的窗口矩形（补回该窗口自己的隐形边框）"""
    l, t, r, b = _win_insets(hv)
    return (int(vis[0]) - l, int(vis[1]) - t, int(vis[2]) + l + r, int(vis[3]) + t + b)


def _tile_grid(area, n):
    """把主区域排成 n 格，**铺满整个区域、不留大空洞**，行与行之间等高等缝：
      1 → 整屏；2 → 左右两栏；3 → 三栏并排（不再 2×2 缺一角）；4 → 2×2；
      5 → 上排 3 格、下排 2 格并**各自拉宽占满整行**（不再两个挤中间、两边空）；6 → 3×2；
      7 及以上 → 按 ceil(sqrt(n)) 列数排，末行不满的把每格拉宽占满整行。
    """
    if n <= 0:
        return []
    ax, ay, aw, ah = area
    fixed = {1: (1, 1), 2: (2, 1), 3: (3, 1), 4: (2, 2), 5: (3, 2), 6: (3, 2)}
    if n in fixed:
        cols, rows = fixed[n]
    else:
        cols = int(math.ceil(math.sqrt(n)))
        rows = int(math.ceil(n / float(cols)))
    m, g = 6, 6
    ch = max(40, int((ah - 2 * m - (rows - 1) * g) / rows))
    total_h = rows * ch + (rows - 1) * g
    y0 = ay + (ah - total_h) // 2
    out = []
    i = 0
    for r in range(rows):
        cnt = min(cols, n - i)
        if cnt <= 0:
            break
        # 这一行有几格就按几格均分整行宽度（末行不满会自动拉宽，铺满不留白）
        cw = max(40, int((aw - 2 * m - (cnt - 1) * g) / cnt))
        x0 = ax + (aw - (cnt * cw + (cnt - 1) * g)) // 2
        for c in range(cnt):
            out.append((x0 + c * (cw + g), y0 + r * (ch + g), cw, ch))
            i += 1
    return out


def tile_reset():
    """退出平铺态（点卡片放大 / 一键整理主窗口 / 还原到普通态时调用）"""
    global TILE_STATE, TILE_RAW, TILE_ORDER, TILE_RECTS, TILE_FOCUS
    TILE_STATE = None
    TILE_RAW = False
    TILE_ORDER = []
    TILE_RECTS = {}
    TILE_FOCUS = None
    _MIN_SAVED_FOCUS[0] = None
    _TILE_MOUSE["down"] = None
    _TILE_Q.clear()
    _TILE_USER_TS.clear()
    _TILE_DRAGGING.clear()
    _TILE_LASTCLICK["hwnd"] = None
    _TILE_REFLOW_AT[0] = 0.0


def tile_layout():
    """第 1 下：把桌面上显示中的窗口全部平铺成等大网格（主区域，不盖停靠栏）"""
    global TILE_STATE, TILE_RECTS, TILE_ORDER, TILE_RAW, TILE_FOCUS, SUPPRESS, DIRTY, MAIN, AUTO_MAIN_HOLD, RING_OFF
    if GEO is None:
        return False
    if TILE_STATE == "min":
        # 当前是「全部暂收露桌面」状态：先把暂收的窗口全部还原出来，再按数量强制平铺（丢弃手动调过的大小）
        SUPPRESS = time.time() + 0.8
        _restored = False
        for _hv in TILE_ORDER:
            if user32.IsWindow(_hv):
                if user32.IsIconic(_hv):
                    user32.ShowWindow(_hv, 9)
                RESTING.discard(_hv)
                MIN_PENDING.pop(_hv, None)
                _restored = True
        if _restored:
            time.sleep(0.08)   # 等个别应用退出最小化状态，再统一按标准格摆位
    try:
        refresh_windows()       # WINS 平时每 1 秒才刷一次；平铺/重排前必须先刷，否则刚开的新窗口会被漏掉
    except Exception:
        pass
    wins = _tileable()
    if not wins:
        if TILE_STATE == "min":
            tile_reset()        # 暂收的窗口全被关掉了：退回普通态，别卡在 min
        return False
    rects = _tile_grid(GEO.main_rect, len(wins))
    SUPPRESS = time.time() + 0.6
    wrects = []
    for w, r in zip(wins, rects):
        hv = w["hwnd"]
        if user32.IsZoomed(hv) or user32.IsIconic(hv):
            user32.ShowWindow(hv, 9)
        wr = _winrect_for_visible(hv, r)      # 按肉眼可见矩形对齐（补回各自隐形边框），四个格子看起来才真等大、对称
        wrects.append(wr)
        user32.SetWindowPos(hv, 0, int(wr[0]), int(wr[1]), int(wr[2]), int(wr[3]), 0x0414)  # SWP_NOSENDCHANGING：绕过应用最小尺寸限制，保证等大
        RESTING.discard(hv)       # 平铺=窗口已在桌面上显示，清掉可能残留的“已收起”标记
        MIN_PENDING.pop(hv, None)
        if w["small"]:            # 它在桌面上露着，却还挂着“九宫格待机”的标记 → 归位成大卡片，停靠栏状态和桌面一致
            w["small"] = False
            POS.pop(hv, None)
            RING_OFF = 0
            sync_geo()
    TILE_STATE = "tile"
    TILE_RAW = False
    TILE_FOCUS = None          # 等大平铺（取消聚焦放大）
    _MIN_SAVED_FOCUS[0] = None
    TILE_ORDER = [w["hwnd"] for w in wins]
    TILE_RECTS = {w["hwnd"]: wr for w, wr in zip(wins, wrects)}
    _TILE_REFLOW_AT[0] = 0.0
    _TILE_USER_TS.clear()     # 整理=一律回标准格子，不保留之前手动拖拽/调过的大小和位置
    _TILE_DRAGGING.clear()
    _TILE_FIX_T.clear()
    _TILE_LASTCLICK["hwnd"] = None
    MAIN = None
    AUTO_MAIN_HOLD = False
    CARD_SEL.clear()
    DIRTY = True
    return True


def tile_focus(hwnd):
    """平铺态下的“聚焦放大”：被双击的窗口变大占主区左侧大部分，其余窗口缩成靠右一列小窗（约 1.5 倍卡片大小）；
    保持 TILE_STATE=="tile"（不退出平铺）。再双击其它小窗 → 它变大、原来的大窗变回小窗，3~4 个窗口可以快速轮动。
    再双击大窗空白处 / 一键整理 / 悬浮球第二下 → 回到等大平铺。"""
    global TILE_FOCUS, TILE_RECTS, TILE_ORDER, SUPPRESS, DIRTY, MAIN, AUTO_MAIN_HOLD
    if TILE_STATE != "tile" or GEO is None:
        return False
    try:
        refresh_windows()
    except Exception:
        pass
    wins = _tileable()
    if not wins or not any(w["hwnd"] == hwnd for w in wins):
        return False
    order = [w for w in wins if w["hwnd"] == hwnd] + [w for w in wins if w["hwnd"] != hwnd]
    ax, ay, aw, ah = GEO.main_rect
    m, g = 6, 6          # 边距、缝宽与等大平铺完全一致：四边对齐、所有缝等宽
    k = len(order) - 1
    inner_w = aw - 2 * m
    inner_h = ah - 2 * m
    if k <= 0:
        rects = [(ax + m, ay + m, inner_w, inner_h)]
    else:
        # 大窗占左侧，右侧一列小窗；小窗列宽 = 内宽约 24%（随屏幕自适应），
        # 其余 k 个小窗在整列里**平分高度**：上沿与大窗齐平、下沿与大窗齐平、右边与主区齐平，缝全部 6px
        sw = max(140, min(int(round((inner_w - g) * 0.24)), inner_w // 2))
        big_w = inner_w - sw - g
        total_h = inner_h - (k - 1) * g
        base_h = total_h // k
        rem = total_h - base_h * k          # 整除余下的 1~2px 摊给前几个，高度最多只差 1px，不把余数全堆在最后一个
        rects = [(ax + m, ay + m, big_w, inner_h)]
        sx = ax + m + big_w + g
        y = ay + m
        for i in range(k):
            h_i = base_h + (1 if i < rem else 0)
            rects.append((sx, y, sw, h_i))
            y += h_i + g
    SUPPRESS = time.time() + 0.6
    wrects = []
    for w, r in zip(order, rects):
        hv = w["hwnd"]
        if user32.IsZoomed(hv) or user32.IsIconic(hv):
            user32.ShowWindow(hv, 9)
        wr = _winrect_for_visible(hv, r)      # 同上：按肉眼可见矩形摆位，大窗/小窗四边对齐、所有缝肉眼等宽
        wrects.append(wr)
        user32.SetWindowPos(hv, 0, int(wr[0]), int(wr[1]), int(wr[2]), int(wr[3]), 0x0414)
        RESTING.discard(hv)
        MIN_PENDING.pop(hv, None)
    TILE_ORDER = [w["hwnd"] for w in order]
    TILE_RECTS = {w["hwnd"]: wr for w, wr in zip(order, wrects)}
    TILE_FOCUS = hwnd
    _FOCUS_MEM[0] = hwnd      # 记住这次的主工作区大窗，供「主工作区」按钮恢复
    _TILE_REFLOW_AT[0] = 0.0
    _TILE_USER_TS.clear()
    _TILE_DRAGGING.clear()
    _TILE_FIX_T.clear()
    _TILE_LASTCLICK["hwnd"] = None
    MAIN = None
    AUTO_MAIN_HOLD = False
    DIRTY = True
    return True


def main_workspace():
    """右键菜单「主工作区」：恢复/进入「1 大 + 其余小」的主次工作区。
    大窗 = 上一次聚焦过的大窗（比如反重力）；还没聚焦过（或那个窗口已关掉）→ 用当前主区窗口，再没有就用排布里第一个窗口。
    在普通态/收起露桌面态下点它也直接进主次工作区。「一键整理」仍是等大平铺。"""
    if HIDDEN:
        toggle_hidden()
    _prev_main = MAIN
    if TILE_STATE != "tile":
        # 普通态或收起露桌面态：先按一键整理把窗口全部放出来摆成等大网格（tile_layout 内部会先还原暂收窗口）
        if not tile_layout():
            return False
    try:
        refresh_windows()
    except Exception:
        pass
    wins = _tileable()
    if not wins:
        return False
    ids = [w["hwnd"] for w in wins]
    target = _FOCUS_MEM[0]
    if target not in ids:
        target = _prev_main if _prev_main in ids else ids[0]
    return tile_focus(target)


def tile_minimize():
    """第 2 下：把当前显示中的窗口全部暂时收起（一次收起、不播 genie），把桌面露出来"""
    global TILE_STATE, TILE_RECTS, TILE_ORDER, TILE_RAW, BULK_MIN_UNTIL, SUPPRESS, MAIN, DIRTY, AUTO_MAIN_HOLD
    try:
        refresh_windows()       # 同 tile_layout：先刷新窗口名单，免得刚开的新窗口漏收
    except Exception:
        pass
    wins = _tileable()
    if not wins:
        return False
    was_tile = (TILE_STATE == "tile")
    now = time.time()
    BULK_MIN_UNTIL = now + 0.8
    SUPPRESS = now + 0.8
    rects = {}
    for w in wins:
        hv = w["hwnd"]
        # 一律读“此刻屏幕上真实的矩形”（用户可能拖过位置/调过大小），不再拿平铺时的默认格子尺寸
        r = None
        rr = wt.RECT()
        if user32.GetWindowRect(hv, ctypes.byref(rr)) and (rr.right - rr.left) > 50 and rr.left > -10000:
            r = (rr.left, rr.top, rr.right - rr.left, rr.bottom - rr.top)
        if r is None:
            r = TILE_RECTS.get(hv)
        if r is not None:
            rects[hv] = r
        RESTING.add(hv)
        MIN_PENDING.pop(hv, None)
        user32.ShowWindow(hv, 6)
    TILE_RECTS = rects
    TILE_ORDER = [w["hwnd"] for w in wins]
    TILE_STATE = "min"
    TILE_RAW = not was_tile
    _MIN_SAVED_FOCUS[0] = TILE_FOCUS     # 收起前是聚焦态就记住它的大窗，第二下还原时恢复这个主次排布
    _TILE_DRAGGING.clear()
    MAIN = None
    AUTO_MAIN_HOLD = False
    CARD_SEL.clear()
    DIRTY = True
    return True


def tile_restore():
    """第 3 下：把刚才收起的窗口按原位置放回来（中途关掉的跳过）"""
    global TILE_STATE, TILE_ORDER, TILE_RECTS, TILE_RAW, SUPPRESS, DIRTY
    SUPPRESS = time.time() + 0.8
    alive = []
    for hv in TILE_ORDER:
        if not user32.IsWindow(hv):
            continue
        r = TILE_RECTS.get(hv)
        if r is None:
            continue
        if user32.IsIconic(hv):
            user32.ShowWindow(hv, 9)
        user32.SetWindowPos(hv, 0, int(r[0]), int(r[1]), int(r[2]), int(r[3]), 0x0414)  # SWP_NOSENDCHANGING：绕过应用最小尺寸限制，保证等大
        RESTING.discard(hv)
        MIN_PENDING.pop(hv, None)
        alive.append(hv)
    TILE_ORDER = alive
    # 按还原后窗口的真实落位回填 TILE_RECTS（有的应用最小尺寸限制会让实际尺寸略大于保存值），守护按新值保持，不回弹
    for _hv in alive:
        _rr = wt.RECT()
        if user32.GetWindowRect(_hv, ctypes.byref(_rr)):
            TILE_RECTS[_hv] = (_rr.left, _rr.top, _rr.right - _rr.left, _rr.bottom - _rr.top)
    if TILE_RAW:
        tile_reset()
    else:
        TILE_STATE = "tile"
        # 收起前若是「1 大 + 小窗列」聚焦态，右键「还原窗口」把窗口摆回原位后，聚焦标记也要一起还原，
        # 否则屏幕上是大窗但 TILE_FOCUS 为空，下次双击大窗会被当成“非聚焦态大窗”走空白判定
        _f = _MIN_SAVED_FOCUS[0]
        TILE_FOCUS = _f if (_f in alive) else None
    _MIN_SAVED_FOCUS[0] = None
    _TILE_DRAGGING.clear()
    DIRTY = True
    return bool(alive)


def ball_cycle():
    """悬浮球左键：整理态 → 全部暂收露桌面；再点 → 把窗口放回来并按收起前的形态恢复：
    收起前是等大平铺 → 恢复等大平铺；收起前是「1 大 + 小窗列」的聚焦态 → 仍恢复成那个窗口大、其余小的主次排布
    （若收起期间那个大窗被关掉了，则退化成按当前开着的数量等大平铺）。一键整理/右键平铺仍是强制等大平铺。"""
    if HIDDEN:
        toggle_hidden()
    if TILE_STATE == "tile":
        tile_minimize()
        return
    _f = _MIN_SAVED_FOCUS[0]
    ok = tile_layout()   # None=直接平铺；"min"=先把暂收窗口全放回来（tile_layout 内部处理）并清掉 _MIN_SAVED_FOCUS
    if _f and ok:
        tile_focus(_f)


def toggle_small(w):
    """右键菜单：送进九宫格待机（移出侧栏 + 最小化飞进格子）/ 移回大卡片"""
    global DIRTY
    hv = w["hwnd"]
    if not w["small"]:
        if len(small_wins()) >= 9:
            return
        w["small"] = True
        _pin_pid_add(w)
        RING_OFF = 0
        sync_geo()
        POS.pop(hv, None)
        DIRTY = True
        if user32.IsWindow(hv) and not user32.IsIconic(hv):
            minimize_window(w)      # 钩子接管 → genie 飞进它自己的格子
    else:
        w["small"] = False
        if w["pinned"]:
            w["pinned"] = False       # 从九宫格移回大卡片：小钉子失效
            _pin_pid_forget(hv)
        RING_OFF = 0
        sync_geo()
        DIRTY = True


def _ctrl_down():
    """Ctrl 是否按着（多选）"""
    try:
        return bool(user32.GetAsyncKeyState(0x11) & 0x8000)
    except Exception:
        return False


def toggle_select(w):
    """按住 Ctrl 点右侧卡片：加入 / 移出多选"""
    global DIRTY
    hv = w["hwnd"]
    if hv in CARD_SEL:
        CARD_SEL.discard(hv)
    else:
        CARD_SEL.add(hv)
    DIRTY = True


def clear_select():
    global DIRTY
    if CARD_SEL:
        CARD_SEL.clear()
        DIRTY = True


def _sel_wins(sel=None, all_wins=False):
    """已选中的有效窗口（按停靠栏里的显示顺序；sel 可以是窗口 dict 列表或 hwnd 列表）"""
    if sel is None:
        hvs = CARD_SEL
    else:
        hvs = {x["hwnd"] if isinstance(x, dict) else x for x in sel}
    base = WINS if all_wins else big_wins()
    return [w for w in base if w["hwnd"] in hvs]


def batch_small(sel=None):
    """多选 → 一起调小到九宫格（超过 9 格只收放得下的；已收起/最小化的直接进格子待机，显示中的逐个 genie 飞进格子）"""
    global RING_OFF, TRAY_HOV, DIRTY
    ws = _sel_wins(sel)
    CARD_SEL.clear()
    if not ws:
        return 0
    room = max(0, 9 - len(small_wins()))
    todo = [w for w in ws if not w["small"]][:room]
    if not todo:
        DIRTY = True
        return 0
    for w in todo:
        hv = w["hwnd"]
        w["small"] = True
        POS.pop(hv, None)
    RING_OFF = 0
    sync_geo()
    TRAY_HOV = 1.0
    DIRTY = True
    for w in todo:
        hv = w["hwnd"]
        if user32.IsWindow(hv) and not user32.IsIconic(hv) and hv not in RESTING:
            minimize_window(w)      # 钩子接管 → genie 飞进它自己的格子（多个排队按顺序飞）
    return len(todo)


def batch_promote(sel=None, target_hwnd=None):
    """多选 → 一起放大到主区：九宫格里的移出并还原、已收起的还原，点右键的那张作为主窗口放大到主区（其余垫在它后面）"""
    global RING_OFF, TRAY_HOV, DIRTY, SUPPRESS
    ws = _sel_wins(sel, True)
    CARD_SEL.clear()
    if not ws:
        return 0
    now = time.time()
    target = next((w for w in ws if w["hwnd"] == target_hwnd), None) or ws[-1]
    thv = target["hwnd"]
    src = None
    if thv in RESTING or user32.IsIconic(thv):
        # 目标窗口若在九宫格 / 卡片收起态：算出它现在的画面位置，供 genie 飞出还原
        if target["small"] and target in small_wins():
            gr = grid_rect(small_wins().index(target))
            src = (GEO.win_x + gr[0], GEO.win_y + gr[1], gr[2] - gr[0], gr[3] - gr[1])
        if src is None:
            shown = disp_wins()
            idx = shown.index(target) if target in shown else 0
            cx, cy, angle, k, op, rv = card_pose(idx, target, now)
            src = (GEO.win_x + cx - CARD_W / 2.0, GEO.win_y + cy - CARD_H / 2.0, CARD_W, CARD_H)
    SUPPRESS = now + 1.0
    was_small = False
    others = []
    for w in ws:
        hv = w["hwnd"]
        if w["small"]:
            w["small"] = False
            was_small = True
            if w["pinned"]:
                w["pinned"] = False
                _pin_pid_forget(hv)
        POS.pop(hv, None)
        if not user32.IsWindow(hv):
            continue
        AI_FOLDER.pop(hv, None)
        if hv == thv:
            continue
        RESTING.discard(hv)
        MIN_PENDING.pop(hv, None)
        if user32.IsIconic(hv):
            user32.ShowWindow(hv, 9)
        others.append(hv)
    if was_small:
        RING_OFF = 0
        sync_geo()
    TRAY_HOV = 0.0
    mx, my, mw, mh = main_rect()
    for hv in others:
        try:
            user32.SetWindowPos(hv, wt.HWND(1), mx, my, mw, mh, 0x0410)
        except Exception:
            pass
    if (thv in RESTING or user32.IsIconic(thv)) and src is not None and user32.IsIconic(thv):
        promote(thv, restore_from=src)          # genie 从卡片/格子飞出还原到主区（仅限真最小化的窗口，屏外停靠态抓不到精灵）
    else:
        RESTING.discard(thv)
        MIN_PENDING.pop(thv, None)
        promote(thv, anim=True)                 # 从当前位置顺滑放大到主区（屏外停靠态会由 promote 内部改成直接摆位）
    DIRTY = True
    return len(ws)


def toggle_pin(w):
    global DIRTY
    w["pinned"] = not w["pinned"]
    if w["small"]:
        # 九宫格里的小钉子：钉住 → 老老实实待在格子里（自己弹出来会被静默收回）；不重排格子顺序
        if w["pinned"]:
            _pin_pid_add(w)
        else:
            _pin_pid_forget(w["hwnd"])
        DIRTY = True
        return
    WINS.sort(key=lambda z: 0 if (z["pinned"] and not z["small"]) else 1)
    DIRTY = True


def toggle_pin_all():
    """九宫格头部「全钉 / 全松」：一键把九宫格里所有小窗口全钉住（锁死，自己弹出来会被静默收回格子）；
    已经全钉住时再点一下 → 全部松开（都不再自动收回）"""
    global DIRTY
    sw = small_wins()
    if not sw:
        return
    all_pinned = all(z.get("pinned") for z in sw)
    if all_pinned:
        for z in sw:
            z["pinned"] = False
            _pin_pid_forget(z["hwnd"])
    else:
        for z in sw:
            if not z.get("pinned"):
                z["pinned"] = True
                _pin_pid_add(z)
    DIRTY = True


def request_redraw():
    global DIRTY
    DIRTY = True


CAPTURING = set()


def capture_async(hwnd):
    """在窗口还可见时（MINIMIZESTART）异步抓一张画面，供 genie 动画用"""
    CAPTURING.add(hwnd)

    def run():
        try:
            im = capture_window(hwnd)
            if im is not None:
                if im.width > 520:
                    im = im.resize((520, max(1, int(im.height * 520 / im.width))), Image.BILINEAR)
                with SNAP_LOCK:
                    SNAPS[hwnd] = im
                    SNAP_VER[hwnd] = SNAP_VER.get(hwnd, 0) + 1
                request_redraw()
        except Exception:
            pass
        finally:
            CAPTURING.discard(hwnd)
    threading.Thread(target=run, daemon=True).start()


# ---------------- 快照线程 ----------------
SNAP_LOCK = threading.Lock()


def snap_worker():
    """后台缩略图：每轮只抓一个窗口（轮询），不在启动时集中抓取，避免卡顿/抢 CPU"""
    first = True
    i = 0
    while True:
        time.sleep(0.20 if first else 0.32)
        first = False
        try:
            if time.time() < BUSY_UNTIL[0]:
                continue   # 正在做动画：不抢 CPU/GIL，避免掉帧
            ws = [w for w in list(WINS) if not is_wb(w) and w["hwnd"] not in RESTING
                  and user32.IsWindow(w["hwnd"]) and not user32.IsIconic(w["hwnd"]) and user32.IsWindowVisible(w["hwnd"])]
            if not ws:
                continue
            w = ws[i % len(ws)]
            i += 1
            hv = w["hwnd"]
            im = capture_window(hv)
            if im is not None:
                if im.width > 560:
                    im = im.resize((560, max(1, int(im.height * 560 / im.width))), Image.BILINEAR)
                with SNAP_LOCK:
                    SNAPS[hv] = im
                    SNAP_VER[hv] = SNAP_VER.get(hv, 0) + 1
                request_redraw()
        except Exception:
            pass


# ---------------- 主循环 ----------------
_last_tick_t = [0.0]


def auto_main_step():
    """舞台主窗口维护：主窗口没了/被收起时，让下一张还开着的窗口顶上。
    例外：① AUTO_MAIN_HOLD（主窗口被任务栏收起）② CLOSE_HOLD（用户刚用 ✕ 关掉主窗口）→ 只关那一个，
    不自动换主窗口、不把别的窗口顶到主区（可以连着点几个 ✕）；等用户主动点开某个窗口（promote）才恢复。"""
    global MAIN, AUTO_MAIN_HOLD, CLOSE_HOLD
    if AUTO_MAIN_HOLD and (not MAIN or not user32.IsWindow(MAIN) or not any(w["hwnd"] == MAIN for w in WINS)):
        AUTO_MAIN_HOLD = False   # 被任务栏收起的主窗口已关掉：解除保持，让舞台自动让位
    if CLOSE_HOLD:
        if MAIN and (not user32.IsWindow(MAIN) or not any(w["hwnd"] == MAIN for w in WINS)):
            MAIN = None          # 刚被 ✕ 关掉的主窗口：清掉引用即可，其余窗口/卡片保持原样
        return
    # 主窗口被收起/关掉后（或还没定主窗口）：舞台让给下一张还开着的窗口（genie 还原飞行中除外；平铺/暂收态不抢主区）
    if TILE_STATE is None and not AUTO_MAIN_HOLD and (not MAIN or MAIN in RESTING or not user32.IsWindow(MAIN) or user32.IsIconic(MAIN)):
        if not ((GENIE and GENIE.get("mode") == "out" and GENIE.get("hwnd") == MAIN) or
                (MAIN and time.time() < RESTORING.get(MAIN, 0.0))):
            cand = [w for w in disp_wins() if w["hwnd"] not in RESTING and not user32.IsIconic(w["hwnd"]) and user32.IsWindow(w["hwnd"])]
            if cand:
                if cand[0]["hwnd"] != MAIN:
                    promote(cand[0]["hwnd"], anim=False)
            else:
                MAIN = None


def tick():
    global FRAME, _last_poll, _last_refresh, ANIM, DIRTY, BALL_H, TRAY_HOV, GENIE, GENIE_HOLD, GENIE_FADE, HIDDEN, SUPPRESS, MAIN, _GENIE_WAS, AUTO_MAIN_HOLD, TRAY_HOVER_OFF, TRAY_PIN
    global SHOWN, REVEAL_START, REVEAL_FROM, HOVER_CLOSE, DROP_TRAY, BUSY_UNTIL, RESTACK_PENDING, HOVER_CELL, HOVER_CELL_CLOSE, HOVER_PINALL
    FRAME += 1
    now = time.time()
    dt = max(0.004, min(0.05, now - _last_tick_t[0])) if _last_tick_t[0] else 0.016
    _last_tick_t[0] = now
    _tpre = time.perf_counter()
    _CURP.clear()
    anim = False
    ov_anim = False      # 只有「停靠栏画面会变」的动画才置 True（genie 飞行层单独算，见下）
    # 任务/回复由后台线程轮询；这里只比对签名决定是否重绘（不再在主线程读文件）
    sig = (len(TASKS), sum(1 for v in TASKS.values() if v["state"] == "working"), REPLY[:40])
    if sig != _TASK_SIG[0]:
        _TASK_SIG[0] = sig
        DIRTY = True
    # 窗口「是否在桌面打开」状态一变就立刻重绘卡片（否则还停在旧缓存精灵上，出现明明开着却显示灰点“已收起”）
    _od = tuple((w["hwnd"], on_desk(w)) for w in WINS)
    if _od != _ON_DESK_SIG[0]:
        _ON_DESK_SIG[0] = _od
        DIRTY = True
    if now - _last_refresh >= 1.0:
        if GENIE or GENIE_HOLD or GENIE_FADE:
            # 飞行/落地淡出期间不枚举窗口（一次 5~10ms 会顶掉一帧）；结束后 0.15s 补刷
            _last_refresh = now - 0.85
        else:
            _last_refresh = now
            refresh_windows()
    sync_geo()
    # 钉子守护（每帧）：钉在九宫格里的窗口，只要不是用户从格子点开的（PIN_ALLOW），
    # 一旦自己露出来（SW_SHOWNOACTIVATE 不激活自弹 / 后台还原 / 新弹窗 / 点托盘或任务栏图标）→ 立刻静默收回格子，绝不跳到桌面上
    for _pw in WINS:
        if _pw["small"] and _pw["pinned"]:
            _ph = _pw["hwnd"]
            if now > PIN_ALLOW.get(_ph, 0.0) and user32.IsWindow(_ph) and user32.IsWindowVisible(_ph) and not user32.IsIconic(_ph):
                _stash_pinned_small(_ph)
    # 平铺态鼠标交互（点击放大 / 拖拽后保持位置尺寸）在主循环执行
    if _TILE_Q:
        _apply_tile_queue()
    # 平铺态关掉/最小化一个窗口：剩下的窗口原地不动（位置、大小一律不改，保持原来的排布，方便肌肉记忆）；
    # 新开的窗口也先不自动塞格子；需要重排时点「一键整理」（等大平铺）或「主工作区」（1 大 + 其余小）。
    if TILE_STATE == "tile":
        _TILE_REFLOW_AT[0] = 0.0
    # 平铺守护：平铺态下，谁的窗口自己最大化 / 放大越界盖住别人格子（Antigravity 这类 Electron 窗口
    # 被 resize 后常自己把最大化状态复原），就拉回它自己的格子。
    # 用户手动拖窗口 / 调大小（左键按着）时不干预；往小里缩也不干预，绝不跟用户手劲对着干。
    if TILE_STATE == "tile" and TILE_RECTS:
        try:
            _lbtn = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
        except Exception:
            _lbtn = False
        if _lbtn:
            # 用户正按着左键：一律不拉回。只有窗口矩形真的被拖动/缩放了（且不是被系统吸成最大化）才记为“用户在拖拽”，
            # 松手后由 _apply_tile_queue 把新位置写进 TILE_RECTS。单击（点按钮/文字/消息）不算拖拽——
            # 否则窗口自己响应单击变大/最大化（比如点到最大化按钮）会被当成用户摆位吸收进 TILE_RECTS，之后守护再也不管它。
            for _hv in list(TILE_RECTS.keys()):
                if _hv not in TILE_ORDER or not user32.IsWindow(_hv) or user32.IsIconic(_hv):
                    _TILE_DRAGGING.pop(_hv, None)
                    continue
                _rr0 = wt.RECT()
                if not user32.GetWindowRect(_hv, ctypes.byref(_rr0)):
                    continue
                _r0 = TILE_RECTS[_hv]
                if (not user32.IsZoomed(_hv)
                        and (abs(_rr0.left - _r0[0]) > 2 or abs(_rr0.top - _r0[1]) > 2
                             or abs((_rr0.right - _rr0.left) - _r0[2]) > 2 or abs((_rr0.bottom - _rr0.top) - _r0[3]) > 2)):
                    _TILE_DRAGGING[_hv] = now
        if not _lbtn:
            for _hv, _r in list(TILE_RECTS.items()):
                if _hv not in TILE_ORDER or not user32.IsWindow(_hv) or user32.IsIconic(_hv):
                    _TILE_DRAGGING.pop(_hv, None)
                    continue
                if user32.IsZoomed(_hv):
                    # 最大化是系统基础功能：点最大化按钮、Win+↑、拖到屏幕顶最大化都原生保留，绝不拉回格子。
                    # 注意不更新 TILE_RECTS（仍存它原来的平铺格子），这样点「还原」按钮 Windows 会自动落回原格。
                    _TILE_DRAGGING.pop(_hv, None)
                    continue
                _rr = wt.RECT()
                if not user32.GetWindowRect(_hv, ctypes.byref(_rr)):
                    continue
                _cl, _ct = _rr.left, _rr.top
                _cr, _cb = _rr.right, _rr.bottom
                # 用户刚拖过/缩放过这个窗口（松手了，但 UP 事件可能丢）：以他摆出来的位置尺寸为准，落账后不拉回格子
                if _hv in _TILE_DRAGGING:
                    _TILE_DRAGGING.pop(_hv, None)
                    if not user32.IsZoomed(_hv):
                        TILE_RECTS[_hv] = (_cl, _ct, _cr - _cl, _cb - _ct)
                        _TILE_USER_TS[_hv] = now
                        continue
                _overflow = (_cl < _r[0] - 10 or _ct < _r[1] - 10 or _cr > _r[0] + _r[2] + 10 or _cb > _r[1] + _r[3] + 10)
                if _overflow and now - _TILE_FIX_T.get(_hv, 0) > 0.5:
                    _TILE_FIX_T[_hv] = now
                    user32.SetWindowPos(_hv, 0, int(_r[0]), int(_r[1]), int(_r[2]), int(_r[3]), 0x0414)
                    DIRTY = True
    # 记录各窗口当前矩形，供最小化动画起点使用（钩子是异步的，届时窗口已到 -32000）
    for _w in WINS:
        _hv = _w["hwnd"]
        if _hv in RESTING or user32.IsIconic(_hv):
            continue
        _r = wt.RECT()
        user32.GetWindowRect(_hv, ctypes.byref(_r))
        if _r.right - _r.left > 100 and _r.bottom - _r.top > 80 and _r.left > -10000:
            NORMAL_RECT[_hv] = (_r.left, _r.top, _r.right - _r.left, _r.bottom - _r.top)
    # 最小化待处理 -> 启动 genie 飞入（多个一起收时排队：前一个飞完再飞下一个）
    if TILE_STATE == "tile" and MIN_PENDING:
        MIN_PENDING.clear()
    for hv, (rect, t0) in list(MIN_PENDING.items()):
        if user32.IsIconic(hv):
            if hv in CAPTURING and now - t0 < 0.22:
                continue          # 等抓图线程把窗口画面抓到再起飞（通常 20~40ms）
            if GENIE:
                if now - t0 > 6.0:
                    MIN_PENDING.pop(hv, None)   # 排队等太久（异常）就放弃动画
                continue
            MIN_PENDING.pop(hv, None)
            start_genie_in(hv, rect)
            DIRTY = True
        elif now - t0 > 0.6:
            MIN_PENDING.pop(hv, None)
    auto_main_step()
    # 鼠标
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    lx, ly = pt.x - GEO.win_x, pt.y - GEO.win_y
    # 拖拽卡片到九宫格托盘：以展开后的托盘矩形为投放区（进入即自动展开）
    in_drop = bool(DRAG and DRAG.get("moved") and DRAG.get("from") == "card" and
                   GEO.tray_x - 8 <= lx <= GEO.tray_x + TRAY_W + 8 and
                   GEO.tray_y_exp - 8 <= ly <= GEO.tray_y_exp + TRAY_H_EXP + 8)
    DROP_TRAY = in_drop
    # 卡片位置弹簧（kGlide 0.42s ζ0.86；循环分页时每张卡保留当前位置滑向新槽位）
    shown = disp_wins()
    for i, w in enumerate(shown):
        hv = w["hwnd"]
        tx, ty = card_target(i)
        if DRAG and DRAG.get("moved") and DRAG["w"]["hwnd"] == hv and DRAG.get("from") == "card":
            # 自由跟随光标（可拖离条带、拖进九宫格）
            tx = max(40.0, min(GEO.ow - 40.0, lx))
            ty = max(40.0, min(GEO.oh - 40.0, ly))
        ensure_pos(hv, tx, ty)
        p = POS[hv]
        nx, nvx = spring_to(p[0], p[2], tx, SPR_LAYOUT[0], SPR_LAYOUT[1], dt)
        ny, nvy = spring_to(p[1], p[3], ty, SPR_LAYOUT[0], SPR_LAYOUT[1], dt)
        if abs(nx - tx) > 0.25 or abs(ny - ty) > 0.25 or abs(nvx) > 0.5 or abs(nvy) > 0.5:
            anim = True
            ov_anim = True
        else:
            nx, ny, nvx, nvy = tx, ty, 0.0, 0.0
        p[0], p[1], p[2], p[3] = nx, ny, nvx, nvy
    # 命中 / 悬停
    hover_hw = None
    hover_menu = False
    over_tray = in_drop
    kind = None
    cell_hw = None
    cell_close_hw = None
    hover_pinall = False
    if SHOWN and 0 <= lx <= GEO.ow and 0 <= ly <= GEO.oh:
        kind, w, idx = hit(lx, ly, now)
        if kind in ("card", "close"):
            hover_hw = w["hwnd"]
        elif kind == "menu":
            hover_menu = True
        elif kind == "tray":
            over_tray = True
        elif kind == "traypinall":
            over_tray = True
            hover_pinall = True
        elif kind == "cell":
            over_tray = True
            cell_hw = w["hwnd"]
        elif kind == "cellclose":
            over_tray = True
            cell_hw = w["hwnd"]
            cell_close_hw = w["hwnd"]
        elif kind == "cellpin":
            over_tray = True
            cell_hw = w["hwnd"]
    if cell_hw != HOVER_CELL or cell_close_hw != HOVER_CELL_CLOSE or hover_pinall != HOVER_PINALL:
        HOVER_CELL = cell_hw
        HOVER_CELL_CLOSE = cell_close_hw
        HOVER_PINALL = hover_pinall
        DIRTY = True
    if DRAG:
        hover_hw = DRAG["w"]["hwnd"]
    HOVER_CLOSE = hover_hw if (hover_hw is not None and not DRAG and SHOWN and 0 <= lx <= GEO.ow and 0 <= ly <= GEO.oh and kind == "close") else None
    # 悬停 / 按下：Approach（20/s 进、11/s 出；按下 30/s）
    keys = set(list(HOVER.keys()) + [w["hwnd"] for w in WINS])
    press_hw = DRAG["w"]["hwnd"] if DRAG else None
    for k in keys:
        tgt = 1.0 if k == hover_hw else 0.0
        x = HOVER.get(k, 0.0)
        if abs(tgt - x) > 0.003:
            rate = 20.0 if tgt > x else 11.0
            x = x + (tgt - x) * (1 - math.exp(-rate * dt))
            if abs(tgt - x) < 0.004:
                x = tgt
            else:
                anim = True
                ov_anim = True
            HOVER[k] = x
        elif x != tgt:
            HOVER[k] = tgt
            anim = True
            ov_anim = True
        ptgt = 1.0 if k == press_hw else 0.0
        px_ = PRESS.get(k, 0.0)
        if abs(ptgt - px_) > 0.003:
            px_ = px_ + (ptgt - px_) * (1 - math.exp(-30.0 * dt))
            if abs(ptgt - px_) < 0.004:
                px_ = ptgt
            else:
                anim = True
                ov_anim = True
            PRESS[k] = px_
        elif px_ != ptgt:
            PRESS[k] = ptgt
            anim = True
            ov_anim = True
    # 托盘展开（悬停临时展开 / 点一下钉住固定展开 / 再点一下缩小；有成员在格子外时保持展开）
    if not over_tray:
        TRAY_HOVER_OFF = False
    ttgt = 1.0 if ((over_tray and not TRAY_HOVER_OFF) or tray_hold() or TRAY_PIN) else 0.0
    if abs(ttgt - TRAY_HOV) > 0.01:
        TRAY_HOV += (ttgt - TRAY_HOV) * (1 - math.exp(-16.0 * dt))
        anim = True
        ov_anim = True
    elif TRAY_HOV != ttgt:
        TRAY_HOV = ttgt
        anim = True
        ov_anim = True
    # 出现（0.30s 临界阻尼）/ 露出·收回
    for w in shown:
        if now - ENTER.get(w["hwnd"], now - 5) < 0.6:
            anim = True
            ov_anim = True
            break
    if SHOWN and REVEAL_START > 0:
        span = REVEAL_IN + (REVEAL_STAGGER * max(0, len(shown) - 1) if REVEAL_FROM < 0.01 else 0.0)
        if now - REVEAL_START < span + 0.02:
            anim = True
            ov_anim = True
        else:
            REVEAL_START = 0.0
            REVEAL_FROM = 0.0
    elif (not SHOWN) and REVEAL_START > 0:
        if now - REVEAL_START < REVEAL_OUT + 0.02:
            anim = True
            ov_anim = True
        else:
            REVEAL_START = 0.0
            REVEAL_FROM = 0.0
            if HIDDEN and DOCK:
                user32.ShowWindow(DOCK, 0)
    # 转圈（30fps 重绘就够顺，省一半重绘；步进 24°/帧 转速不变）
    if any(v["state"] == "working" for v in TASKS.values()) and any(is_wb(w) for w in shown):
        anim = True
        if (FRAME & 1) == 0:
            ov_anim = True
    # 主窗口飞行
    if ANIM:
        k = (now - ANIM["t0"]) / ANIM["dur"]
        f, t = ANIM["from"], ANIM["to"]
        if k >= 1:
            user32.SetWindowPos(ANIM["hwnd"], 0, t[0], t[1], t[2], t[3], 0x0004 | 0x0010)
            ANIM = None
        else:
            e = ease_out(k)
            user32.SetWindowPos(ANIM["hwnd"], 0, int(f[0] + (t[0] - f[0]) * e), int(f[1] + (t[1] - f[1]) * e),
                                int(f[2] + (t[2] - f[2]) * e), int(f[3] + (t[3] - f[3]) * e), 0x0004 | 0x0010)
        anim = True
    # genie
    prof_add("pre", _tpre)
    genie_anim = False
    if tick_genie(now):
        anim = True
        genie_anim = True
    if tick_genie_hold(now):
        anim = True
    # 还原落地后的“其余窗口挪回主区”：飞行层只剩停留/淡出，这时做 8ms 不心疼
    if RESTACK_PENDING and not GENIE and now - RESTACK_PENDING[5] >= 0.12:
        rx, ry, rw, rh, rhw, _rt = RESTACK_PENDING
        RESTACK_PENDING = None
        try:
            for o in WINS:
                if o["hwnd"] != rhw and not user32.IsIconic(o["hwnd"]):
                    user32.SetWindowPos(o["hwnd"], wt.HWND(1), rx, ry, rw, rh, 0x0010)
        except Exception:
            log_err()
    # 球
    bh = ball_hit(pt.x, pt.y) if BALLW else False
    if bh != BALL_STATE["hover"]:
        BALL_STATE["hover"] = bh
    btgt = 1.0 if bh else 0.0
    if abs(btgt - BALL_H) > 0.003:
        BALL_H = BALL_H + (btgt - BALL_H) * (1 - math.exp(-18.0 * dt))
        if abs(btgt - BALL_H) < 0.004:
            BALL_H = btgt
        anim = True
        if BALLW:
            show_ball(FRAME)
    elif DIRTY and BALLW:
        show_ball(FRAME)
    if BALLW and now - _BALL_TOP_T[0] > 0.35:
        _BALL_TOP_T[0] = now
        raise_ball()
    if anim:
        BUSY_UNTIL[0] = now + 0.2
    if HIDDEN and REVEAL_START == 0:
        return
    if genie_anim:
        # genie 飞行期间停靠栏画面冻结（DIRTY 保留不丢）：每帧预算全给飞行层；
        # 但起飞首帧先画一次（九宫格展开 / 卡片让位后的布局），否则飞行中会停在旧画面
        if _GENIE_WAS:
            ov_anim = False
        else:
            DIRTY = True
    if (ov_anim or DIRTY) and (not genie_anim or not _GENIE_WAS):
        DIRTY = False
        _t0 = time.perf_counter()
        img = render_overlay(now, hover_menu=hover_menu)
        prof_add("ov", _t0)
        _t0 = time.perf_counter()
        update_layered(DOCK, img, GEO.win_x, GEO.win_y)
        prof_add("ulw", _t0)
    _GENIE_WAS = genie_anim


def popup_menu(hwnd, sx, sy, w=None, sel=None):
    hm = user32.CreatePopupMenu()
    if sel:
        n = len(sel)
        user32.AppendMenuW(hm, 0, 101, "放大所选（%d 个）" % n)
        user32.AppendMenuW(hm, 0, 104, "调小到九宫格（%d 个）" % n)
        user32.AppendMenuW(hm, 0, 105, "取消选择")
        user32.AppendMenuW(hm, 0x800, 0, None)
    elif w:
        user32.AppendMenuW(hm, 0, 101, "移回大卡片" if w["small"] else "调小到九宫格")
        user32.AppendMenuW(hm, 0, 102, "取消固定" if w["pinned"] else "固定（图钉）")
        user32.AppendMenuW(hm, 0, 103, "关闭窗口")
        user32.AppendMenuW(hm, 0x800, 0, None)
    sub = user32.CreatePopupMenu()
    for i, (e, nm) in enumerate((("left", "靠左"), ("right", "靠右"), ("top", "靠上"), ("bottom", "靠下"))):
        user32.AppendMenuW(sub, 0x8 if EDGE == e else 0, 300 + i, nm)
    user32.AppendMenuW(hm, 0x10, sub, "停靠位置")
    user32.AppendMenuW(hm, 0, 201, "一键整理")
    user32.AppendMenuW(hm, 0, 204, "主工作区")
    user32.AppendMenuW(hm, 0, 205, "还原窗口" if TILE_STATE == "min" else "全部暂时收起")
    user32.AppendMenuW(hm, 0, 206, "使用说明（4 步新手引导）")
    user32.AppendMenuW(hm, 0, 202, "隐藏停靠栏" if not HIDDEN else "显示停靠栏")
    user32.AppendMenuW(hm, 0, 203, "退出")
    user32.SetForegroundWindow(hwnd)
    cmd = user32.TrackPopupMenu(hm, 0x0100 | 0x0002, int(sx), int(sy), 0, hwnd, None)
    user32.PostMessageW(hwnd, 0, 0, 0)
    user32.DestroyMenu(hm)
    if cmd == 101:
        if sel:
            batch_promote(sel, target_hwnd=(w["hwnd"] if w else None))
        elif w:
            toggle_small(w)
    elif cmd == 102 and w:
        toggle_pin(w)
    elif cmd == 103 and w:
        user32.PostMessageW(w["hwnd"], 0x0010, 0, 0)
    elif cmd == 104 and sel:
        batch_small(sel)
    elif cmd == 105:
        clear_select()
    elif cmd in (300, 301, 302, 303):
        set_edge(("left", "right", "top", "bottom")[cmd - 300])
    elif cmd == 201:
        arrange_all()
    elif cmd == 204:
        main_workspace()
    elif cmd == 205:
        if TILE_STATE == "min":
            tile_restore()
        else:
            tile_minimize()
    elif cmd == 206:
        show_help()
    elif cmd == 202:
        toggle_hidden()
    elif cmd == 203:
        user32.PostQuitMessage(0)


# ---------------- 窗口过程 ----------------
def close_window(w):
    """关掉窗口（WM_CLOSE，让应用自己正常退出；不是强杀）"""
    global CLOSE_HOLD
    hv = w["hwnd"]
    try:
        ok = False
        if user32.IsWindow(hv):
            ok = bool(user32.PostMessageW(hv, 0x0010, 0, 0))
        LAST_ACT["close"] = [hex(hv), ok, int(ctypes.GetLastError())]
        if hv == MAIN:
            # 用户从停靠栏 ✕ 关掉主窗口：只关这一个 —— 不自动把别的窗口顶到主区（可能还要连着点几个 ✕）
            CLOSE_HOLD = True
        if w["small"] and w["pinned"]:
            _pin_pid_forget(hv)
        RESTING.discard(hv)
        MIN_PENDING.pop(hv, None)
    except Exception:
        log_err()


def _in_tray_zone(x, y):
    """拖拽投放区：以展开后的九宫格矩形为准（拖近自动展开）"""
    g = GEO
    return (g.tray_x - 10 <= x <= g.tray_x + TRAY_W + 10 and
            g.tray_y_exp - 10 <= y <= g.tray_y_exp + TRAY_H_EXP + 10)


def dock_proc(hwnd, msg, wp, lp):
    global DRAG, DIRTY, RING_OFF, TRAY_HOV, TRAY_PIN, TRAY_HOVER_OFF, HIDDEN, REVEAL_FROM, REVEAL_START, SHOWN
    try:
        if msg == 0x8001:  # 二次启动（又点了一次快捷方式）：已有实例直接把停靠栏唤回，不重启进程、秒开
            try:
                now = time.time()
                if HIDDEN:
                    toggle_hidden()
                else:
                    REVEAL_FROM = cur_reveal(now)
                    REVEAL_START = now
                    SHOWN = True
                    refresh_windows()
                    user32.ShowWindow(hwnd, 4)
                    raise_ball()
                DIRTY = True
            except Exception:
                log_err()
            return 0
        if msg == 0x8002:  # 调试/自动化：1=写诊断 2=平铺 3=全部暂收 4=还原 5=一键整理
            try:
                if lp == 1:
                    refresh_windows()
                    _dbg_dump()
                elif lp == 2:
                    tile_layout()
                elif lp == 3:
                    tile_minimize()
                elif lp == 4:
                    tile_restore()
                elif lp == 5:
                    arrange_all()
                elif lp == 6:   # 仅调试测试用：模拟“人刚按过鼠标/键盘”
                    _HUMAN_INPUT[0] = time.time()
                elif lp == 7:   # 仅调试测试用：把指定 hwnd 从九宫格小窗放回桌面大卡片
                    _w = next((z for z in WINS if z["hwnd"] == int(wp)), None)
                    if _w is not None:
                        _w["small"] = False
                        _w["pinned"] = False
                        RESTING.discard(_w["hwnd"])
                        if user32.IsWindow(_w["hwnd"]) and user32.IsIconic(_w["hwnd"]):
                            user32.ShowWindow(_w["hwnd"], 9)
                        sync_geo()
                        DIRTY = True
                elif lp == 8:   # 仅调试测试用：「主工作区」
                    main_workspace()
                elif lp == 9:   # 仅调试测试用：wp 打包 (y<<32)|x，测试 _is_blank_point
                    _px = int(wp) & 0xFFFFFFFF
                    _py = (int(wp) >> 32) & 0xFFFFFFFF
                    _PROBE_BLANK[0] = _is_blank_point(user32.GetForegroundWindow(), _px, _py)
                    _dbg_dump()
                elif lp == 10:  # 仅调试测试用：打开「使用说明」
                    show_help()
                elif lp == 11:  # 仅调试测试用：关闭「使用说明」
                    close_help()
                elif lp == 12:  # 仅调试测试用：模拟首次启动（清掉已读标记并重开说明）
                    STATE.pop("help_seen", None)
                    close_help()
                    show_help()
                    STATE["help_seen"] = True
                    save_state()
            except Exception:
                log_err()
            return 0
        if msg == 0x020A:  # 滚轮（wParam 高字 = delta；循环分页）
            delta = ctypes.c_short((wp >> 16) & 0xFFFF).value
            steps = int(delta / 120)
            if steps:
                wheel_steps(steps)
            return 0
        if msg == 0x0201:  # LBUTTONDOWN
            x = lp & 0xFFFF
            y = (lp >> 16) & 0xFFFF
            if x > 32767:
                x -= 65536
            if y > 32767:
                y -= 65536
            now = time.time()
            kind, w, idx = hit(x, y, now)
            LAST_ACT.clear()
            LAST_ACT.update({"ev": "down", "kind": kind, "x": x, "y": y, "idx": idx, "t": now})
            if kind == "card" and w and _ctrl_down():
                # 按住 Ctrl 点卡片：多选/取消选中（不拖动、不放大、不收起）
                toggle_select(w)
                return 0
            if CARD_SEL:
                clear_select()      # 普通点击（非 Ctrl+卡片）→ 清空多选
            if kind == "tray":
                # 点九宫格空白处：固定展开（钉住）；再点一下取消固定并立刻缩小。鼠标悬停临时展开的效果保持不变
                TRAY_PIN = not TRAY_PIN
                if not TRAY_PIN:
                    TRAY_HOVER_OFF = True
                    TRAY_HOV = 0.0
                DIRTY = True
                return 0
            if kind == "traypinall":
                # 九宫格头部「全钉 / 全松」：点一下把九宫格里所有小窗口全钉住（锁死）；再点一下全部松开
                toggle_pin_all()
                return 0
            if kind == "menu":
                pt = wt.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                popup_menu(hwnd, pt.x, pt.y)
                return 0
            if kind == "card" and w:
                DRAG = {"w": w, "x": x, "y": y, "moved": False, "from": "card"}
                user32.SetCapture(hwnd)
                DIRTY = True
            elif kind == "close" and w:
                DRAG = {"w": w, "x": x, "y": y, "moved": False, "from": "close"}
                user32.SetCapture(hwnd)
            elif kind == "cell" and w:
                DRAG = {"w": w, "x": x, "y": y, "moved": False, "from": "cell"}
                user32.SetCapture(hwnd)
            elif kind == "cellclose" and w:
                DRAG = {"w": w, "x": x, "y": y, "moved": False, "from": "cellclose"}
                user32.SetCapture(hwnd)
            elif kind == "cellpin" and w:
                DRAG = {"w": w, "x": x, "y": y, "moved": False, "from": "cellpin"}
                user32.SetCapture(hwnd)
            return 0
        if msg == 0x0200 and DRAG:  # MOUSEMOVE
            x = lp & 0xFFFF
            y = (lp >> 16) & 0xFFFF
            if x > 32767:
                x -= 65536
            if y > 32767:
                y -= 65536
            if max(abs(x - DRAG["x"]), abs(y - DRAG["y"])) > 8:
                if not DRAG["moved"]:
                    DRAG["moved"] = True
                    DIRTY = True
            return 0
        if msg == 0x0202:  # LBUTTONUP
            x = lp & 0xFFFF
            y = (lp >> 16) & 0xFFFF
            if x > 32767:
                x -= 65536
            if y > 32767:
                y -= 65536
            if DRAG:
                d, DRAG = DRAG, None
                try:
                    user32.ReleaseCapture()
                except Exception:
                    pass
                now = time.time()
                src = d.get("from")
                w = d["w"]
                LAST_ACT.update({"ev": "up", "src": src, "moved": d["moved"], "x": x, "y": y, "t": now})
                if src in ("close", "cellclose"):
                    if not d["moved"]:
                        close_window(w)
                elif src == "cellpin":
                    if not d["moved"]:
                        toggle_pin(w)      # 点格子左上角的小钉子：钉住 / 取消钉住
                elif src == "cell":
                    gr = grid_rect(small_wins().index(w)) if w in small_wins() else None
                    cell_screen = (GEO.win_x + gr[0], GEO.win_y + gr[1], gr[2] - gr[0], gr[3] - gr[1]) if gr is not None else None
                    if d["moved"]:
                        if not _in_tray_zone(x, y):
                            # 从九宫格拖回条带 → 重新变成大卡片并提到主区（手动的才移出九宫格）
                            w["small"] = False
                            if w["pinned"]:
                                w["pinned"] = False
                                _pin_pid_forget(w["hwnd"])
                            RING_OFF = 0
                            sync_geo()
                            POS.pop(w["hwnd"], None)
                            if cell_screen is not None and w["hwnd"] in RESTING:
                                promote(w["hwnd"], restore_from=cell_screen)
                            else:
                                promote(w["hwnd"])
                        else:
                            # 在九宫格内拖动 → 换格子
                            target = None
                            for j in range(9):
                                r = grid_rect(j)
                                if r[0] - CELL_GAP / 2 <= x <= r[2] + CELL_GAP / 2 and r[1] - CELL_GAP / 2 <= y <= r[3] + CELL_GAP / 2:
                                    target = j
                                    break
                            sw = small_wins()
                            if target is not None and target < len(sw) and sw[target] is not w:
                                cur = sw.index(w)
                                sw.pop(cur)
                                sw.insert(target, w)
                                big = [z for z in WINS if not z["small"]]
                                WINS[:] = big + sw + [z for z in WINS if z["small"] and z not in sw]
                    else:
                        # 点一下格子：九宫格是“位置”，点开还原后仍然留在格子里（九宫格不收起），
                        # 再点一次（它是主窗口时）→ 收回格子待机；可见但不是主窗口 → 提到主区
                        hv_ = w["hwnd"]
                        if w["pinned"]:
                            PIN_ALLOW[hv_] = time.time() + 3600   # 用户点开的钉子窗口：允许显示，切走后再自动收回格子
                        if hv_ in RESTING:
                            if cell_screen is not None:
                                promote(hv_, restore_from=cell_screen)
                            else:
                                promote(hv_)
                        elif hv_ == MAIN and user32.IsWindowVisible(hv_):
                            minimize_window(w)
                        else:
                            promote(hv_)
                elif src == "card":
                    if d["moved"]:
                        if _in_tray_zone(x, y):
                            # 拖进九宫格 → 收为小卡片待机（移出侧栏 + 最小化飞进格子，窗口保持运行）
                            if not w["small"] and len(small_wins()) < 9:
                                w["small"] = True
                                _pin_pid_add(w)
                                RING_OFF = 0
                                sync_geo()
                                POS.pop(w["hwnd"], None)
                                TRAY_HOV = 1.0
                                DIRTY = True
                                if user32.IsWindow(w["hwnd"]) and not user32.IsIconic(w["hwnd"]):
                                    minimize_window(w)
                        else:
                            shown = disp_wins()
                            if w in shown:
                                cur = shown.index(w)
                                if GEO.orient == "v":
                                    target = int(round((y - GEO.start - CARD_H / 2.0) / GEO.pitch))
                                else:
                                    target = int(round((x - GEO.start - CARD_W / 2.0) / GEO.pitch))
                                target = max(0, min(len(shown) - 1, target))
                                if target != cur:
                                    shown.pop(cur)
                                    shown.insert(target, w)
                                    rest_big = [z for z in big_wins() if z not in shown]
                                    smalls = [z for z in WINS if z["small"]]
                                    WINS[:] = shown + rest_big + smalls
                                    WINS.sort(key=lambda z: 0 if z["pinned"] else 1)
                                    RING_OFF = 0
                    else:
                        kind, w2, idx = hit(x, y, now)
                        if kind == "close" and w2:
                            close_window(w2)
                        elif kind == "card" and w2:
                            if w2["hwnd"] in RESTING:
                                if not user32.IsIconic(w2["hwnd"]):
                                    # 屏外停靠态（WorkBuddy 两版被挪到 -32000 且没最小化）：抓不到 genie 精灵，直接摆回主区
                                    promote(w2["hwnd"], anim=False)
                                else:
                                    # 已收起：genie 从卡片飞出还原
                                    cx, cy, angle, k, op, rv = card_pose(idx, w2, now)
                                    sx_ = GEO.win_x + cx - CARD_W / 2.0
                                    sy_ = GEO.win_y + cy - CARD_H / 2.0
                                    promote(w2["hwnd"], restore_from=(sx_, sy_, CARD_W, CARD_H))
                            elif w2["hwnd"] == MAIN and TILE_STATE is None and user32.IsWindowVisible(w2["hwnd"]):
                                # 主窗口的卡片再点一下 → 缩回去（最小化，genie 吸入）；平铺态下点卡片=放大该窗口
                                minimize_window(w2)
                            else:
                                promote(w2["hwnd"])
                DIRTY = True
            return 0
        if msg == 0x0205:  # RBUTTONUP
            x = lp & 0xFFFF
            y = (lp >> 16) & 0xFFFF
            if x > 32767:
                x -= 65536
            if y > 32767:
                y -= 65536
            kind, w, idx = hit(x, y, time.time())
            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            sel = None
            if kind == "card" and w and w["hwnd"] in CARD_SEL:
                cand = _sel_wins()
                if len(cand) >= 2:
                    sel = cand      # 右键点在多选里的某张卡上 → 菜单作用于整组多选
            if sel is None:
                clear_select()
            popup_menu(hwnd, pt.x, pt.y, w, sel)
            return 0
        if msg == 0x0020:
            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            kind, w, idx = hit(pt.x - GEO.win_x, pt.y - GEO.win_y, time.time())
            user32.SetCursor(user32.LoadCursorW(0, 32649 if kind else 32512))
            return 1
        if msg == 0x0002:
            user32.PostQuitMessage(0)
            return 0
    except Exception:
        log_err()
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


# ---------------- 使用说明：交互式聚光灯引导（首次启动自动播一次，点一下框一块讲一句，共 4 步） ----------------
HELPW = None
_WNDPROC_HELP = None
_GUIDE = {"i": 0, "steps": []}     # 当前引导步骤索引与步骤列表


def _guide_steps():
    """4 步（少于 5 下点完）：① 卡片列 ② 九宫格托盘 ③ 悬浮球 ④ 主工作区（排布规则）。每步给出框选屏幕矩形与文案。"""
    g = GEO
    steps = []
    wx, wy = (g.win_x, g.win_y) if g is not None else (0, 0)
    # ① 卡片列：取前 2 张卡片的位置（没有卡片则用卡片条区域）
    try:
        m = min(2, max(1, len(disp_wins())))
        r0 = card_rect_local(0)
        r1 = card_rect_local(m - 1)
        x0 = wx + min(r0[0], r1[0]); y0 = wy + min(r0[1], r1[1])
        x1 = wx + max(r0[2], r1[2]); y1 = wy + max(r0[3], r1[3])
        hole = (x0, y0, x1 - x0, y1 - y0)
    except Exception:
        hole = (wx + 20, wy + 80, 200, 280)
    steps.append({
        "hole": hole,
        "title": "这是你的窗口卡片",
        "lines": ["点一下卡片 → 这个窗口放大；再点 → 收起来", "卡片上的关闭钮 = 关窗口；右键卡片有更多操作"],
    })
    # ② 九宫格托盘
    try:
        tr = tray_rect()
        th = tr[3] - tr[1]
        if th < 44:
            th = 148   # 收起状态也给展开后的大小示意
        hole2 = (wx + tr[0], wy + (g.tray_y_exp if g and g.tray_y_exp < tr[1] else tr[1]) - (0 if th == (tr[3] - tr[1]) else 60), tr[2] - tr[0], th)
        # 直接用展开态位置框（与点开时看到的一致）
        ty = wy + (g.tray_y_exp if (g and g.tray_y_exp > 0) else tr[1])
        hole2 = (wx + tr[0], ty, tr[2] - tr[0], 148)
    except Exception:
        hole2 = (wx + 30, wy + 700, 180, 140)
    steps.append({
        "hole": hole2,
        "title": "九宫格：不常用的窗口先收这里",
        "lines": ["把卡片拖进来，或者右键卡片「调小到九宫格」", "点格子里的图标，就把这个窗口叫回桌面"],
    })
    # ③ 悬浮球（按真实窗口位置框）
    hole3 = (BALL_X, BALL_Y, BALL, BALL)
    try:
        rr = wt.RECT()
        if BALLW and user32.GetWindowRect(BALLW, ctypes.byref(rr)) and rr.right - rr.left > 40:
            hole3 = (rr.left + 6, rr.top + 6, rr.right - rr.left - 12, rr.bottom - rr.top - 12)
    except Exception:
        pass
    steps.append({
        "hole": hole3,
        "title": "悬浮球：一键收拾桌面",
        "lines": ["左键第 1 下：全部收起露出桌面", "左键第 2 下：放回来，并保持刚才的大/小排布", "右键：打开菜单（一键整理 / 主工作区都在这）"],
    })
    # ④ 主工作区（大窗口所在的屏幕区域）
    mr = g.main_rect if g is not None else (8, 6, 1624, 1028)
    steps.append({
        "hole": mr,
        "title": "窗口排布：就记这两个 + 一个手势",
        "lines": ["右键「一键整理」= 全部窗口等大平铺（按开着的数量）",
                  "右键「主工作区」= 恢复上次的大窗 + 其余小窗",
                  "平铺中双击窗口空白处 = 它变大、其他变右边小窗（单击不放大）"],
    })
    return steps


def render_guide_frame(i):
    """画第 i 步的全屏图层：其余地方压暗、当前区域挖空发亮，旁边挂气泡卡片。返回 (RGBA 图, x, y)"""
    S = 2
    wa = workarea()
    scr_w = int(user32.GetSystemMetrics(0)); scr_h = int(user32.GetSystemMetrics(1))
    ox, oy = 0, 0
    W, H = scr_w, scr_h
    steps = _GUIDE["steps"]
    st = steps[max(0, min(len(steps) - 1, i))]
    hx, hy, hw, hh = st["hole"]
    M = 8      # 洞比目标四周多一圈呼吸空间

    # 1) 压暗遮罩（L 模式单独画洞，挖空干净）
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rectangle([0, 0, W, H], fill=132)
    hole_box = [hx - M, hy - M, hx + hw + M, hy + hh + M]
    # 洞圆角：画圆角矩形填 0
    ImageDraw.Draw(mask).rounded_rectangle(hole_box, radius=14, fill=0)
    img = Image.new("RGBA", (W, H), (12, 16, 26, 255))
    img.putalpha(mask)
    d = ImageDraw.Draw(img)
    # 洞的描边（亮蓝边框，画两层出光晕）
    for k, col in ((6, (47, 111, 237, 70)), (3, (47, 111, 237, 255))):
        d.rounded_rectangle([hole_box[0] - k, hole_box[1] - k, hole_box[2] + k, hole_box[3] + k],
                            radius=14 + k, outline=col, width=2 * (k // 2 or 1) + 1)
    d.rounded_rectangle(hole_box, radius=14, outline=(47, 111, 237, 255), width=3)

    # 2) 气泡卡片
    lines = st["lines"]
    CW = 560
    CH = 56 + 36 + len(lines) * 30 + 58
    # 位置：优先放在洞的左侧（屏幕左边），放不下就放右侧，再不行放洞的下方/上方
    bx = hole_box[0] - 26 - CW
    if bx < 24:
        bx = hole_box[2] + 26
    if bx + CW > W - 24:
        bx = max(24, min(W - CW - 24, (hx + hw // 2) - CW // 2))
    by = max(24, min(H - CH - 24, hole_box[1] + 20))
    # 若竖直方向重叠到洞且左右也在洞内，再微调（对第 4 步大洞，放在主区中上部居中）
    if hole_box[0] < bx < hole_box[2] or (bx < hole_box[2] and bx + CW > hole_box[0]):
        by = min(max(24, hole_box[1] + 60), H - CH - 24)

    # 在独立小画布上画气泡再贴上去（避免在大图上做复杂 alpha 运算）
    pad = 14
    bub = Image.new("RGBA", ((CW + pad * 2), (CH + pad * 2)), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bub)
    for k in range(8, 0, -1):
        bd.rounded_rectangle([pad - k, pad - k + 3, pad + CW + k, pad + CH + k + 3], radius=18 + k, fill=(10, 14, 22, 14))
    bd.rounded_rectangle([pad, pad, pad + CW, pad + CH], radius=18, fill=(255, 255, 255, 255), outline=(226, 230, 238, 255))

    def btx(x, y, s, size, color, bold=False):
        bd.text(((pad + x), (pad + y)), s, font=font(size, bold), fill=color)

    # 左上角序号圆
    bd.ellipse([pad + 22, pad + 20, pad + 52, pad + 50], fill=(47, 111, 237, 255))
    btx(32, 22, str(i + 1), 17, (255, 255, 255), True)
    btx(64, 22, st["title"], 21, (24, 28, 38), True)
    yy = 74
    for ln in lines:
        btx(28, yy, ln, 17, (70, 76, 90))
        yy += 30
    # 底部进度点 + 提示
    for k in range(len(steps)):
        cx = pad + 28 + k * 18
        col = (47, 111, 237, 255) if k == i else (214, 218, 228, 255)
        bd.ellipse([cx, pad + CH - 33, cx + 10, pad + CH - 23], fill=col)
    hint = "点击任意处继续" if i < len(steps) - 1 else "点击任意处开始使用"
    htxt = "%s（%d/%d）" % (hint, i + 1, len(steps))
    hf = font(15, False)
    hb = bd.textbbox((0, 0), htxt, font=hf)
    bd.text((pad + CW - 24 - (hb[2] - hb[0]), pad + CH - 41), htxt, font=hf, fill=(120, 126, 140))
    img.alpha_composite(bub, (int(bx - pad), int(by - pad)))
    return img, ox, oy


def guide_render_current():
    global HELPW
    if not HELPW:
        return
    steps = _GUIDE["steps"]
    img, x, y = render_guide_frame(_GUIDE["i"])
    update_layered(HELPW, img, x, y)
    # 每次换步把当前步重新置前（避免被用户中途点到别的窗口盖住）
    user32.ShowWindow(HELPW, 4)
    user32.SetWindowPos(HELPW, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


def guide_next():
    """下一步（或结束）"""
    global HELPW
    _GUIDE["i"] += 1
    if _GUIDE["i"] >= len(_GUIDE["steps"]):
        close_help()
        return
    guide_render_current()


def help_proc(hwnd, msg, wp, lp):
    try:
        if msg == 0x0201:      # 左键任意处：下一步
            guide_next()
            return 0
        if msg == 0x0205 or msg == 0x0204:   # 右键（松开/按下都跳过）
            close_help()
            return 0
        if msg == 0x0100 and wp in (0x1B, 0x0D):   # Esc 跳过 / Enter 下一步
            if wp == 0x1B:
                close_help()
            else:
                guide_next()
            return 0
        if msg == 0x0010:
            close_help()
            return 0
        if msg == 0x0002:      # WM_DESTROY
            HELPW = None
            return 0
    except Exception:
        log_err()
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


def show_help():
    """开始交互式引导（已在播放则从头开始）；打开过就不再在下次启动自动弹"""
    global HELPW, _WNDPROC_HELP
    try:
        if not STATE.get("help_seen"):
            STATE["help_seen"] = True
            save_state()
    except Exception:
        pass
    close_help()
    try:
        if GEO is None:
            sync_geo(force=True)
    except Exception:
        pass
    _GUIDE["steps"] = _guide_steps()
    _GUIDE["i"] = 0
    steps = _GUIDE["steps"]
    img, x, y = render_guide_frame(0)
    w, h = img.size
    if _WNDPROC_HELP is None:
        _WNDPROC_HELP = WNDPROC(help_proc)
        reg_class("AtriumHelpWin", _WNDPROC_HELP)
    hinst = kernel32.GetModuleHandleW(None)
    # WS_EX_LAYERED | WS_EX_TOPMOST（不要 NOACTIVATE：要收键盘 Esc）
    HELPW = user32.CreateWindowExW(0x00080008, "AtriumHelpWin", "SideDock 使用说明", 0x80000000,
                                   x, y, w, h, 0, 0, hinst, 0)
    if not HELPW:
        return False
    update_layered(HELPW, img, x, y)
    user32.ShowWindow(HELPW, 4)
    user32.SetWindowPos(HELPW, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002)
    try:
        user32.SetForegroundWindow(HELPW)
    except Exception:
        pass
    return True


def close_help():
    global HELPW
    if HELPW and user32.IsWindow(HELPW):
        user32.DestroyWindow(HELPW)
    HELPW = None


def ball_proc(hwnd, msg, wp, lp):
    global BALL_X, BALL_Y, DIRTY
    try:
        if msg == 0x0201:
            BALL_STATE["down"] = (BALL_X, BALL_Y, wt.POINT())
            user32.GetCursorPos(ctypes.byref(BALL_STATE["down"][2]))
            BALL_STATE["moved"] = False
            user32.SetCapture(hwnd)
            return 0
        if msg == 0x0200 and BALL_STATE["down"]:
            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            ox, oy, start = BALL_STATE["down"]
            dx, dy = pt.x - start.x, pt.y - start.y
            if abs(dx) + abs(dy) > 5:
                BALL_STATE["moved"] = True
            if BALL_STATE["moved"]:
                BALL_X, BALL_Y = ox + dx, oy + dy
                show_ball(FRAME)
            return 0
        if msg == 0x0202:
            d, BALL_STATE["down"] = BALL_STATE["down"], None
            user32.ReleaseCapture()
            if d:
                if BALL_STATE["moved"]:
                    STATE["ball_x"], STATE["ball_y"] = BALL_X, BALL_Y
                    save_state()
                else:
                    ball_cycle()
            DIRTY = True
            return 0
        if msg == 0x0205:
            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            hm = user32.CreatePopupMenu()
            user32.AppendMenuW(hm, 0, 201, "一键整理窗口")
            user32.AppendMenuW(hm, 0, 204, "主工作区")
            user32.AppendMenuW(hm, 0, 205, "还原窗口" if TILE_STATE == "min" else "全部暂时收起")
            user32.AppendMenuW(hm, 0, 206, "使用说明（4 步新手引导）")
            user32.AppendMenuW(hm, 0, 202, "隐藏停靠栏" if not HIDDEN else "显示停靠栏")
            user32.AppendMenuW(hm, 0x800, 0, None)
            user32.AppendMenuW(hm, 0, 203, "退出")
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(hm, 0x0100 | 0x0002, pt.x, pt.y, 0, hwnd, None)
            user32.PostMessageW(hwnd, 0, 0, 0)
            user32.DestroyMenu(hm)
            if cmd == 201:
                arrange_all()
            elif cmd == 204:
                main_workspace()
            elif cmd == 205:
                if TILE_STATE == "min":
                    tile_restore()
                else:
                    tile_minimize()
            elif cmd == 206:
                show_help()
            elif cmd == 202:
                toggle_hidden()
            elif cmd == 203:
                user32.PostQuitMessage(0)
            return 0
        if msg == 0x0020:
            user32.SetCursor(user32.LoadCursorW(0, 32649))
            return 1
        if msg == 0x0002:
            user32.PostQuitMessage(0)
            return 0
    except Exception:
        log_err()
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


def genie_proc(hwnd, msg, wp, lp):
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


_WNDPROC_REF = None
_WNDPROC_BALL = None
_WNDPROC_GEN = None
_HOOK_REF = None
_HOOK_MIN = None


def _cursor_in_window(hwnd):
    """光标是否落在该窗口矩形内（= 用户点的它）"""
    try:
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        r = wt.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return False
        return r.left <= pt.x < r.right and r.top <= pt.y < r.bottom
    except Exception:
        return False


def _prev_taskbar(prev):
    """上一个前台窗口是不是任务栏"""
    try:
        return bool(prev) and _win_class(prev) in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
    except Exception:
        return False


def _cursor_on_taskbar():
    """光标是否在任务栏上（点击任务栏图标 → 走系统原生，不触发我们的动效/主窗口切换）"""
    try:
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        wa = workarea()
        if pt.x < wa.left or pt.x >= wa.right or pt.y < wa.top or pt.y >= wa.bottom:
            return True
        h = user32.WindowFromPoint(pt)
        if h:
            root = user32.GetAncestor(h, 2)
            if _win_class(root) in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                return True
    except Exception:
        pass
    return False


def _win_class(hwnd):
    c = ctypes.create_unicode_buffer(64)
    try:
        user32.GetClassNameW(hwnd, c, 64)
    except Exception:
        return ""
    return c.value


def _idle_ms():
    """距上一次键鼠输入过了多少毫秒（人没动键鼠时 >1000）"""
    try:
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("dwTime", wt.DWORD)]
        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(li)
        if not user32.GetLastInputInfo(ctypes.byref(li)):
            return 0
        return (kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF
    except Exception:
        return 0


def _is_ai_page(hwnd):
    """AI 打开的“页面”类窗口：资源管理器文件夹 / 浏览器窗口"""
    try:
        cls = _win_class(hwnd)
        if cls in ("CabinetWClass", "ExploreWClass"):
            return exe_of(hwnd) == "explorer.exe"
        if cls in ("Chrome_WidgetWin_1", "MozillaWindowClass"):
            return exe_of(hwnd) in ("chrome.exe", "msedge.exe", "firefox.exe")
    except Exception:
        pass
    return False


def _is_ai_folder(hwnd, prev_fg):
    """区分「你亲手点开的」和「AI 自己后台打开的」：
    唯一信号：**这个窗口冒出来之前 6 秒内，你有没有真的按过鼠标键或键盘键**（由低层钩子直接记录硬件事件，
    忽略 LLMHF_INJECTED 软件模拟输入；不依赖 GetLastInputInfo——实测启动 Chrome 会把那个系统计时清零）。
      · 6 秒内你刚点过/敲过 → 你打开的（在 WorkBuddy 里点路径也算）→ 普通窗口留在桌面；
      · 6 秒内你一下都没按，它自己冒出来抢前台 → AI 后台开的 → 收进九宫格，不打扰你。
    为什么不再看“前一个前台窗口是不是 AI”：你在 WorkBuddy 里点文件夹路径时，前一个前台窗口当然也是 AI。"""
    if not AUTO_STASH_AI_PAGE or time.time() - START_T < 5.0:
        return False
    try:
        if hwnd in RESTING:
            return False
        if any(w["hwnd"] == hwnd for w in WINS) and time.time() - ENTER.get(hwnd, 0.0) > 8.0:
            return False   # 已经在系统里超过 8 秒的老窗口不算“刚冒出来”（冷启动 Chrome 可能要 2~5 秒才抢前台）
        if not _is_ai_page(hwnd):
            return False
        age = _human_idle_s()
        _AI_TRACE.append((round(time.time(), 2), hwnd, "phys_idle_s", round(age, 2), "stash" if age > HUMAN_OPEN_IDLE_S else "keep"))
        return age > HUMAN_OPEN_IDLE_S
    except Exception:
        return False


def _pid_of(hwnd):
    try:
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


_K32 = None


def _pid_alive(pid):
    global _K32
    try:
        if not pid:
            return False
        if _K32 is None:
            _K32 = ctypes.WinDLL("kernel32", use_last_error=True)
            _K32.OpenProcess.restype = wt.HANDLE
            _K32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
            _K32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
            _K32.CloseHandle.argtypes = [wt.HANDLE]
        h = _K32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        code = wt.DWORD(0)
        _K32.GetExitCodeProcess(h, ctypes.byref(code))
        _K32.CloseHandle(h)
        return code.value == 259
    except Exception:
        return True


def _pins_save():
    """把钉在九宫格里的应用进程写进 state.json（停靠栏重启后钉子还在）"""
    try:
        STATE["pin_pids"] = sorted([list(p) for p in PIN_SMALL_PIDS])
        STATE["pin_exes"] = sorted(PIN_EXES)
        save_state()
    except Exception:
        pass


def _pin_pid_add(w):
    """记住“钉在九宫格”的窗口所属应用：该应用之后自己再弹出新窗口（哪怕重启换了 pid）也直接收回格子。
    浏览器除外（Chrome/Edge/Firefox 一个进程/应用开一堆窗口，按 exe 记会把用户新开的浏览器窗口也收走）→ 只按 pid 记。"""
    try:
        if w["small"] and w["pinned"] and w["exe"] != "explorer.exe":
            exe = w["exe"].lower()
            if exe not in ("chrome.exe", "msedge.exe", "firefox.exe"):
                PIN_EXES.add(exe)
            pid = _pid_of(w["hwnd"])
            if pid:
                PIN_SMALL_PIDS.add((pid, w["exe"]))
            _pins_save()
    except Exception:
        pass


def _pin_pid_forget(hv):
    """窗口移出九宫格 / 取消固定 / 被关掉：不再按进程/应用自动收回"""
    try:
        pid = _pid_of(hv)
        exe = next((z["exe"] for z in WINS if z["hwnd"] == hv), None)
        hit = False
        if pid:
            for pe in list(PIN_SMALL_PIDS):
                if pe[0] == pid:
                    PIN_SMALL_PIDS.discard(pe)
                    hit = True
        if exe:
            e = exe.lower()
            if e in PIN_EXES:
                PIN_EXES.discard(e)
                hit = True
            for pe in list(PIN_SMALL_PIDS):
                if str(pe[1]).lower() == e:
                    PIN_SMALL_PIDS.discard(pe)
                    hit = True
        if hit:
            _pins_save()
    except Exception:
        pass


def _pin_pids_prune():
    """进程没了：只清 pid 条目；按应用的钉子（PIN_EXES）保留，重启后同应用新进程照样钉住"""
    hit = False
    for pe in list(PIN_SMALL_PIDS):
        if not _pid_alive(pe[0]):
            PIN_SMALL_PIDS.discard(pe)
            hit = True
    if hit:
        _pins_save()


def _stash_pinned_small(hwnd, clear_main=True):
    """钉在九宫格里的窗口：静默收回格子待机（不播 genie、不抢前台、不占桌面）"""
    global SUPPRESS, DIRTY, BULK_MIN_UNTIL, MAIN
    try:
        if not hwnd or not user32.IsWindow(hwnd):
            return
        now = time.time()
        SUPPRESS = max(SUPPRESS, now + 0.8)
        BULK_MIN_UNTIL = max(BULK_MIN_UNTIL, now + 0.9)
        RESTING.add(hwnd)
        MIN_PENDING.pop(hwnd, None)
        PIN_ALLOW.pop(hwnd, None)
        if not user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 6)
        if clear_main and MAIN == hwnd:
            MAIN = None
        DIRTY = True
    except Exception:
        log_err()


def _stash_ai_folder(hwnd):
    """AI 打开的文件夹 / 浏览器页面：不进侧栏卡片、不占主区、不抢前台，静默收进九宫格格子待机（AI 仍可正常使用，点格子可打开）"""
    global SUPPRESS, DIRTY, BULK_MIN_UNTIL, RING_OFF
    try:
        now = time.time()
        SUPPRESS = now + 0.8
        BULK_MIN_UNTIL = now + 0.9
        RESTING.add(hwnd)
        MIN_PENDING.pop(hwnd, None)
        if user32.IsWindow(hwnd) and not user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 6)
        refresh_windows()
        w = next((z for z in WINS if z["hwnd"] == hwnd), None)
        if w is not None and not w["small"]:
            w["small"] = True
            POS.pop(hwnd, None)
            RING_OFF = 0
            sync_geo()
        DIRTY = True
    except Exception:
        log_err()


def on_foreground(hook, event, hwnd, idobj, idchild, thread, t):
    global SUPPRESS, LAST_FG
    try:
        if not hwnd or hwnd == DOCK or hwnd == BALLW or hwnd == GENW or (HELPW and hwnd == HELPW):
            return
        cls = _win_class(hwnd)
        if cls.startswith("Atrium"):
            return       # 停靠栏自家窗口（含「使用说明」引导遮罩）：不当普通前台窗口处理
        if cls in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            LAST_FG = hwnd
            return
        prev = LAST_FG
        LAST_FG = hwnd
        now = time.time()
        from_tb = _prev_taskbar(prev) or _cursor_on_taskbar()
        # AI 自己打开的文件夹窗口：不进主区、不抢前台，静默收进九宫格（人刚动手点开的不算，见 _is_ai_folder）
        # 刚收起 2.5 秒内 Explorer 初始化完常会再激活它一次 → 再收一次；但用户刚点击过（键鼠有动作）就不再收，放它出来
        if _is_ai_page(hwnd):
            _AI_TRACE.append((round(time.time(), 2), hwnd, "fg_event", "from_tb=%s" % from_tb, "idle=%s" % _idle_ms()))
        if not from_tb:
            if hwnd in AI_FOLDER:
                if now - AI_FOLDER[hwnd] < 2.5 and _human_idle_s() > HUMAN_OPEN_IDLE_S:
                    AI_FOLDER[hwnd] = now
                    _stash_ai_folder(hwnd)
                    return
                AI_FOLDER.pop(hwnd, None)
            elif _is_ai_folder(hwnd, prev):
                AI_FOLDER[hwnd] = now
                _stash_ai_folder(hwnd)
                return
        # 钉在九宫格里的窗口（小钉子）：
        #  ① 别的窗口切到前台 → 还露在外面的钉子窗口静默收回格子（老老实实待在格子里，不来回串）
        #  ② 钉子窗口自己弹出到前台（不是用户点开的）→ 立刻静默收回，不抢主区
        try:
            for _pw in WINS:
                _ph = _pw["hwnd"]
                if (_ph != hwnd and _pw["small"] and _pw["pinned"] and _ph not in RESTING
                        and not user32.IsIconic(_ph) and user32.IsWindowVisible(_ph)):
                    _stash_pinned_small(_ph)
            # 钉子窗口自己弹到前台（不管是它自己还原、还是点托盘/任务栏图标）：立刻静默收回格子，绝不跳出来；
            # 要用它就从九宫格点它那一格（点格子会记 PIN_ALLOW 放行，切走后自动收回）
            _w0 = next((z for z in WINS if z["hwnd"] == hwnd), None)
            if (_w0 is not None and _w0["small"] and _w0["pinned"] and hwnd not in RESTING
                    and not user32.IsIconic(hwnd) and now > PIN_ALLOW.get(hwnd, 0.0)):
                _stash_pinned_small(hwnd)
                return
        except Exception:
            pass
        # 点击任务栏图标切窗口/还原：完全走系统原生（不放大、不挪窗、不抢焦点、不动叠放顺序、不带动效）
        if from_tb:
            return
        if now < SUPPRESS:
            return
        if TILE_STATE is not None:
            # 平铺态下放大不再由“前台切换/是不是 AI”触发：统一由鼠标点击位置决定
            # （点输入区→不放大好打字；点窗口其它位置→放大；见 ll_mouse / _apply_tile_queue）。
            # 这样 Alt+Tab、程序自激活也不会把平铺搞乱。
            return
        if hwnd == MAIN:
            return
        if is_ai(hwnd) and MAIN and user32.IsWindow(MAIN) and not is_ai(MAIN):
            SUPPRESS = time.time() + 0.6
            user32.SetWindowPos(hwnd, wt.HWND(1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
            user32.SetWindowPos(MAIN, 0, 0, 0, 0, 0, 0x0001 | 0x0002)
            user32.SetForegroundWindow(MAIN)
            return
        # 普通窗口被用户切到前台（Alt+Tab/点击窗口）→ 主窗口随当前应用切换
        if hwnd not in RESTING and not is_ai(hwnd) and not user32.IsIconic(hwnd) and user32.IsWindowVisible(hwnd):
            w = next((z for z in WINS if z["hwnd"] == hwnd), None)
            if w is not None and MAIN != hwnd:
                promote(hwnd, anim=False)
    except Exception:
        pass


def on_minimize(hook, event, hwnd, idobj, idchild, thread, t):
    global AUTO_MAIN_HOLD
    try:
        if not hwnd or hwnd == DOCK or hwnd == BALLW or hwnd == GENW or (HELPW and hwnd == HELPW):
            return
        if event == 0x0016:  # MINIMIZESTART（异步入队，处理时窗口可能已缩到 -32000）
            if any(w["hwnd"] == hwnd for w in WINS):
                if TILE_STATE == "tile":
                    # 平铺/聚焦态下点窗口最小化按钮 / Win+M / 任务栏：一律走系统原生最小化（缩到任务栏），
                    # 不吸进卡片、不播 genie、不改 small、不动其余窗口的位置。想还原从任务栏点回来自动落回原格。
                    MIN_PENDING.pop(hwnd, None)
                    return
                if time.time() < BULK_MIN_UNTIL:
                    # 批量暂收（悬浮球收起全部）：直接收起，不播 genie 动画、不抓图
                    RESTING.add(hwnd)
                    MIN_PENDING.pop(hwnd, None)
                    return
                if _cursor_on_taskbar():
                    # 点任务栏图标最小化：走系统原生（不播 genie、不抓图）；主窗口被任务栏收起时舞台不自动换人
                    RESTING.add(hwnd)
                    MIN_PENDING.pop(hwnd, None)
                    if hwnd == MAIN:
                        AUTO_MAIN_HOLD = True
                    return
                r = wt.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                rect = None
                if r.right - r.left > 100 and r.bottom - r.top > 80 and r.left > -10000:
                    rect = (r.left, r.top, r.right - r.left, r.bottom - r.top)
                if rect is None:
                    rect = NORMAL_RECT.get(hwnd)
                if rect:
                    NORMAL_RECT[hwnd] = rect
                    RESTING.add(hwnd)
                    MIN_PENDING[hwnd] = (rect, time.time())
                    capture_async(hwnd)
        elif event == 0x0017:  # MINIMIZEEND
            # 注意：最小化动画结束时也会触发 MINIMIZEEND（此时仍 IsIconic）；只有真的还原了才移出 RESTING
            if hwnd in RESTING and not user32.IsIconic(hwnd):
                RESTING.discard(hwnd)
                MIN_PENDING.pop(hwnd, None)
                AUTO_MAIN_HOLD = False
                request_redraw()
    except Exception:
        log_err()


def reg_class(name, proc):
    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.lpfnWndProc = proc
    wc.hInstance = hinst
    wc.lpszClassName = name
    wc.hCursor = user32.LoadCursorW(0, 32512)
    user32.RegisterClassW(ctypes.byref(wc))
    return hinst


_HOOK_LL = None
_LLHOOK = None
_KBHOOK = None
_HOOK_KB = None


INPUT_CLS_HINTS = ("edit", "richedit", "scintilla", "omnibox", "textarea", "inputbox", "searchbox", "consolewindow")


def _is_input_point(hwnd, x, y):
    """(x,y) 这个点是不是“点下去不该放大窗口”：
    ① 光标下的 Win32 控件（含父链 3 层）类名像输入框（Edit / RichEdit / Scintilla / 地址栏等）→ 不放大；
    ② AI 对话窗口（WorkBuddy / Antigravity 等 Electron 应用）：内部是整块渲染画布，Win32 看不到里面的
       消息区、模型切换、发送键、按钮……这些全是操作界面，所以**整个内容区点哪都不放大**
       （多窗口平铺时可以在几个对话窗口之间来回点，不会点一下就变单窗口）；
       只有点**顶部标题栏一条**（高 36px，右上角按钮区除外）才放大该窗口。
    其它普通窗口（浏览器、文件夹等）：除输入框外，点哪放大哪。"""
    try:
        pt = wt.POINT(int(x), int(y))
        h = user32.WindowFromPoint(pt)
        cur = h
        for _ in range(3):
            if not cur:
                break
            cls = _win_class(cur).lower()
            if any(k in cls for k in INPUT_CLS_HINTS):
                return True
            nxt = user32.GetParent(cur) if hasattr(cur, "GetParent") else 0
            if not nxt or nxt == cur:
                break
            cur = nxt
    except Exception:
        pass
    try:
        if is_ai(hwnd):
            r = wt.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                # 只有点顶部标题栏（36px 高）才算“想放大”；内容区随便点（消息/模型/发送键…）一律不放大
                return y > r.top + 36
    except Exception:
        pass
    return False


# ---------------- 平铺态「双击空白处放大」：判断双击点落在具体控件还是空白背景上 ----------------
# 用 Windows 无障碍接口做命中测试（只在双击那一刻调用一次，约 10~40ms，在主循环里跑，不占鼠标钩子）：
#   · UIA（UI Automation）：WorkBuddy / Chrome / 资源管理器等读得准（文字/按钮/输入框/链接/列表项/图片…）；
#   · MSAA 兜底：反重力这类 UIA 只给空壳 Document 的窗口，改用 AccessibleObjectFromPoint 看角色。
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]
    def __init__(self, d1, d2, d3, d4):
        super().__init__(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))


class _VAR(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("val", ctypes.c_longlong), ("val2", ctypes.c_longlong)]


_UIA = [None]
_UIA_TRIED = [False]
# UIA 控件类型：这些算“具体内容/可操作控件”（双击不放大）；Document/Pane/Group/Window/TitleBar 等容器算空白（双击放大）
_UIA_CONTENT_TYPES = set([50000, 50001, 50002, 50003, 50004, 50005, 50006, 50007, 50008, 50009, 50010, 50011, 50012, 50013,
                          50014, 50015, 50016, 50017, 50018, 50019, 50020, 50021, 50022, 50023, 50024, 50025, 50029, 50031,
                          50034, 50035, 50036, 50038, 50039, 50040])
# MSAA 角色（oleacc.h）：这些算“具体控件/文字/按钮/列表项”（双击不放大）；GROUPING/PANE/CLIENT/DOCUMENT 等算空白（双击放大）
_MSAA_CONTENT_ROLES = set([0x0c, 0x18, 0x1d, 0x1e, 0x22, 0x24, 0x25, 0x28, 0x29, 0x2a, 0x2b, 0x2c, 0x2d, 0x2e, 0x2f,
                           0x30, 0x32, 0x33, 0x34, 0x38, 0x39, 0x3a, 0x3e, 0x3f, 0x40])


def _vcall(ptr, idx, restype, argtypes):
    vt = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0]
    fn = ctypes.cast(vt, ctypes.POINTER(ctypes.c_void_p))[idx]
    return ctypes.CFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(fn)


def _uia_hit(x, y):
    """UIA 命中测试：返回 (控件类型ID 或 None, 控件名)。"""
    try:
        if not _UIA_TRIED[0]:
            _UIA_TRIED[0] = True
            try:
                ctypes.windll.ole32.CoInitializeEx(None, 2)
            except Exception:
                pass
            clsid = _GUID(0xff48dba4, 0x60ef, 0x4201, [0xaa, 0x87, 0x54, 0x10, 0x3e, 0xef, 0x59, 0x4e])
            iid = _GUID(0x30cbe57d, 0xd9d0, 0x452a, [0xab, 0x13, 0x7a, 0xc5, 0xac, 0x48, 0x25, 0xee])
            p = ctypes.c_void_p()
            if ctypes.windll.ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(p)) == 0 and p.value:
                _UIA[0] = p
        uia = _UIA[0]
        if not uia:
            return None, ""
        el = ctypes.c_void_p()
        if _vcall(uia, 7, ctypes.c_long, [wt.POINT, ctypes.POINTER(ctypes.c_void_p)])(uia, wt.POINT(int(x), int(y)), ctypes.byref(el)) != 0 or not el.value:
            return None, ""
        try:
            gp = _vcall(el, 10, ctypes.c_long, [ctypes.c_int, ctypes.POINTER(_VAR)])
            v = _VAR()
            ct = None
            if gp(el, 30003, ctypes.byref(v)) == 0 and v.vt == 3:
                ct = ctypes.c_int(v.val & 0xffffffff).value
            name = ""
            v2 = _VAR()
            if gp(el, 30005, ctypes.byref(v2)) == 0 and v2.vt == 8 and v2.val:
                try:
                    name = ctypes.wstring_at(v2.val)
                finally:
                    ctypes.windll.oleaut32.SysFreeString(ctypes.c_void_p(v2.val))
            return ct, name
        finally:
            _vcall(el, 2, ctypes.c_ulong, [])(el)
    except Exception:
        return None, ""


def _msaa_hit(x, y):
    """MSAA 命中测试兜底：返回角色 ID 或 None。"""
    try:
        acc = ctypes.c_void_p()
        child = _VAR()
        child.vt = 3
        child.val = 0
        if ctypes.windll.oleacc.AccessibleObjectFromPoint(wt.POINT(int(x), int(y)), ctypes.byref(acc), ctypes.byref(child)) != 0 or not acc.value:
            return None
        try:
            vc = _VAR()
            vc.vt = 3
            vc.val = 0
            rr = _VAR()
            if _vcall(acc, 13, ctypes.c_long, [_VAR, ctypes.POINTER(_VAR)])(acc, vc, ctypes.byref(rr)) == 0 and rr.vt == 3:
                return ctypes.c_int(rr.val & 0xffffffff).value
            return None
        finally:
            _vcall(acc, 2, ctypes.c_ulong, [])(acc)
    except Exception:
        return None


def _is_blank_point(hwnd, x, y):
    """平铺态双击点：落在空白背景/容器上 → True（放大该窗口）；落在文字/按钮/输入框/链接/列表项等具体控件上 → False（不放大）。"""
    ct, name = _uia_hit(x, y)
    if ct is not None:
        if ct in _UIA_CONTENT_TYPES:
            return False
        if not name:
            # UIA 只给了空壳容器（反重力这类）→ 用 MSAA 再看一眼是不是具体控件
            role = _msaa_hit(x, y)
            if role is not None and role in _MSAA_CONTENT_ROLES:
                return False
        return True
    role = _msaa_hit(x, y)
    if role is None:
        return False       # 两个接口都读不到：宁可不动，也别误触放大
    return role not in _MSAA_CONTENT_ROLES


def _tile_mouse_up(x, y):
    """平铺态鼠标左键松开：位移小=点击（交给双击判断）；位移大=拖拽结束（保持用户拖到的位置/大小）"""
    d = _TILE_MOUSE["down"]
    _TILE_MOUSE["down"] = None
    if not d or TILE_STATE != "tile":
        return None
    dist = abs(x - d["x"]) + abs(y - d["y"])
    return (d["hwnd"], dist, x, y)


def _apply_tile_queue():
    """主循环里执行平铺态鼠标动作（钩子回调里不做放大/移窗等重活）"""
    while _TILE_Q:
        kind, args = _TILE_Q.pop(0)
        try:
            if kind != "up" or TILE_STATE != "tile":
                continue
            hwnd, dist, x, y = args
            if not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
                continue
            r = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            cur = (r.left, r.top, r.right - r.left, r.bottom - r.top)
            if dist > 10 or hwnd in _TILE_DRAGGING:
                # 用户拖拽/缩放过窗口 → 以他现在摆出来的位置尺寸为准，之后守护也按这个保持
                _TILE_DRAGGING.pop(hwnd, None)
                _TILE_LASTCLICK["hwnd"] = None      # 拖拽不算单击/双击
                if user32.IsZoomed(hwnd):
                    # 拖到屏幕顶被系统吸成最大化：同样属于原生最大化，保持最大化、不拉回格子
                    _TILE_DRAGGING.pop(hwnd, None)
                    continue
                TILE_RECTS[hwnd] = cur
                _TILE_USER_TS[hwnd] = time.time()
                continue
            # 单击（不拖拽）：一律不放大，正常操作（点消息/切模型/发送键/谷歌搜索/点文件…）。
            # 只有「双击空白处」才放大这个窗口：同一窗口、0.5 秒内、位置几乎没动 的第二次单击，且该点是空白背景。
            now = time.time()
            lc = _TILE_LASTCLICK
            if (lc.get("hwnd") == hwnd and now - lc.get("t", 0.0) <= 0.5
                    and abs(x - lc.get("x", 0)) <= 8 and abs(y - lc.get("y", 0)) <= 8):
                lc["hwnd"] = None
                if TILE_FOCUS is None:
                    # 等大平铺：双击空白处 → 这个窗口变大、其余缩成旁边一列小窗（不退出平铺）
                    if _is_blank_point(hwnd, x, y):
                        tile_focus(hwnd)
                elif hwnd == TILE_FOCUS:
                    # 已经是大窗：再双击它空白处 → 回到等大平铺
                    if _is_blank_point(hwnd, x, y):
                        tile_layout()
                else:
                    # 双击旁边的小窗（小窗很小，不用找空白）→ 它变大，原大窗变回小窗
                    tile_focus(hwnd)
            else:
                lc.update(hwnd=hwnd, x=x, y=y, t=now)
        except Exception:
            log_err()


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p)]


def ll_kb(code, wp, lp):
    """低层键盘钩子：只记录真实硬件按键（排除 LLKHF_INJECTED 软件模拟），用来判断“人刚动手了没”"""
    try:
        if code >= 0 and wp in (0x0100, 0x0104):
            ks = ctypes.cast(lp, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if not (ks.flags & 0x10):
                _HUMAN_INPUT[0] = time.time()
    except Exception:
        pass
    return user32.CallNextHookEx(None, code, wp, lp)


def ll_mouse(code, wp, lp):
    """低层鼠标钩子：① 记录真人硬件按键时刻（判断人刚动手没）② 光标在卡片条带上时把滚轮转发给停靠栏（循环分页）"""
    try:
        if code >= 0 and wp in (0x0201, 0x0204, 0x0207, 0x020A):
            _ms = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if not (_ms.flags & 0x01):   # LLMHF_INJECTED：软件模拟的点击不算真人操作
                _HUMAN_INPUT[0] = time.time()
    except Exception:
        pass
    # 平铺态下的左键交互：按下记位置；松开投给主循环（点击非输入区→放大；拖拽→保持新位置）
    try:
        if code >= 0 and wp == 0x0201 and TILE_STATE == "tile":
            _ms = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            _pt = wt.POINT(_ms.pt.x, _ms.pt.y)
            _h = user32.WindowFromPoint(_pt)
            _root = user32.GetAncestor(_h, 2) if _h else 0
            if _root in TILE_ORDER and _root != DOCK:
                _TILE_MOUSE["down"] = {"x": _ms.pt.x, "y": _ms.pt.y, "hwnd": _root}
            else:
                _TILE_MOUSE["down"] = None
        elif code >= 0 and wp == 0x0202 and _TILE_MOUSE["down"]:
            _ms = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            _r = _tile_mouse_up(_ms.pt.x, _ms.pt.y)
            if _r is not None:
                _TILE_Q.append(("up", _r))
    except Exception:
        pass
    try:
        if code >= 0 and wp == 0x020A and DOCK and SHOWN and not HIDDEN and GEO is not None:
            ms = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            px, py = ms.pt.x, ms.pt.y
            g = GEO
            if g.win_x <= px < g.win_x + g.ow and g.win_y <= py < g.win_y + g.oh:
                lx, ly = px - g.win_x, py - g.win_y
                if (g.orient == "v" and g.box_x - 10 <= lx <= g.box_x + CARD_W + 10) or \
                   (g.orient == "h" and g.box_y - 10 <= ly <= g.box_y + CARD_H + 10):
                    delta = ctypes.c_short((ms.mouseData >> 16) & 0xFFFF).value
                    user32.PostMessageW(DOCK, 0x020A, (int(delta) & 0xFFFF) << 16, ((int(py) & 0xFFFF) << 16) | (int(px) & 0xFFFF))
                    return 1
    except Exception:
        pass
    return user32.CallNextHookEx(None, code, wp, lp)


def main():
    global DOCK, BALLW, GENW, _WNDPROC_REF, _WNDPROC_BALL, _WNDPROC_GEN, _HOOK_REF, _HOOK_MIN, _HOOK_LL, _LLHOOK, _HOOK_KB, _KBHOOK
    global MAIN, SUPPRESS, HIDDEN, GEO, EDGE, SHOWN, REVEAL_START, REVEAL_FROM, DIRTY, LAST_FG
    if "--preview" in sys.argv:
        i = sys.argv.index("--preview")
        out = sys.argv[i + 1] if len(sys.argv) > i + 1 else os.path.join(BASE, "preview.png")
        for a in sys.argv:
            if a.startswith("--edge="):
                EDGE = a.split("=", 1)[1]
        poll_tasks()
        refresh_windows()
        sync_geo(force=True)
        if not WINS:
            WINS.append({"hwnd": 1, "exe": "workbuddyai-app.exe", "title": "WorkBuddy AI", "pinned": False, "small": False, "ok": True})
            WINS.append({"hwnd": 2, "exe": "explorer.exe", "title": "此电脑", "pinned": True, "small": False, "ok": True})
            sync_geo(force=True)
        MAIN = WINS[0]["hwnd"]
        now = time.time()
        for _w in WINS:
            ENTER[_w["hwnd"]] = now - 5
            if not is_wb(_w) and not user32.IsIconic(_w["hwnd"]):
                _im = capture_window(_w["hwnd"])
                if _im is not None:
                    if _im.width > 960:
                        _im = _im.resize((960, max(1, int(_im.height * 960 / _im.width))), Image.BILINEAR)
                    SNAPS[_w["hwnd"]] = _im
        SHOWN = True
        REVEAL_FROM = 1.0
        REVEAL_START = now - 5.0
        img = render_overlay(now)
        try:
            bg = grab_screen().convert("RGBA")
        except Exception:
            bg = Image.new("RGBA", (1920, 1080), (238, 222, 224, 255))
        bg.alpha_composite(img, (GEO.win_x, GEO.win_y))
        bg.convert("RGB").save(out)
        print("saved", out, "overlay", GEO.ow, GEO.oh, "at", GEO.win_x, GEO.win_y)
        return
    # 已有实例在跑 → 直接让它把停靠栏唤回（秒开，不重启、不重建窗口、无卡顿）；旧实例若卡死没响应才关掉重开
    try:
        user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t, wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
        user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    except Exception:
        pass
    _old_dock = user32.FindWindowW("AtriumSideDock", None)
    if _old_dock:
        _res = ctypes.c_size_t(0)
        try:
            if user32.SendMessageTimeoutW(_old_dock, 0x8001, 0, 0, 0x0002, 1200, ctypes.byref(_res)):
                return      # 旧实例已把停靠栏唤回 → 本次启动结束
        except Exception:
            pass
    had_old = False
    for cls in ("AtriumSideDock", "AtriumFloatBtn", "AtriumGenie", "AtriumFloatPanel"):
        h = user32.FindWindowW(cls, None)
        if h:
            had_old = True
            user32.PostMessageW(h, 0x0010, 0, 0)
    if had_old:
        time.sleep(0.3)      # 只有确实在关旧实例（且旧实例没响应唤回）时才等一下；正常启动不白等
    poll_tasks()
    refresh_windows()
    sync_geo(force=True)
    _WNDPROC_REF = WNDPROC(dock_proc)
    hinst = reg_class("AtriumSideDock", _WNDPROC_REF)
    DOCK = user32.CreateWindowExW(0x00080000 | 0x00000008 | 0x00000080 | 0x08000000, "AtriumSideDock", "SideDock", 0x80000000,
                                  GEO.win_x, GEO.win_y, GEO.win_w, GEO.win_h, 0, 0, hinst, 0)
    _WNDPROC_BALL = WNDPROC(ball_proc)
    reg_class("AtriumFloatBtn", _WNDPROC_BALL)
    BALLW = user32.CreateWindowExW(0x00080000 | 0x00000008 | 0x00000080, "AtriumFloatBtn", "FloatBtn", 0x80000000,
                                   0, 0, BALL + 2 * BSH, BALL + 2 * BSH, 0, 0, hinst, 0)
    _WNDPROC_GEN = WNDPROC(genie_proc)
    reg_class("AtriumGenie", _WNDPROC_GEN)
    GENW = user32.CreateWindowExW(0x00080000 | 0x00000008 | 0x00000080 | 0x00000020, "AtriumGenie", "Genie", 0x80000000,
                                  0, 0, 10, 10, 0, 0, hinst, 0)
    fg = user32.GetForegroundWindow()
    LAST_FG = fg
    cands = [w["hwnd"] for w in WINS if not is_ai(w["hwnd"]) and not w["small"] and not user32.IsIconic(w["hwnd"])] or \
            [w["hwnd"] for w in WINS if not is_ai(w["hwnd"]) and not w["small"]]
    if fg in [w["hwnd"] for w in WINS] and not is_ai(fg) and not any(w["hwnd"] == fg and w["small"] for w in WINS):
        MAIN = fg
    elif cands:
        MAIN = cands[0]
    if not MAIN:
        for w in WINS:
            if not w["small"] and not is_ai(w["hwnd"]) and not user32.IsIconic(w["hwnd"]):
                MAIN = w["hwnd"]
                break
    if not MAIN:
        for w in WINS:
            if not w["small"] and not user32.IsIconic(w["hwnd"]):
                MAIN = w["hwnd"]
                break
    # 启动快照不在主线程同步抓（PrintWindow 每个窗口 ~50ms，几扇窗就是几百毫秒的卡顿）：
    # 先立刻显示停靠栏（卡片先显示占位），snap_worker 后台线程逐个补上缩略图
    # 首次露出：Atrium Reveal（380ms 三次缓出，自上而下每张晚 32ms）
    SHOWN = not HIDDEN
    REVEAL_FROM = 0.0
    REVEAL_START = time.time()
    DIRTY = True
    img = render_overlay(time.time())
    update_layered(DOCK, img, GEO.win_x, GEO.win_y)
    if not HIDDEN:
        user32.ShowWindow(DOCK, 4)
    show_ball(0)
    user32.ShowWindow(BALLW, 4)
    raise_ball()
    try:
        if not STATE.get("help_seen"):
            # 首次运行：自动弹出「10 秒上手」速查卡，并记住不再自动弹
            STATE["help_seen"] = True
            save_state()
            show_help()
    except Exception:
        log_err()
    try:
        sys.setswitchinterval(0.001)   # GIL 切换间隔 5ms → 1ms：后台线程（抓图/轮询）不再让主线程一等等 5ms
    except Exception:
        pass
    threading.Thread(target=snap_worker, daemon=True).start()
    threading.Thread(target=poll_worker, daemon=True).start()
    # GC：关掉自动回收（gen2 全量扫描会偶发 60~180ms 停顿，正是动画里那些说不清的大卡顿），
    # 启动期对象冻结进永久代，之后只在空闲帧手动 collect
    try:
        gc.collect()
        gc.freeze()
        gc.disable()
    except Exception:
        pass
    _gc_t = time.perf_counter()
    _HOOK_REF = HOOKPROC(on_foreground)
    user32.SetWinEventHook(3, 3, 0, _HOOK_REF, 0, 0, 0)
    _HOOK_MIN = HOOKPROC(on_minimize)
    user32.SetWinEventHook(0x0016, 0x0017, 0, _HOOK_MIN, 0, 0, 0)
    _HOOK_LL = LLHOOKPROC(ll_mouse)
    try:
        _LLHOOK = user32.SetWindowsHookExW(14, _HOOK_LL, None, 0)
        _HOOK_KB = LLHOOKPROC(ll_kb)
        _KBHOOK = user32.SetWindowsHookExW(13, _HOOK_KB, None, 0)
    except Exception:
        log_err()
    if MAIN:
        promote(MAIN)
    msg = wt.MSG()
    # 60fps 截止时间节拍：等多久 = 下一帧时刻 - 现在（旧版固定等 16ms + tick 耗时 → 实际 30fps 左右，就是“拖尾/卡”）
    FRAME_DT = 1.0 / 60.0
    next_t = time.perf_counter()
    PERF = ("--perf" in sys.argv) or (os.environ.get("ATRIUM_PERF") == "1")
    global _PERF_ON
    _PERF_ON = PERF
    _pf = []
    _slow = []
    _pf_t0 = time.perf_counter()
    _pf_last = _pf_t0
    while True:
        wait_ms = int((next_t - time.perf_counter()) * 1000.0)
        if wait_ms < 1:
            wait_ms = 1
        elif wait_ms > 20:
            wait_ms = 20
        user32.MsgWaitForMultipleObjects(0, None, False, wait_ms, 0x04FF)
        while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
            if msg.message == 0x0012:
                return
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        _ts = time.perf_counter()
        if _ts < next_t - 0.0008:
            continue      # 被消息提前唤醒：消息已处理完，等下一帧时刻再 tick（不再被消息带出额外帧）
        try:
            tick()
        except Exception:
            log_err()
        if PERF:
            _te = time.perf_counter()
            _pf.append((_te - _ts, _ts - _pf_last))
            if _te - _ts > 0.022:
                _slow.append("%.0fms(g=%s t=%s %s)" % ((_te - _ts) * 1000, gc.get_count()[0],
                                                   ("%.2f" % ((time.time() - GENIE["t0"]) / GENIE["dur"])) if GENIE else "-",
                                                   ",".join("%s%.0f" % (k, v * 1000) for k, v in sorted(_CURP.items()))))
            _pf_last = _ts
            if _te - _pf_t0 >= 1.0:
                try:
                    _d = sorted(x[0] for x in _pf)
                    _iv = sorted(x[1] for x in _pf)
                    open(os.path.join(BASE, "perf.log"), "a", encoding="utf-8").write(
                        "%s frames=%d tick avg=%.1f p50=%.1f p95=%.1f max=%.1f | interval avg=%.1f max=%.1f | %s%s%s\n" % (
                            time.strftime("%H:%M:%S"), len(_pf), sum(_d) / len(_d) * 1000, _d[len(_d) // 2] * 1000,
                            _d[int(len(_d) * 0.95)] * 1000, _d[-1] * 1000, sum(_iv) / len(_iv) * 1000, _iv[-1] * 1000,
                            " ".join("%s=%.0f" % (k, v * 1000) for k, v in sorted(_PROF.items())),
                            (" " + " ".join("%s=%d" % (k, v) for k, v in sorted(_CNT.items()))) if _CNT else "",
                            (" | slow: " + " ".join(_slow)) if _slow else ""))
                    _PROF.clear()
                    _CNT.clear()
                    _slow.clear()
                except Exception:
                    pass
                _pf = []
                _pf_t0 = time.perf_counter()
        next_t += FRAME_DT
        nowp = time.perf_counter()
        if next_t < nowp:      # 本帧超时：下一帧立刻开始，不积压补帧（避免“突然快进”的抽动感）
            next_t = nowp
        if not GENIE and not GENIE_HOLD and not DRAG and nowp - _gc_t > 8.0 and time.time() > BUSY_UNTIL[0]:
            _gc_t = nowp
            gc.collect()       # 只在空闲帧回收（动画中永不触发）


if __name__ == "__main__":
    main()
