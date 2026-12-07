# -*- coding: utf-8 -*-
"""
抓帧 + 图像预处理 + 静默（画面无变化）检测。

抓帧策略说明（针对 D2R 这种 DX12 全屏游戏）：
  1) 首选 mss 抓「窗口矩形区域」。mss 走的是桌面复制，对无边框/窗口化最稳。
  2) 窗口被遮挡时，桌面复制拿到的是遮挡后的画面 —— 这不影响角色选择判定吗？
     影响，所以强烈建议无边框窗口 + 别被别的窗口盖住角色选择画面。
  3) PrintWindow 对硬件加速窗口常返回黑图，这里只作为 mss 尺寸异常时的兜底。
  4) 最小化时窗口 rect 会变成 (0,0,0,0) 或负值，直接判定为不可用，不抓。
"""
import time
import numpy as np
from PIL import Image

from .config import RESIZE_W, RESIZE_H, FREEZE_NOCHANGE_SEC, DATA_DIR, DEBUG
from . import window

from .log import log

try:
    import mss
except Exception:
    mss = None


class FrameSource:
    """一个槽位对应一个 FrameSource，负责抓帧与静默判定"""

    def __init__(self, slot):
        self.slot = slot
        self._sct = mss.mss() if mss else None
        self._last_change_ts = time.time()
        self._changed_flag = False      # 边沿信号：自上次 consume 起画面是否变过
        self._last_gray = None
        self._last_full = None          # 最近一帧完整截图（物品/场景 OCR 用）

    # ---------------- 底层抓取 ----------------
    def grab(self, hwnd):
        """
        返回 (gray_small, full_image) 或 (None, None)
        gray_small: 灰度缩放后的 np.uint8 数组（用于 SSIM 比对）
        full_image: PIL.Image RGB 原尺寸截图（用于物品 OCR / 图标匹配）
        """
        if not hwnd or not window.is_window_visible(hwnd):
            return None, None
        if window.is_window_minimized(hwnd):
            return None, None

        rect = window.client_rect(hwnd)
        if not rect:
            return None, None
        l, t, r, b = rect
        w, h = r - l, b - t
        if w <= 0 or h <= 0:
            return None, None

        # 关键保护：bbox 必须落在显示器并集内，否则 mss 会永久阻塞
        if self._sct is not None:
            m0 = self._sct.monitors[0]
            union = (m0["left"], m0["top"],
                     m0["left"] + m0["width"], m0["top"] + m0["height"])
            ul, ut, ur, ub = union
            l, t = max(l, ul), max(t, ut)
            r, b = min(r, ur), min(b, ub)
            w, h = r - l, b - t
            if w <= 0 or h <= 0:
                return None, None

        try:
            if self._sct is None:
                return None, None
            raw = self._sct.grab({"left": l, "top": t, "width": w, "height": h})
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        except Exception:
            return None, None

        self._last_full = img
        self._save_debug(img)
        small = img.resize((RESIZE_W, RESIZE_H), Image.BILINEAR).convert("L")
        return np.asarray(small, dtype=np.uint8), img

    # ---------------- 静默检测 ----------------
    def update_stillness(self, gray):
        if gray is None:
            return False, 0.0
        now = time.time()
        if self._last_gray is not None:
            # 平均绝对差 < 1.5 灰度级 视为"静止"
            diff = np.mean(np.abs(gray.astype(np.int16) - self._last_gray.astype(np.int16)))
            if diff >= 1.5:
                self._last_change_ts = now
                self._changed_flag = True
        self._last_gray = gray
        still = now - self._last_change_ts
        return still >= FREEZE_NOCHANGE_SEC, still

    def consume_changed(self):
        """取出并清掉"画面刚变过"的边沿信号。
        冻结状态下必须靠它解冻 —— 不能用 still_seconds == 0 判断，
        因为冻结期间仍在低频抓帧，still_seconds 会是 0.1/0.2... 永远非 0。"""
        v = self._changed_flag
        self._changed_flag = False
        return v

    def reset_stillness(self):
        """校准 / 切场景后调用，避免拿旧帧误判静默"""
        self._last_change_ts = time.time()
        self._changed_flag = False

    @property
    def last_full(self):
        return self._last_full

    @property
    def still_seconds(self):
        return time.time() - self._last_change_ts

    def close(self):
        try:
            if self._sct:
                self._sct.close()
        except Exception:
            pass

    _DBG_LEFT = 5  # 本次运行最多存几张
    _DBG_GAP = 2.0  # 两次最小间隔（秒）

    def _save_debug(self, img):
        if DEBUG:
            if self._DBG_LEFT <= 0:
                return
            now = time.time()
            if now - getattr(self, "_dbg_ts", 0.0) < self._DBG_GAP:
                return
            self._dbg_ts = now
            self._DBG_LEFT -= 1
            try:
                import os
                os.makedirs(DATA_DIR, exist_ok=True)
                tag = getattr(self, "slot", "?")
                p = os.path.abspath(
                    f"{DATA_DIR}/grab_s{tag}_{id(self) % 1000}_"
                    f"{time.strftime('%H%M%S')}.png")
                img.save(p)
                log.info(f"存图 {p} size={img.size} mode={img.mode}")
            except Exception as e:
                log.warn(f"存图失败: {e}")