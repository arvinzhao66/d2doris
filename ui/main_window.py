# -*- coding: utf-8 -*-
"""主窗口：只做生命周期、信号绑定、把数据喂给 Painter。

界面字段以 ui/layout.py 为唯一契约；业务逻辑分散在
scene_ocr / loot_scan / run_store，写控件只发生在 painter。
"""
import os
import re
import time
import traceback

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QWidget, QFileDialog, QLabel, QMessageBox, QFrame, QHBoxLayout, QMenu, QToolTip

from core.config import UI_TITLE, UI_SIZE, UI_TOPMOST, UI_OPACITY, DATA_DIR, DEBUG
from core import db, window, config, roi, loot_keywords, scenes
from core.state import SlotMonitor
from core.loot_detector import LootDetector
from core.ocr import OCR, split_pairs

from . import layout
from core.broadcaster import Broadcaster
from .cropper import open_cropper
from .learn_dialog import LearnDialog
from .run_row import RunRow
from .scene_ocr import SceneReader
from .loot_scan import LootScanner
from .run_store import RunStore
from .painter import Painter

class MainWindow(QWidget):

    def __init__(self):
        super().__init__()
        self.setWindowTitle(UI_TITLE)
        self.resize(*UI_SIZE)
        if UI_TOPMOST:
            self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setWindowOpacity(UI_OPACITY)

        self.current = 1
        self._cropper = None          # ROI 校准覆盖层
        self._learn = None            # 主动学习覆盖层
        self._row_widgets = []
        self._items_sig = None

        self.ocr = OCR()
        self.loot = {s: LootDetector(self.ocr)
                     for s in (1, 2)}

        self.monitors = {}
        for slot in (1, 2):
            self.monitors[slot] = SlotMonitor(
                slot,
                current_act=self._act_of(slot),
                current_char=None,
                on_run_start=self._on_run_start,
                on_run_end=self._on_run_end,
            )

        self.scenes = SceneReader(self.monitors, current_get=lambda: self.current)
        self.scanner = LootScanner(self.monitors, self.loot, current_get=lambda: self.current)
        self.store = RunStore(on_change=self._on_store_changed)
        for s in (1, 2):
            self.store.session[s] = db.session_start(s)

        layout.build(self)                     # → self.ui
        self._wire()

        self.painter = Painter(self.ui, {
            "monitors": self.monitors,
            "current": [self.current],         # 用 list 包一层，Painter 跟着变
            "scene_get": self.scenes.get,
            "char_text": self._char_text,
            "items_count": self.scanner.count,
            "store": self.store,
        })

        self._timer = QTimer(self)             # 识别轮询 200ms
        self._timer.timeout.connect(self._tick)
        self._timer.start(200)

        self._ui_timer = QTimer(self)          # 界面重绘 500ms
        self._ui_timer.timeout.connect(self._safe_paint)
        self._ui_timer.start(500)

        self.ui.btn[1].setChecked(True)
        self._refresh_calib_label()
        self._refresh_history()
        self.painter.paint_all()

        # ---------------- 播报客户端 ----------------
        self.board = Broadcaster(getattr(config, "BOARD_URL", ""),
                                token=getattr(config, "BOARD_TOKEN", ""),
                                parent=self)
        self.ui.btn_push.setEnabled(True)   # 始终可点：没配置时点击会闪 ! 并提示
        if not self.board.enabled:
            self.ui.btn_push.setToolTip("未配置播报服务器（config.BOARD_URL 为空）")
        self.ui.btn_push.clicked.connect(self._on_push_click)

        self.board.set_act_provider(self._current_scene)  # ★ 新增这行

    # ==================== 初始化 ====================
    def _act_of(self, slot):
        try:
            last = db.profile_last(slot)
        except Exception:
            last = None
        if last and last.get("act") in scenes.SCENE_ACT.values():
            return last["act"]
        return config.DEFAULT_ACT

    def _norm_act(self, v):
        """把场景名收敛成纯文本。UI/配置里可能是 tuple、dict 或 None。"""
        if v is None:
            return ""
        if isinstance(v, (list, tuple)):
            v = v[0] if v else ""
        elif isinstance(v, dict):
            v = v.get("act") or v.get("name") or ""
        return str(v).strip()[:24]

    def _current_scene(self):
        """给 Broadcaster 用：当前槽位正在刷的图（幕号）。

        current_act 是 int（默认 1 / OCR 覆盖成真实幕号），这里统一收敛成 str，
        否则 broadcaster 里 quote() 会直接抛 TypeError。
        """
        mon = self.monitors.get(self.current)
        return self._norm_act(getattr(mon, "current_act", "") if mon else "")

    def _wire(self):
        ui = self.ui
        for slot, btn in ui.btn.items():
            btn.clicked.connect(lambda _=False, s=slot: self.switch(s))

        ui.act_cal_role.triggered.connect(lambda: self._calibrate("角色选择", config.CHARSELECT_ROIS))
        ui.act_cal_lobby.triggered.connect(lambda: self._calibrate("大厅", config.LOBBY_ROIS))
        ui.act_cal_ingame.triggered.connect(lambda: self._calibrate("游戏内", config.INGAME_ROIS))
        ui.act_learn.triggered.connect(lambda _=False: self._on_learn_shot())

        ui.b_csv.clicked.connect(self._export)
        ui.chk_imp.toggled.connect(lambda _=False: self._refresh_history())

    def _toggle_tools(self):
        self.ui.panel_tools.setVisible(not self.ui.panel_tools.isVisible())

    # ==================== 槽切换 ====================
    def switch(self, slot):
        if slot not in (1, 2):
            return
        self.current = slot
        self.painter.current[0] = slot        # 让 Painter 跟着切
        for s, btn in self.ui.btn.items():
            btn.setChecked(s == slot)
        self.scenes.current = slot
        self.scenes.read(slot, force=True)
        self._refresh_history()
        self.painter.paint_all()
        self._items_sig = None

    # ==================== 轮询 ====================
    def _tick(self):
        self.scenes.current = self.current
        self.painter.current[0] = self.current
        try:
            self._refresh_ignore_names()  # ★ 每轮先同步忽略名单
        except Exception:
            traceback.print_exc()

        for slot, mon in self.monitors.items():
            try:
                mon.poll_once()
            except Exception as e:
                traceback.print_exc()
                print(f"[slot{slot}] poll 异常: {type(e).__name__}: {e}")
            self.scenes.read(slot)  # 放 poll 后面：用的 was_in_game 是当前轮
            self.scanner.tick(slot)

    def _safe_paint(self):
        try:
            self.painter.paint_all()
            self._refresh_items()
        except Exception as e:
            traceback.print_exc()
            print(f"[paint] 异常: {type(e).__name__}: {e}")

    # ==================== 一局的生命周期 ====================
    def _on_run_start(self, slot, act, char, started_at):
        return self.store.start(
            slot, act, char, started_at,
            on_reset=self.scanner.reset)

    def _on_run_end(self, run_id, slot, act, char, duration, frozen_sec):
        self.store.finish(slot, act, char, duration, frozen_sec,
                          items=self.scanner.take(slot), run_id=run_id)

    def _on_store_changed(self):
        self._refresh_history()

    # ==================== 角色显示文本 ====================
    def _char_text(self, slot):
        mon = self.monitors.get(slot)
        if mon:
            if mon.detected_char:
                return mon.detected_char.replace("|", "·")  # 本局：竖线转中点
            last_known = getattr(mon, "last_known_char", None)
            if last_known:
                # 本局还没识别到：沿用上次，但不回 "—"
                return last_known.replace("|", "·") + "（沿用上次）"
        try:
            last = db.profile_last(slot)
        except Exception:
            last = None
        raw = (last or {}).get("char") or ""
        if not raw:
            return "—"

        if mon is not None:
            mon.last_known_char = raw  # ★ 回填，下轮走内存

        name, _, cls = raw.partition("|")  # 沿用：同样拆开
        head = f"{name}·{cls}" if cls else name
        return f"{head}（沿用上次）"
    # ================本局物品============================
    def _refresh_items(self):
        slot = self.current
        items = self.scanner.items(slot)
        sig = (slot, tuple((x.get("name"), x.get("id"), x.get("confidence")) for x in items))
        if sig == self._items_sig:
            return
        self._items_sig = sig

        lay = self.ui.lay_items
        while lay.count():                       # 全清，不留残渣
            it = lay.takeAt(0)
            w = it.widget() if it else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        if not items:
            lb = QLabel("（本局暂无掉落）")
            lb.setStyleSheet("color:#6b7280; padding:6px;")
            lay.addWidget(lb)
        else:
            for x in items:
                card = QFrame()
                card.setObjectName("itemCard")
                card.setFixedHeight(28)
                c_lay = QHBoxLayout(card)
                c_lay.setContentsMargins(6, 2, 6, 2)
                c_lay.setSpacing(6)

                name_lb = QLabel(x["name"])
                name_lb.setObjectName("itemName")
                sub_lb = QLabel(f"OCR {x.get('confidence', 0):.2f}")
                sub_lb.setObjectName("itemSub")

                c_lay.addWidget(name_lb)
                c_lay.addStretch(1)
                c_lay.addWidget(sub_lb)
                self._attach_item_menu(card, slot, x)
                lay.addWidget(card)

        title = f"详细物品 ({len(items)})"
        self.ui.sec_items.title = title          # ★ 必须同步，否则折叠一次标题回退
        arrow = "▾ " if self.ui.sec_items._exp else "▸ "
        self.ui.sec_items.head.setText(arrow + title)

    def _refresh_ignore_names(self):
        """两个 slot 当前/历史的角色名合并后广播给所有 LootDetector。
        双开时同一房间会互相看到对方名条，所以合并后推给全部实例，
        而不是只推自己 slot 的。
        """
        names = set()
        for mon in self.monitors.values():
            for attr in ("detected_char", "last_known_char"):
                v = getattr(mon, attr, None)
                if v:
                    names.add(v.split("|")[0])

        for loot in self.loot.values():          # ★ 走 MainWindow 的字典
            loot.set_ignore_names(names)
    # ==================== 历史明细 ====================
    def _refresh_history(self):
        box = self.ui.lay_hist
        if box is None: return
        while box.count() > 1:
            item = box.takeAt(0)
            w = item.widget()
            if w: w.deleteLater()
        self._row_widgets.clear()

        slot = self.current
        only_imp = self.ui.chk_imp.isChecked()
        runs = self.store.runs(slot, only_important=only_imp)
        total = len(runs)

        title = f"历史明细（{total} 局）" + ("　仅关键物品" if only_imp else "")
        box_hist = self.ui.sec_hist
        box_hist.title = title
        box_hist.head.setText(("▾ " if box_hist._exp else "▸ ") + title)

        if not runs:
            box.insertWidget(0, QLabel("  （这一槽还没有记录）"))
            return
        for r in runs:
            row = RunRow(r)
            self._attach_run_menu(row, r)
            box.insertWidget(box.count() - 1, row)
            self._row_widgets.append(row)

    # ==================== 右键删除 ====================
    @staticmethod
    def _bind_context(widget, popup):
        """控件本身 + 所有子控件都设 CustomContextMenu。

        必须下钻到子控件：QLabel 默认 contextMenuPolicy 是 DefaultContextMenu，
        右键它不会冒泡到父 QFrame，只设 card 是点不到菜单的。
        """
        widget.setContextMenuPolicy(Qt.CustomContextMenu)
        widget.customContextMenuRequested.connect(popup)
        for w in widget.findChildren(QWidget):
            w.setContextMenuPolicy(Qt.CustomContextMenu)
            w.customContextMenuRequested.connect(popup)

    def _attach_item_menu(self, card, slot, item):
        def popup(pos=None, _item=item):
            m = QMenu(card)
            r = min(max(int(_item.get("importance") or 0), 0), 5)
            act_share = m.addAction(
                "📤 分享这一件到播报墙" + ("  " + "★" * r if r else ""))
            act_share.triggered.connect(lambda: self._push_item(_item))
            m.addSeparator()

            act = m.addAction("删除这条掉落")
            act.triggered.connect(lambda: self._delete_item(slot, _item))
            m.popup(QCursor.pos())  # 用光标位置，子控件触发也不偏

        self._bind_context(card, popup)

    def _attach_run_menu(self, row, rec):
        n = len(rec.get("items") or [])

        def popup(pos=None, _rec=rec):
            m = QMenu(row)
            act = m.addAction(f"删除第 {_rec.get('seq')} 局（含 {n} 件掉落）")
            act.triggered.connect(lambda: self._delete_run(_rec))
            m.popup(QCursor.pos())

        self._bind_context(row, popup)

    def _delete_item(self, slot, item):
        """删本局一条掉落：有 db id 的同步删库，否则只删内存。"""
        if slot != self.current:
            return  # 旧槽卡片已失效，忽略
        iid = item.get("id")
        if iid:
            try:
                db.item_delete(iid)
            except Exception:
                traceback.print_exc()
                return
        if not self.scanner.discard(slot, item):
            print(f"[items] discard 未命中：{item.get('name')!r}")
            return
        self._items_sig = None  # ★ 强制重建，否则同名多件不刷新
        self._refresh_items()

    def _delete_run(self, rec):
        """删历史里一整局：runs + run_items 一起清，不可恢复。"""
        n = len(rec.get("items") or [])
        ret = QMessageBox.question(
            self, "删除记录",
            f"确定删除第 {rec.get('seq')} 局？\n"
            f"该局连同 {n} 件掉落会从数据库彻底移除，无法恢复。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        try:
            db.run_discard(rec.get("id"))  # 已 re-export，两表一起删
        except Exception:
            traceback.print_exc()
            return
        self._refresh_history()
        try:
            self.painter.paint_all()  # 统计卡立即跟着变
        except Exception:
            pass

    # ==================== 校准 ====================
    def _current_hwnd(self):
        mon = self.monitors[self.current]
        hwnd = mon.last_hwnd or window.resolve_slot(self.current)
        if hwnd:
            mon.last_hwnd = hwnd
        return hwnd

    def _snapshot(self, slot):
        """实时抓一帧当前客户区，返回 PIL.Image 或 None"""
        mon = self.monitors.get(slot)
        if mon is None:
            return None
        hwnd = mon.last_hwnd or window.resolve_slot(slot)
        if not hwnd:
            return None
        mon.last_hwnd = hwnd
        src = getattr(mon, "src", None)
        if src is None:
            return None
        try:
            _gray, full = src.grab(hwnd)
        except Exception:
            traceback.print_exc()
            return None
        return full

    def _calibrate(self, label, keys):
        """按 config.UI_ROI 的坐标从当前帧裁图，追加存为该 slot 的模板"""
        slot = self.current
        img = self._snapshot(slot)
        if img is None:
            QMessageBox.warning(
                self, f"{label}校准",
                f"slot{slot} 没有可用画面。\n"
                f"请确认游戏已启动、窗口没最小化、没被别的窗口挡住。")
            return
        lines = []
        for k in keys:
            g = roi.crop_roi(img, k)
            if g is None:
                lines.append(f"{k}：坐标越界，跳过")
                continue
            p = roi.save(slot, k, g)
            n = len(roi.list_samples(slot, k))
            lines.append(f"{k} → {os.path.relpath(p, roi.ROOT)}（共 {n} 张）")
        QMessageBox.information(
            self, f"{label}校准（slot{slot}）",
            "\n".join(lines) or "没有可校准的目标")
        self._refresh_calib_label()

    def _refresh_calib_label(self):
        """原来的 lbl_tpl 在新 layout 里已删，改挂到工具按钮的 tooltip"""
        s = self.current
        try:
            done = roi.calibrated_keys(s)
        except Exception:
            done = []
        self.ui.btn_tools.setToolTip(
            f"已校准 slot{s}：{'、'.join(done) if done else '无'}")

    # ==================== 主动学习 ====================
    def _on_learn_shot(self):
        img = self._snapshot(self.current)
        if img is None:
            QMessageBox.warning(
                self, "主动学习",
                f"slot{self.current} 没有可用画面。\n"
                "请确认游戏已启动、窗口没最小化、没被别的窗口挡住。")
            return
        self._cropper = open_cropper(img, self._on_learn_crop)

    def _on_learn_crop(self, crop):
        try:
            pair = split_pairs(self.ocr.read(crop, multi_line=True))
        except Exception as e:
            QMessageBox.warning(self, "OCR 失败", f"{type(e).__name__}: {e}")
            return
        if not pair:
            QMessageBox.information(
                self, "主动学习",
                "这次没识别到文字（可能被空白预检拦了，或置信度低于阈值）。\n"
                "换个框位重试，或稍后直接在对话框里手填。")
            return
        dlg = LearnDialog(pair, loot_keywords.add_keyword, parent=self)
        self._learn = dlg
        dlg.exec()
        self._learn = None

    # ==================== 导出 ====================
    def _export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出记录",
            f"{DATA_DIR}/d2runs_{time.strftime('%Y%m%d_%H%M%S')}.csv",
            "CSV 文件 (*.csv)")
        if not path:
            return
        self.store.export(self.current, path)

    # ==================== 播报墙 ====================
    def _on_push_click(self):
        """右上角 ↗：分享本局最新的一件。想推别的件，右键那件物品卡片。"""
        items = self.scanner.items(self.current)
        if not items:
            btn = self.ui.btn_push
            QToolTip.showText(
                btn.mapToGlobal(btn.rect().bottomLeft()),
                "本局还没有掉落\n想分享别的局，先切到那个槽位", btn, btn.rect(), 2500)
            return
        self._push_item(items[-1])

    def _push_item(self, target, slot=None):
        """把指定物品推到播报墙。右上角 ↗ 和右键菜单共用这一个出口。"""
        if not target:
            return
        slot = self.current if slot is None else slot
        mon = self.monitors.get(slot)
        act = self._norm_act(getattr(mon, "current_act", "") if mon else "")
        try:
            run_sec = int(mon._elapsed()) if (mon and mon.run_start_ts is not None) else 0
        except Exception:
            run_sec = 0

        try:
            ok, msg = self.board.push(
                act=act,
                item=target.get("name") or "",
                rarity=target.get("importance") or 0,
                run_sec=run_sec,
                **self._char_fields(slot),
            )
        except Exception as e:
            traceback.print_exc()
            self._flash_push("!", f"推送异常：{type(e).__name__}")
            return
        if not ok:
            self._flash_push("!", msg)
            print(f"[board] push 未发出: {msg}", flush=True)

    def _char_fields(self, slot):
        """当前角色名 / 职业 / 级别，供推送用。"""
        raw = self._char_text(slot)
        out = {"char_name": "", "char_cls": "", "char_lv": ""}
        if not raw or raw in ("—", "（这一槽还没有记录）"):
            return out
        base = raw.split("（")[0]
        if "·" not in base:
            return out
        name, rest = base.split("·", 1)
        m = re.match(r"(\d+)\s*级\s*(.*)", rest)
        if m:
            out["char_name"] = name.strip()
            out["char_lv"] = m.group(1)
            out["char_cls"] = m.group(2).strip()
        else:
            out["char_name"] = name.strip()
            out["char_cls"] = rest.strip()
        return out

    def on_push_result(self, ok, msg):
        if ok:
            self._flash_push("✓")
        else:
            self._flash_push("!", msg)
            print(f"[board] push 失败: {msg}", flush=True)

    def _flash_push(self, mark, tip=""):
        """箭头临时变成 ✓ / !，1.5 秒后自己恢复，不弹任何框。"""
        btn = self.ui.btn_push
        btn.setText(mark)
        if tip:
            btn.setToolTip(tip)
        QTimer.singleShot(1500, btn, self._restore_push_btn)


    def _restore_push_btn(self):
        btn = self.ui.btn_push
        btn.setText("↗")
        btn.setToolTip("分享本局最新一件到播报墙\n"
                       "想分享其中某一件：右键那件物品")

    def on_snapshot(self, data):
        tk = getattr(self, "ticker", None)

        if data is None:
            print("[board] 断线", flush=True)
            if tk is not None:
                tk.set_stats(None)
            return

        online = data.get("online")
        my_act = str(data.get("my_act") or "").strip()

        same = 0
        for a in data.get("acts") or []:
            if str(a.get("act") or "").strip() == my_act:
                same = int(a.get("n") or 0)
                break

        latest = data.get("latest") or []
        if DEBUG:
            print(f"[board] 在线 {online} · 同图 {same} 人 · 播报 {len(latest)} 条", flush=True)
        if latest:
            it = latest[0]
            if DEBUG:
                print(f"[board] 最新: {it.get('item')} ★{it.get('rarity')} @ {it.get('act')}",flush=True)

        if tk is not None:
            tk.set_stats(online, same, my_act)
            tk.set_items(latest)

    # ==================== 退出 ====================
    def closeEvent(self, ev):
        self._timer.stop()
        self._ui_timer.stop()
        for w in (self._cropper, self._learn):
            if w is not None:
                try:
                    w.close()
                except Exception:
                    pass

        # 先把没落库的局结算掉（finish 内部可能还要用 session_id 兜底建局）
        for slot, mon in self.monitors.items():
            if mon.run_start_ts is not None and not self.store.is_saved(slot):
                try:
                    self.store.finish(slot, mon.current_act, mon._char_for_run(),
                                      mon._elapsed(), mon.paused_total,
                                      items=self.scanner.take(slot),
                                      run_id=mon.run_id)
                except Exception:
                    import traceback
                    traceback.print_exc()

        # 再关会话
        for s in (1, 2):
            db.session_end(self.store.session.get(s))

        super().closeEvent(ev)