# -*- coding: utf-8 -*-
"""历史明细的一行，点标题展开物品列表。"""
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QWidget, QVBoxLayout, QLabel, QPushButton,
)

from .helpers import fmt


class RunRow(QFrame):
    """一局明细行，点标题展开物品"""

    def __init__(self, run, parent=None):
        super().__init__(parent)
        self.run = run
        self.setObjectName("runRow")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(2)

        items = run.get("items") or []
        imp = sum(1 for i in items if (i.get("importance") or 0) >= 2)
        char = run.get("char") or "未识别"

        self.head = QPushButton()
        self.head.setObjectName("runRowHead")
        self.head.setFlat(True)
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setText(
            f"▸ #{run.get('seq')}  {fmt(run.get('duration'))}  [{char}]   "
            f"{time.strftime('%m-%d %H:%M:%S',
                            time.localtime(run.get('started_at') or 0))}"
            + (f"   ★{imp}" if imp else "")
        )
        self.head.setStyleSheet("text-align:left; border:none; padding:2px;")

        self.body = QWidget()
        self.body.setVisible(False)
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(14, 2, 0, 4)
        bl.setSpacing(1)
        if run.get("frozen_sec"):
            bl.addWidget(QLabel(f"  冻结累计: {fmt(run['frozen_sec'])}"))
        if items:
            for it in items:
                imp_v = it.get("importance") or 0
                mark = "★★" if imp_v >= 2 else ("★" if imp_v == 1 else "·")
                bl.addWidget(QLabel(
                    f"  {mark} {it.get('name', '?')}   "
                    f"[{it.get('method', '?')} "
                    f"{float(it.get('confidence') or 0):.2f}]"))
        else:
            bl.addWidget(QLabel("  （无关键物品）"))

        lay.addWidget(self.head)
        lay.addWidget(self.body)
        self.head.clicked.connect(self._toggle)

    def _toggle(self):
        show = not self.body.isVisible()
        self.body.setVisible(show)
        text = self.head.text()
        self.head.setText(("▾" if show else "▸") + text[1:])