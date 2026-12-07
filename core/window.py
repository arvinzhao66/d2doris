# -*- coding: utf-8 -*-
"""
窗口定位与「槽位自动绑定」。

  EnumWindows 枚举顶层窗口 -> GetWindowThreadProcessId 取 PID
  -> psutil 读该进程 exe 路径 -> 和 GAME_PATHS 里的路径比对
  -> 得出「这个窗口属于实例 1 还是实例 2」

关键点：
  同一 exe 多开时不能"命中第一个 slot 就 break"，否则所有窗口都被
  slot1 抢先认领，slot2 永远拿不到。这里按 exe 路径分组，每个槽从
  自己的候选池里取；并优先沿用旧绑定，避免枚举顺序变化导致互换。
"""
import os
import time

from . import win32

# ============================================================
#  进程路径
# ============================================================
import psutil

_PATH_CACHE = {}        # (pid, create_time) -> exe 路径


def exe_path_of(pid):
    """读进程可执行文件路径，带缓存。

    缓存 key 用 (pid, create_time)，避免 PID 复用后返回旧路径。
    读取失败不写缓存，下次重试（游戏提权后重启本程序就能读到）。
    """
    if not pid:
        return None
    try:
        p = psutil.Process(pid)
    except Exception:
        return None
    key = (pid, p.create_time())
    if key in _PATH_CACHE:
        return _PATH_CACHE[key]
    try:
        path = p.exe()
    except Exception:
        return None
    if path:
        _PATH_CACHE[key] = path
    return path


def _exe_key(path):
    return os.path.normcase(os.path.abspath(path)) if path else ""


def _same_path(a, b):
    if not a or not b:
        return False
    return _exe_key(a) == _exe_key(b)


# ============================================================
#  枚举与槽位绑定
# ============================================================
_BINDINGS = {}          # slot -> hwnd，跨轮保留的稳定绑定

_ENUM_CACHE = (0.0, {}, [])     # (时间戳, {slot: hwnd}, [未归属 hwnd])
_ENUM_TTL = 0.5


# ============================================================
#  窗口基础查询（薄封装，Win32 实现都在 win32.py）
#  这几个函数是拆分前的对外接口，capture / cropper 等调用方
#  只认 core.window，不直接依赖 win32，所以在这里转一道。
# ============================================================
def is_window_visible(hwnd):
    """窗口是否可见"""
    return win32.is_visible(hwnd)


def is_window_minimized(hwnd):
    """窗口是否最小化"""
    return win32.is_minimized(hwnd)


def client_rect(hwnd):
    """客户区在屏幕上的矩形 (x1, y1, x2, y2)"""
    return win32.get_client_rect_screen(hwnd)


def title_of(hwnd):
    """窗口标题"""
    return win32.title_of(hwnd)


def _hwnd_usable(hwnd):
    return win32.is_alive(hwnd) and not win32.is_minimized(hwnd)


def find_all_slotd(debug=False):
    """返回 ({slot: hwnd}, [未能归属的 hwnd])。

    分配顺序：
      1. 沿用 _BINDINGS 里的旧绑定（窗口还在、未最小化、路径仍匹配）
      2. 剩下的槽按 exe 路径精确匹配；同路径多窗口按 pid 小→大分配
      3. 都对不上的窗口进 unsure，供调试
    """
    global _ENUM_CACHE
    ts, kept, unsure_c = _ENUM_CACHE
    if not debug and time.time() - ts < _ENUM_TTL:
        return dict(kept), list(unsure_c)

    from .config import GAME_PATHS, GAME_WINDOW_TITLE

    cands = {}                     # exe 规范化路径 -> [hwnd]
    unsure = []

    for hwnd in win32.enum_all():
        if not win32.is_visible(hwnd) or win32.is_minimized(hwnd):
            if debug and win32.is_minimized(hwnd):
                print(f"  [enum] skip minimized hwnd=0x{hwnd:08X}")
            continue

        title = win32.title_of(hwnd)
        if not title:
            continue
        if GAME_WINDOW_TITLE not in title and "Diablo II" not in title:
            continue

        pid = win32.pid_of(hwnd)
        exe = exe_path_of(pid)
        if not exe:
            unsure.append(hwnd)     # 读不到 exe（游戏提权 / 本程序非管理员）
            if debug:
                print(f"  [enum] hwnd=0x{hwnd:08X} pid={pid} "
                      f"exe=None ← 读不到路径（权限？）")
            continue

        cands.setdefault(_exe_key(exe), []).append(hwnd)
        if debug:
            print(f"  [enum] hwnd=0x{hwnd:08X} pid={pid} "
                  f"title={title!r} exe={exe!r}")

    result = {}
    used = set()

    # 1) 沿用旧绑定，不因枚举顺序变化而互换槽位
    for slot in list(_BINDINGS):
        h = _BINDINGS[slot]
        if (h in used or not _hwnd_usable(h)
                or not _same_path(exe_path_of(win32.pid_of(h)), GAME_PATHS.get(slot))):
            _BINDINGS.pop(slot, None)
            continue
        result[slot] = h
        used.add(h)

    # 2) 未归属的槽按路径精确匹配
    for slot, want in GAME_PATHS.items():
        if slot in result or not want:
            continue
        pool = [h for h in cands.get(_exe_key(want), []) if h not in used]
        if not pool:
            continue
        pool.sort(key=win32.pid_of)     # 同路径多开：pid 小的优先，结果稳定
        h = pool[0]
        result[slot] = h
        used.add(h)
        _BINDINGS[slot] = h
        if debug:
            print(f"  [bind] slot{slot} -> hwnd=0x{h:08X} pid={win32.pid_of(h)}")

    for pool in cands.values():
        for h in pool:
            if h not in used:
                unsure.append(h)

    _ENUM_CACHE = (time.time(), dict(result), list(unsure))
    return result, unsure


def resolve_slot(slot, last_hwnd=None, retry=0):
    """拿该槽的窗口：先用上次记住的，失效再重新枚举。找不到返回 None。

    retry 参数保留兼容旧调用，未使用。
    """
    from .config import GAME_PATHS

    if last_hwnd and _hwnd_usable(last_hwnd):
        if _same_path(exe_path_of(win32.pid_of(last_hwnd)), GAME_PATHS.get(slot)):
            return last_hwnd
    slots, _ = find_all_slotd()
    h = slots.get(slot)
    if h and _hwnd_usable(h):
        return h
    return None


def forget(slot=None):
    """清掉绑定与枚举缓存。改了 GAME_PATHS 或游戏换进程后调一次。"""
    global _ENUM_CACHE
    if slot is None:
        _BINDINGS.clear()
    else:
        _BINDINGS.pop(slot, None)
    _ENUM_CACHE = (0.0, {}, [])


def dump(debug=True):
    """调试用：打印当前枚举与归属结果。"""
    from .config import GAME_PATHS

    slots, unsure = find_all_slotd(debug=debug)
    print(f"[window] GAME_PATHS={GAME_PATHS}")
    print(f"[window] 已归属: {[(s, hex(h)) for s, h in slots.items()]}")
    print(f"[window] 未归属: {[hex(h) for h in unsure]}")
    return slots, unsure
