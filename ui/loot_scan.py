# -*- coding: utf-8 -*-
"""物品扫描：scan() 只判定不保存，命中的物品在这里按槽累积，
落库时由 RunStore 取走。"""
import time

from core.config import LOOT_GAP_CUR, LOOT_GAP_BG


class LootScanner:
    def __init__(self, monitors, loot_map, current_get=None):
        self.monitors = monitors
        self.loot = loot_map                  # slot -> LootDetector
        self.current_get = current_get or (lambda: 1)
        self.pending = {}
        self.last_ts = {}

    # ---------- 每轮调用 ----------
    def tick(self, slot):
        mon = self.monitors[slot]
        if mon.run_start_ts is None:
            return
        if mon.was_in_charselect or not mon.was_in_game:
            return                      # 大厅/角色选择/退到菜单一律不扫
        now = time.time()
        gap = LOOT_GAP_CUR if slot == self.current_get() else LOOT_GAP_BG
        if now - self.last_ts.get(slot, 0.0) < gap:
            return
        self.last_ts[slot] = now

        full = getattr(mon, "last_frame", None)
        if full is None:
            return
        try:
            hits = self.loot[slot].scan(full) or []
        except Exception as e:
            print(f"[loot][slot{slot}] scan 异常: {type(e).__name__}: {e}")
            return

        buf = self.pending.setdefault(slot, [])
        for name, imp, rar, conf, method in hits:
            buf.append({
                "name": name,
                "importance": imp,
                "rarity": rar,
                "confidence": conf,
                "method": method,
            })
            if imp >= 2:
                print(f"[loot][slot{slot}] ★★ {name} ({method} {conf:.2f})")

    # ---------- 开局 / 落库 ----------
    def reset(self, slot=None):
        for s in ((1, 2) if slot is None else (slot,)):
            self.pending[s] = []
            self.last_ts[s] = 0.0
            try:
                self.loot[s].reset_run()
            except Exception as e:
                print(f"[loot][slot{s}] reset_run 失败: {e}")

    def take(self, slot):
        items = list(self.pending.get(slot) or [])
        self.pending[slot] = []
        return items

    def count(self, slot):
        return len(self.pending.get(slot) or [])

    def items(self, slot):
        """本局当前已扫描到的物品（副本，供 UI 渲染）。"""
        return list(self.pending.get(slot) or [])

    def discard(self, slot, target):
        """从本局掉落里移除一条（对象身份匹配，非按名字）。

        必须直接操作 self.pending[slot]：items() 返回的是副本，
        在副本上 del 不会影响真实累积队列。
        """
        bucket = self.pending.get(slot)
        if not bucket:
            return False
        for i, it in enumerate(bucket):
            if it is target:
                del bucket[i]
                return True
        return False