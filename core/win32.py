# -*- coding: utf-8 -*-
"""Win32 API 的 ctypes 薄封装：只做原型声明 + 异常安全的调用包装。

这一层不含任何业务逻辑（不知道"槽位""游戏实例"的存在），
纯粹把 ctypes 的样板代码关在一个地方，让 window.py 只关心绑定策略。
"""
import ctypes
import ctypes.wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


# ============================================================
#  结构体与函数原型
# ============================================================
class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG),
                ("right", wt.LONG), ("bottom", wt.LONG)]


EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

user32.EnumWindows.argtypes = [EnumWindowsProc, wt.LPARAM]
user32.EnumWindows.restype = wt.BOOL
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
user32.GetClientRect.restype = wt.BOOL
user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.ClientToScreen.restype = wt.BOOL
user32.GetForegroundWindow.restype = wt.HWND


# ============================================================
#  基础判定
# ============================================================
def is_minimized(hwnd):
    return bool(hwnd) and bool(user32.IsIconic(hwnd))


def is_visible(hwnd):
    return bool(hwnd) and bool(user32.IsWindowVisible(hwnd))


def is_alive(hwnd):
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def pid_of(hwnd):
    pid = wt.DWORD()
    if not hwnd:
        return 0
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def title_of(hwnd):
    if not hwnd:
        return ""
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def get_client_rect_screen(hwnd):
    """客户区在屏幕上的矩形 (x1, y1, x2, y2)，排除标题栏/边框/阴影。

    取不到返回 None。
    """
    if not hwnd:
        return None
    r = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    pt = wt.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return (pt.x, pt.y, pt.x + (r.right - r.left), pt.y + (r.bottom - r.top))


def foreground():
    return user32.GetForegroundWindow()


def enum_all():
    """枚举所有顶层窗口的 HWND。"""
    out = []

    def cb(hwnd, lparam):
        out.append(hwnd)
        return True

    proc = EnumWindowsProc(cb)      # 同步调用期间保持引用，防止被 GC
    user32.EnumWindows(proc, 0)
    return out
