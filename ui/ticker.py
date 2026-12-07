# -*- coding: utf-8 -*-
"""播报信息条：在线/同图统计 + 播报轮播（带月日时分，可点开列表）。

单行、低对比度、不弹窗、不抢焦点。点播报区才弹列表，刷图时不看也不打扰。
"""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QLabel, QSizePolicy, QMenu,
)


def _act_label(a):
    a = str(a or "").strip()
    if not a:
        return "未知"
    return f"第{a}幕" if a.isdigit() else a


def _fmt_ts(ts):
    """服务端 ts（秒或毫秒）→「月-日 时:分」。无效返回空串，不显示时间。"""
    try:
        ts = float(ts or 0)
    except (TypeError, ValueError):
        return ""
    if ts <= 0:
        return ""
    if ts > 1e11:            # 毫秒级时间戳
        ts /= 1000.0
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(ts))
    except (OverflowError, OSError, ValueError):
        return ""


class _ClickLabel(QLabel):
    """左键可点的 Label：点一下弹播报列表。"""

    def __init__(self, on_click, parent=None):
        super().__init__(parent)
        self._on_click = on_click
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._on_click()
        super().mouseReleaseEvent(ev)


class BroadcastTicker(QWidget):
    ROTATE_MS = 4000
    MAX_ITEMS = 20
    DIM = "#6b7280"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self._idx = 0
        self._sig = None
        self._online = None
        self._same = 0
        self._act = ""
        self._menu = None        # 列表菜单要留引用，否则 popup 后立刻被回收

        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(6)

        self.lb_stats = QLabel("在线 —")
        self.lb_stats.setStyleSheet(f"color:{self.DIM};font-size:10px;")
        lay.addWidget(self.lb_stats, 0)

        self.lb_sep = QLabel("│")
        self.lb_sep.setStyleSheet("color:#2b323f;font-size:10px;")
        self.lb_sep.setVisible(False)
        lay.addWidget(self.lb_sep, 0)

        self.lb_feed = _ClickLabel(self._show_list)   # ★ 可点
        self.lb_feed.setStyleSheet(f"color:{self.DIM};font-size:10px;")
        self.lb_feed.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lb_feed.setToolTip("点击查看最近播报")
        lay.addWidget(self.lb_feed, 1)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._rotate)
        self._timer.start(self.ROTATE_MS)

    # ---------- 对外 ----------
    def set_stats(self, online, same_act=0, act=""):
        self._online = online
        self._same = same_act or 0
        self._act = (act or "").strip()
        self._render_stats()

    def set_items(self, items):
        """内容没变就不重置轮播位置，否则每次拉取都跳回第一条。"""
        items = list(items or [])[: self.MAX_ITEMS]
        sig = tuple((it.get("id"), bool(it.get("mine"))) for it in items)
        if sig == self._sig:
            return
        self._sig = sig
        self._items = items
        self._idx = 0
        self._render_feed()

    # ---------- 内部 ----------
    def _render_stats(self):
        if self._online is None:
            self.lb_stats.setText("在线 —")
            return
        s = f"在线 {self._online}"
        if self._act and self._same:
            s += f" · 同图 {self._same} 人"
        self.lb_stats.setText(s)

    @staticmethod
    def _parts(it):
        item = (it.get("item") or "").strip() or "物品"
        r = int(it.get("rarity") or 0)
        stars = "★" * min(max(r, 0), 5)
        who = "我 · " if it.get("mine") else ""
        clock = _fmt_ts(it.get("ts"))

        # ★ 拼接角色信息
        char_info = ""
        cname = it.get("char_name")
        ccls = it.get("char_cls")
        clv = it.get("char_lv")
        if cname:
            char_info = f" · {cname}"
            if clv:
                char_info += f"({clv}级{ccls})"
            elif ccls:
                char_info += f"({ccls})"

        body = f"{who}{item} {stars} · {_act_label(it.get('act'))}{char_info}"
        return clock, body

    def _fmt(self, it):
        clock, body = self._parts(it)
        return f"{clock} · {body}" if clock else body

    def _color(self, it):
        r = int(it.get("rarity") or 0)
        if r >= 4:
            return "#e0a740"
        if r >= 2:
            return "#5aa0e6"
        return "#8d94a8"

    def _render_feed(self):
        if not self._items:
            self.lb_feed.setText("")
            self.lb_feed.setToolTip("点击查看最近播报")
            self.lb_sep.setVisible(False)
            return
        self.lb_sep.setVisible(True)
        cur = self._items[self._idx % len(self._items)]
        txt = self._fmt(cur)
        self.lb_feed.setText(txt)
        self.lb_feed.setToolTip(txt + "\n点击查看最近播报")
        self.lb_feed.setStyleSheet(f"color:{self._color(cur)};font-size:10px;")

    def _rotate(self):
        if len(self._items) <= 1:
            return
        self._idx = (self._idx + 1) % len(self._items)
        self._render_feed()

    # ---------- 点击弹出最近消息列表 ----------
    def _show_list(self):
        if not self._items:
            return
        m = QMenu(self)
        cur = self._idx % len(self._items)
        for i, it in enumerate(self._items):
            clock, body = self._parts(it)
            txt = f"{clock}   {body}" if clock else f"--       {body}"
            if i == cur:
                txt = "▸ " + txt
            else:
                txt = "   " + txt
            m.addAction(txt)      # 纯展示：不连 triggered，点完菜单自动关

        self._menu = m
        m.popup(QCursor.pos())    # popup 不阻塞事件循环，不抢刷图