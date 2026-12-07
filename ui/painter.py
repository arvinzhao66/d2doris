# -*- coding: utf-8 -*-
"""唯一的"写控件"模块。MainWindow 把数据算好丢进来，这里负责 setText。
layout.py 改了字段名，只改这个文件。"""
import time

from .helpers import fmt, _short, STATE_COLORS, _EMPTY_STATS


class Painter:
    def __init__(self, ui, helpers):
        self.ui = ui
        # helpers 提供取数闭包，避免 Painter 反向依赖 MainWindow
        self.scene_get = helpers["scene_get"]        # slot -> (act_txt, diff)
        self.char_text = helpers["char_text"]        # slot -> str
        self.monitors = helpers["monitors"]
        self.current = helpers["current"]            # 可变对象：helpers["current"][0]
        self.store = helpers["store"]
        self.items_count = helpers["items_count"]    # slot -> int

    # ==================== 主入口 ====================
    def paint_all(self):
        self.paint_status()
        self.paint_stats()
        self.paint_items()

    # ==================== 左块：状态灯 + 4 行现场信息 ====================
    def paint_status(self):
        ui = self.ui
        slot = self.current[0]
        mon = self.monitors[slot]

        # 判定顺序很重要：安全区 > 局内 > 未就绪。
        # 旧代码把 pause_start_ts 排最前，"程序开着游戏没开"也显示"已冻结"。
        if mon.was_in_charselect:
            state = "大厅" if mon.in_lobby else "角色选择"
        elif mon.run_start_ts is not None:
            state = "已冻结" if mon.pause_start_ts is not None else "游戏中"
        else:
            state = "未就绪"

        color = STATE_COLORS.get(state, "#888888")
        ui.lamp.setStyleSheet(f"color:{color};font-size:13px;")
        ui.v_sta.setText(state)

        elapsed = mon._elapsed()
        frozen = self._frozen_of(mon)
        cur_txt = f"{fmt(elapsed)} | {fmt(frozen)}"
        ui.v_cur.setText(cur_txt)
        ui.v_cur.setToolTip(f"游戏 {fmt(elapsed)}　冻结 {fmt(frozen)}")

        char_txt = self.char_text(slot)
        ui.v_char.setText(_short(char_txt))
        ui.v_char.setToolTip(char_txt)

        act_txt, diff = self.scene_get(slot)
        scn_txt = f"{act_txt} | {diff}"
        ui.v_scn.setText(_short(scn_txt, 22))
        ui.v_scn.setToolTip(scn_txt)

        # 顶部进程行：窗口没找到时给个显眼提示
        if mon.last_hwnd:
            ui.lbl_proc.setText(f"slot{slot} · 已连接窗口")
        else:
            ui.lbl_proc.setText(f"⚠ slot{slot} 未找到游戏窗口")

    @staticmethod
    def _frozen_of(mon):
        """本局冻结秒数 = 累计 - 本局开局基线；冻结进行中要实时补当前段"""
        if mon.run_start_ts is None:
            return 0.0
        total = mon.paused_total or 0.0
        if mon.pause_start_ts is not None:
            total += time.time() - mon.pause_start_ts
        return max(0.0, total - (mon.run_frozen_base or 0.0))

    # ==================== 右块：三套口径统计表 ====================
    def paint_stats(self):
        slot = self.current[0]
        allstats = self.store.stats(slot)
        for key, row in (self.ui.stat_rows or {}).items():
            st = allstats.get(key) or _EMPTY_STATS
            cells = row.get("cells") or {}
            if 1 in cells:
                cells[1].setText(str(int(st.get("count") or 0)))
            if 2 in cells:
                cells[2].setText(fmt(st.get("total")))
            if 3 in cells:
                cells[3].setText(fmt(st.get("avg")))
            if 4 in cells:
                cells[4].setText(fmt(st.get("frozen")))

    # ==================== 本局物品折叠区 ====================
    def paint_items(self):
        ui = self.ui
        slot = self.current[0]
        n = self.items_count(slot)
        ui.sec_items.head.setText(f"本局物品 ({n})")