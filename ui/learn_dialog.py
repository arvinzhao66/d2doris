# -*- coding: utf-8 -*-
"""主动学习：OCR 原文 -> 清洗后可编辑 -> 写 keywords 表。

左框是原始输出，右框是可编辑的收录清单，一行一条，Tab 分隔：
    片段 <TAB> 稀有度 <TAB> 重要度
收录时只解析右框，所以用户可以随手删掉误识的行、改稀有度、改重要度。
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QMessageBox,
                               QSplitter, QWidget)

from core import loot_keywords

RARITY_HINT = "unique / set / rune / gem / key"


def _section(title, w):
    v = QWidget()
    vl = QVBoxLayout(v)
    vl.setContentsMargins(0, 0, 0, 0)
    lb = QLabel(title)
    lb.setStyleSheet("font-weight:600; padding:2px 0;")
    vl.addWidget(lb)
    vl.addWidget(w)
    return v


class LearnDialog(QDialog):

    def __init__(self, pair, on_save, parent=None):
        super().__init__(parent)
        self.setWindowTitle("主动学习 · 关键词收录")
        self.resize(820, 560)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self._on_save = on_save

        # 归一化：允许传 [(text, conf)] 或纯字符串
        rows = []
        for item in (pair or []):
            if isinstance(item, (list, tuple)) and item:
                t = str(item[0]).strip()
                try:
                    c = float(item[1]) if len(item) > 1 else 1.0
                except (TypeError, ValueError):
                    c = 1.0
            else:
                t, c = str(item).strip(), 1.0
            if t:
                rows.append((t, c))

        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)

        self.raw = QPlainTextEdit()
        self.raw.setFont(mono)
        # 左框：文本<TAB>置信度。置信度是给人看的，清洗时会剥掉
        self.raw.setPlainText("\n".join(f"{t}\t{c:.2f}" for t, c in rows))
        self.raw.setPlaceholderText("OCR 原文 · 文本<TAB>置信度（可直接手改）")

        self.fixed = QPlainTextEdit()
        self.fixed.setFont(mono)
        self.fixed.setPlaceholderText(
            "一行一条，Tab 分隔：片段<TAB>稀有度<TAB>重要度\n"
            "例：乔丹\tunique\t2")
        self.fixed.setTabStopDistance(
            self.fixed.fontMetrics().horizontalAdvance(" ") * 8)

        split = QSplitter(Qt.Vertical)
        split.addWidget(_section("① OCR 原文", self.raw))
        split.addWidget(_section("② 清洗结果（收录按这部分）", self.fixed))
        split.setSizes([200, 320])

        btn_recan = QPushButton("重新清洗")
        btn_all = QPushButton("收录全部")
        btn_sel = QPushButton("只收录选中行")
        btn_close = QPushButton("关闭")
        btn_all.setDefault(True)

        bar = QHBoxLayout()
        bar.addWidget(btn_recan)
        bar.addStretch(1)
        bar.addWidget(btn_sel)
        bar.addWidget(btn_all)
        bar.addWidget(btn_close)

        hint = QLabel(f"稀有度可填：{RARITY_HINT}　重要度 0/1/2（0 不收录）")
        hint.setStyleSheet("color:#6b7280;")

        lay = QVBoxLayout(self)
        lay.addWidget(split, 1)
        lay.addWidget(hint)
        lay.addLayout(bar)

        btn_recan.clicked.connect(self.reclean)
        btn_all.clicked.connect(self._save_all)
        btn_sel.clicked.connect(self._save_selected)
        btn_close.clicked.connect(self.close)

        self.reclean()

    # ---------- 清洗 ----------
    def reclean(self):
        out, seen = [], set()
        for line in self.raw.toPlainText().splitlines():
            text = line.split("\t", 1)[0]  # 丢掉置信度列
            s = loot_keywords.clean_display(text)
            if not s or s in seen:
                continue
            seen.add(s)
            rar, imp = loot_keywords.guess(s)
            out.append(f"{s}\t{rar}\t{imp}")
        self.fixed.setPlainText("\n".join(out))

    # ---------- 解析 ----------
    @staticmethod
    def _parse(text):
        rows = []
        for ln in (text or "").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            parts = [p.strip() for p in ln.split("\t")]
            frag = parts[0]
            if not frag:
                continue
            rar = parts[1] if len(parts) > 1 and parts[1] else "unique"
            try:
                imp = int(parts[2]) if len(parts) > 2 else 2
            except ValueError:
                imp = 2
            rows.append((frag, rar, max(0, min(2, imp))))
        return rows

    # ---------- 收录 ----------
    def _save_all(self):
        self._save(self.fixed.toPlainText())

    def _save_selected(self):
        cur = self.fixed.textCursor()
        sel = cur.selection().toPlainText()
        self._save(sel or self.fixed.toPlainText())

    def _save(self, text):
        rows = self._parse(text)
        if not rows:
            QMessageBox.information(self, "收录", "没有可收录的行")
            return
        ok, skipped = 0, 0
        try:
            for frag, rar, imp in rows:
                if self._on_save(frag, rar, imp):
                    ok += 1
                else:
                    skipped += 1
        except Exception as e:
            QMessageBox.warning(self, "收录失败", f"{type(e).__name__}: {e}")
            return
        msg = f"已写入 {ok} 条"
        if skipped:
            msg += f"，跳过 {skipped} 条（重要度 0 或空片段）"
        QMessageBox.information(self, "收录", msg)
        if ok:
            self.close()