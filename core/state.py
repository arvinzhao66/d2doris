# -*- coding: utf-8 -*-
"""单个实例的监控状态机。每个 slot 一个实例。

安全区（= 一局的边界）有两个：
  1) 角色选择界面 —— act 用当前幕
  2) 大厅界面     —— act 固定为 config.LOBBY_ACT
只要进入其中任意一个，就结算上一局。
"""
import os
import time
import traceback

from core import window, config, character, db
from core.capture import FrameSource
from core.config import DEBUG, CHAR_GAP

DEFAULT_DIFF = "unknown"

class SlotMonitor:
    def __init__(self, slot, current_act, current_char=None,
                 on_run_start=None, on_run_end=None):
        self._dbg_ts = None
        self._dbg_sig = None
        self.slot = slot
        self.current_act = current_act
        self.current_char = current_char      # None = 自动识别

        # on_run_start(slot, act, char, started_at) -> run_id
        # on_run_end(run_id, slot, act, char, duration, frozen_sec)
        self.on_run_start = on_run_start
        self.on_run_end = on_run_end

        # 迟滞状态：True = 当前在安全区（角色选择 或 大厅）
        self.was_in_charselect = False
        self.was_in_game = False  # 游戏内判定的迟滞状态
        self.last_ingame_score = -1.0
        self.in_lobby = False                # 当前安全区具体是哪个（仅用于 UI 显示）
        self.last_hwnd = None
        self.last_frame = None
        self.src = FrameSource(slot)

        self.run_start_ts = None
        self.paused_total = 0.0
        self.pause_start_ts = None
        self.run_id = None
        self.run_frozen_base = 0.0           # 本局开局时的冻结基线（main_window 用）
        self.last_score = -1.0               # 角色选择界面分数

        self.last_lobby_score = -1.0         # 大厅界面分数
        self.detected_diff = None  # 难度，识别到即锁

        self.char_profile = None  # 角色面板详细解析结果
        self.detected_char = None
        self._last_panel_ts = 0.0           # ★ 「角色」面板探测节流
        self._char_locked = False           # ★ 本局是否已拿到真角
        self.last_known_char = None  # ★ 跨局保留：最近一次识别到的角色


    # ---------------- 暂停 / 恢复 ----------------
    def pause(self):
        if self.pause_start_ts is None:
            self.pause_start_ts = time.time()

    def resume(self):
        if self.pause_start_ts is None:
            return
        self.paused_total += time.time() - self.pause_start_ts
        self.pause_start_ts = None

    def _elapsed(self):
        if self.run_start_ts is None:
            return 0.0
        now = time.time()
        paused = self.paused_total
        if self.pause_start_ts is not None:
            paused += now - self.pause_start_ts
        return max(0.0, now - self.run_start_ts - paused)

    def _reset_run(self):
        self.run_start_ts = None
        self.paused_total = 0.0
        self.pause_start_ts = None
        self.run_id = None

    # ---------------- 轮询 ----------------
    def poll_once(self):
        # 1) 找窗口
        hwnd = window.resolve_slot(self.slot, last_hwnd=self.last_hwnd)
        if not hwnd:
            self.last_hwnd = None
            # ★ 只在局内才冻结；没开局时"没窗口"只是未就绪，不是冻结
            if self.run_start_ts is not None:
                self.pause()
            return {"event": "no_window", "slot": self.slot,
                    "paused": self.pause_start_ts is not None,
                    "elapsed": self._elapsed()}
        self.last_hwnd = hwnd

        # 2) 抓帧
        gray, full = self.src.grab(hwnd)
        if gray is None:
            if self.run_start_ts is not None:      # ★ 同上
                self.pause()
            return {"event": "no_frame", "slot": self.slot,
                    "paused": self.pause_start_ts is not None,
                    "elapsed": self._elapsed()}

        # 3) 抓到了，恢复计时
        self.resume()
        self.last_frame = full
        self.src.update_stillness(gray)

        # 4) ROI 局部匹配：角色选择界面 / 大厅界面
        from . import roi as roi_mod
        score_char, key_char = roi_mod.match_any(
            self.slot, config.CHARSELECT_ROIS, full)
        score_lobby, key_lobby = roi_mod.match_any(
            self.slot, config.LOBBY_ROIS, full)
        self.last_score = score_char
        self.last_lobby_score = score_lobby

        score_ingame, key_ingame = roi_mod.match_any(
            self.slot, config.INGAME_ROIS, full)
        self.last_ingame_score = score_ingame



        # 5) 迟滞判定（两个界面各自一组阈值，取"或"）
        if self.was_in_charselect:
            thr = config.ROI_SSIM_EXIT
        else:
            thr = config.ROI_SSIM_ENTER

        in_char = score_char >= thr
        in_lobby = score_lobby >= thr

        in_safe = in_char or in_lobby
        self.in_lobby = (in_lobby and not in_char) if in_safe else False

        g_thr = config.ROI_SSIM_EXIT if self.was_in_game else config.ROI_SSIM_ENTER
        in_game = score_ingame >= g_thr
        self.was_in_game = in_game

        # ---- 诊断：一行说清为什么是/不是安全区 ----
        if DEBUG:
            _now = time.time()
            _sig = (round(score_char, 3), round(score_lobby, 3),
                    round(score_ingame, 3),
                    round(thr, 3), self.was_in_charselect, in_safe)
            if _sig != self._dbg_sig or _now - self._dbg_ts >= 10.0:
                self._dbg_sig = _sig
                self._dbg_ts = _now
                print(f"[poll{self.slot}] char={score_char:.3f}({key_char}) "
                      f"lobby={score_lobby:.3f}({key_lobby}) "
                      f"ingame={score_ingame:.3f}({key_ingame}) "
                      f"thr={thr:.3f} was={self.was_in_charselect} "
                      f"=> char={in_char} lobby={in_lobby} safe={in_safe}",
                      flush=True)

        # 5b) 角色识别：局内探测「角色」面板，拿到真角色就锁死，本局不再探测。
        #
        # 用 not in_safe 而不是 in_game：ingame_mark 若未校准，score_ingame
        # 恒为 0、in_game 恒 False，闸门会永远关着。in_safe 只依赖角色选择/
        # 大厅两组 ROI，缺模板的概率低得多。
        if (not in_safe) and (not self._char_locked):
            now = time.time()
            if now - self._last_panel_ts >= CHAR_GAP:
                self._last_panel_ts = now
                self._try_recognize_char(full)

        event = {
            "event": "no_change",
            "slot": self.slot,
            "score": score_char,
            "score_lobby": score_lobby,
            "hit_key": key_char if in_char else key_lobby,
            "in_charselect": in_safe,
            "in_lobby": self.in_lobby,
            "score_ingame": score_ingame,
            "in_game": in_game,
            "char": self.detected_char,
            "paused": False,
            "elapsed": self._elapsed(),
        }

        # 5c) 冷启动接管：启动时已在游戏内，没有"离开安全区"这个转换
        if (not in_safe) and self.run_start_ts is None and in_game:
            if self._adopt_running():
                event["event"] = "leave_safe"
                event["adopted"] = True
                return event

        # 6) 状态翻转
        if in_safe != self.was_in_charselect:
            if in_safe:
                event["event"] = "enter_safe"  # 进安全区 = 上一局结束
                self._on_enter()
                self._clear_ident()  # ★ 只在这里清一次
            else:
                event["event"] = "leave_safe"  # 离开 = 新一局开始
                self._on_leave()
            self.was_in_charselect = in_safe

        return event

    def _on_enter(self):
        """回到安全区（角色选择 或 大厅）：结算上一局。"""
        if self.run_start_ts is None:
            return
        self.resume()
        duration = self._elapsed()
        frozen = self.paused_total
        run_id = self.run_id
        self._reset_run()
        if self.on_run_end:
            try:
                self.on_run_end(run_id, self.slot, self.current_act,
                                self._char_for_run(), duration, frozen)
            except Exception:
                traceback.print_exc()
                print(f"[slot{self.slot}] on_run_end 失败，本局记录可能未关闭",
                      flush=True)

    def _on_leave(self):
        """离开安全区：开新局。

        注意：不能先把 detected_char 清成 None 再传给 on_run_start，
        否则开局角色恒为 NULL。这里角色用本局 > 内存上次 > 库里上次，
        局内 poll_once 识别到新角色会覆盖 detected_char。
        """
        self._reset_run()
        # 本局若已识别用本局，否则沿用上次识别到的，避免开局角色 NULL
        char = self._char_for_run()          # ★ 三级兜底
        self.char_profile = None
        self.run_start_ts = time.time()
        if self.on_run_start:
            try:
                self.run_id = self.on_run_start(
                    self.slot, self.current_act, char, self.run_start_ts)
            except Exception as e:
                print(f"[slot{self.slot}] on_run_start 失败: "
                      f"{type(e).__name__}: {e}")
                self.run_id = None

    def _adopt_running(self):
        """冷启动接管：已在游戏内，直接开一局。
        char 优先沿用库里上次，可能不是本局真实角色；
        act 用构造时的 current_act，可能不是真实幕数。
        """
        if self.run_start_ts is not None:
            return False
        ts = time.time()
        run_id = None
        if self.on_run_start:
            try:
                run_id = self.on_run_start(
                    self.slot, self.current_act, self._char_for_run(), ts)
            except Exception as e:
                print(f"[slot{self.slot}] 接管开局失败: "
                      f"{type(e).__name__}: {e}")
                return False
        self._reset_run()
        self.char_profile = None
        self.run_start_ts = ts
        self.run_id = run_id
        self.paused_total = 0.0
        self.pause_start_ts = None
        print(f"[slot{self.slot}] 冷启动接管：已在游戏内，开始计时")
        return True

    def _clear_ident(self):
        """回到大厅/角色选择界面时清空，下一局重新识别。"""
        self.detected_char = None
        self.detected_diff = None
        self._char_locked = False          # ★
        self._last_panel_ts = 0.0          # ★
        self.char_profile = None

    def _try_recognize_char(self, full):
        """探测「角色」面板：命中就识别、锁定。

        面板没开时 recognize 返回 None，这是常态，不打日志。
        面板开了但名字没读出来，也不锁，下一轮（CHAR_GAP 后）继续。
        """
        try:
            info = character.recognize(full)
        except Exception:
            traceback.print_exc()
            print(f"[slot{self.slot}] character.recognize 异常", flush=True)
            return

        if not info:
            return

        try:
            character.print_info(info)
        except Exception:
            traceback.print_exc()
        name = (info.get("name") or "").strip()
        cls = (info.get("char_class") or "").strip()
        level = info.get("level")

        if not name:
            print(f"[slot{self.slot}] 面板已开但名字未读出，下一轮重试",
                  flush=True)
            return

        # 职业和等级合并成一段标签，存进 char 的竖线后半段：
        #   Doris|91级巫师
        # 这样 profile_last 只读 char 一个字段就带出等级，
        # 不用给 runs 表加 level 列，也不用改 _char_text。
        # 两者都缺（只认出名字）就不带竖线，退回纯名字。
        if cls and level:
            tag = f"{level}级{cls}"
        else:
            tag = cls or (f"{level}级" if level else "")

        self.char_profile = info
        self.detected_char = f"{name}|{tag}" if tag else name
        self.last_known_char = self.detected_char
        self._char_locked = True

        # 局内才识别到时，把开局写空的 char 补回去
        if self.run_id is not None:
            try:
                db.run_set_char(self.run_id, self.detected_char)
            except Exception:
                traceback.print_exc()

        print(f"[slot{self.slot}] 角色锁定: {self.detected_char}", flush=True)

    def _char_for_run(self):
        """本局该记什么角色：本局 > 内存上次 > 库里上次，都没有才 None。"""
        if self.detected_char:
            return self.detected_char
        if self.last_known_char:
            return self.last_known_char
        try:
            last = db.profile_last(self.slot)
        except Exception:
            return None
        return (last or {}).get("char") or None