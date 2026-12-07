# -*- coding: utf-8 -*-
"""一局的生命周期：开局、落库、统计查询、历史、CSV 导出。

这里不碰任何 Qt 控件；要显示的东西一律通过 on_change 回调
交给 MainWindow 去刷。
"""
import os
import csv
import time

from core import db
from core.config import MIN_RUN_SECONDS, DATA_DIR
from .helpers import fmt, _SUMMARIES, _EMPTY_STATS


class RunStore:
    def __init__(self, on_change=None):
        self.on_change = on_change or (lambda: None)
        self.session = {1: None, 2: None}
        self.saved = {1: True, 2: True}       # 本局是否已落库
        self.last_run = {1: None, 2: None}    # 最近一次落库的 run 信息（兜底用）

    # ==================== 开局 ====================
    def start(self, slot, act, char, started_at, on_reset=None):
        self.saved[slot] = False
        self.last_run[slot] = None            # ← 移到 try 之前
        if on_reset:
            try:                             # ← on_reset 抛异常不能挡住开库
                on_reset(slot)
            except Exception as e:
                print(f"[slot{slot}] on_reset 失败: {type(e).__name__}: {e}")
        try:
            rid = db.start_run(slot=slot, session_id=self.session.get(slot),
                               act=act, char=char, started_at=started_at)
        except Exception as e:
            print(f"[slot{slot}] start_run 失败: {type(e).__name__}: {e}")
            return None
        return rid

    # ==================== 落库 ====================
    def finish(self, slot, act, char, duration, frozen_sec, items,
               run_id=None, started_at=None):
        """返回落库后的 run_id；时长太短且无物品时丢弃并返回 None。"""
        duration = duration or 0.0
        if duration < MIN_RUN_SECONDS and not items:
            print(f"[save][slot{slot}] 时长 {duration:.0f}s 太短且无物品，丢弃")
            self.saved[slot] = True
            self.on_change()
            return None

        started_at = started_at or (time.time() - duration)
        try:
            rid = db.save_run(
                run_id=run_id,
                slot=slot,
                session_id=self.session.get(slot),
                act=act,
                char=char,
                started_at=started_at,
                duration=duration,
                frozen_sec=frozen_sec or 0.0,
                items=items,
            )
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"[save][slot{slot}] 落库失败: {type(e).__name__}: {e}")
            return None

        self.saved[slot] = True
        self.last_run[slot] = {
            "act": act, "char": char, "duration": duration,
            "frozen": frozen_sec or 0.0,
            "started_at": started_at, "items": list(items or []),
        }
        print(f"[save][slot{slot}] 已落库 {len(items or [])} 件物品 "
              f"时长 {fmt(duration)}")
        self.on_change()
        return rid

    def is_saved(self, slot):
        return self.saved.get(slot, True)

    def last_of(self, slot):
        """最近一次落库信息，用于末尾重复触发时的兜底（不重复写库）"""
        return self.last_run.get(slot)

    # ==================== 统计 ====================
    def stats(self, slot):
        """一次性取三套口径统计。

        返回 {kind: {"count","total","avg","frozen"}}，
        kind 即 helpers._SUMMARIES 的 key（session / recent / all）。
        """
        out = {}
        sid = self.session.get(slot)
        for kind, getter in _SUMMARIES:
            try:
                st = getter(slot, sid) or {}
            except Exception as e:
                print(f"[stats] {kind} 取统计失败: {type(e).__name__}: {e}")
                st = {}
            out[kind] = {
                "count": int(st.get("count") or 0),
                "total": float(st.get("total") or 0),
                "avg": float(st.get("avg") or 0),
                "frozen": float(st.get("frozen") or 0),
            }
        return out

    def summary(self, slot, kind):
        """kind ∈ {"session", "recent", "all"} → dict(count/total/avg/frozen)"""
        sid = self.session.get(slot)
        getter = dict(_SUMMARIES).get(kind)
        if not getter:
            return dict(_EMPTY_STATS)
        try:
            return getter(slot, sid) or dict(_EMPTY_STATS)
        except Exception as e:
            print(f"[stats] {kind} 取统计失败: {type(e).__name__}: {e}")
            return dict(_EMPTY_STATS)

    def runs(self, slot, only_important=False):
        try:
            rows = db.runs_of_history(slot) if slot else []
        except Exception as e:
            print(f"[history] 读库失败: {type(e).__name__}: {e}")
            return []
        if only_important:
            rows = [r for r in rows
                    if any((i.get("importance") or 0) >= 2
                           for i in (r.get("items") or []))]
        return rows

    # ==================== 导出 ====================
    def export(self, slot, path=None):
        os.makedirs(DATA_DIR, exist_ok=True)
        rows = self.runs(slot)
        if not path:
            return rows, None

        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["局号", "开始时间", "时长(秒)", "冻结(秒)",
                            "场景", "角色", "物品数", "关键物品"])
                for r in rows:
                    items = r.get("items") or []
                    key = ", ".join(
                        i.get("name", "") for i in items
                        if (i.get("importance") or 0) >= 1)
                    w.writerow([
                        r.get("seq"),
                        time.strftime("%Y-%m-%d %H:%M:%S",
                                      time.localtime(r.get("started_at") or 0)),
                        int(r.get("duration") or 0),
                        int(r.get("frozen_sec") or 0),
                        r.get("act") or "",
                        r.get("char") or "",
                        len(items),
                        key,
                    ])
            print(f"[export] 已导出 {len(rows)} 局 -> {path}")
            return rows, path
        except Exception as e:
            print(f"[export] 写文件失败: {type(e).__name__}: {e}")
            return rows, None