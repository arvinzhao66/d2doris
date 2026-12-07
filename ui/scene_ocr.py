# -*- coding: utf-8 -*-
"""场景名 / 难度 OCR。每个槽独立缓存，当前槽 3 秒一次，后台槽 10 秒一次。"""
import time

from core import config, ocr, scenes
from .helpers import clean_scene, _UNKNOWN_SCENE
from core.config import SCENE_GAP_CUR, SCENE_GAP_BG


class SceneReader:
    def __init__(self, monitors, current_get=None):
        self.monitors = monitors
        self.current_get = current_get or (lambda: 1)
        self.cache = {}
        self.last_ts = {1: 0.0, 2: 0.0}

    def get(self, slot):
        return self.cache.get(slot, _UNKNOWN_SCENE)

    def read(self, slot, force=False):
        now = time.time()
        gap = SCENE_GAP_CUR if slot == self.current_get() else SCENE_GAP_BG
        if not force and now - self.last_ts.get(slot, 0.0) < gap:
            return
        self.last_ts[slot] = now

        mon = self.monitors[slot]
        full = getattr(mon, "last_frame", None)
        if full is None:
            return

        try:
            from core import roi as roi_mod
            scene_txt = clean_scene(
                ocr.read_text(roi_mod.crop_raw(full, "scene_name"),tag="scene"))
            # 难度：只在游戏内、且还没锁定时读一次
            if mon.detected_diff is None and mon.was_in_game:
                diff_txt = ocr.read_text(roi_mod.crop_raw(full, "difficulty"),tag="difficulty")
                d = next((d for d in config.DIFFICULTIES if d in diff_txt),None)
                if d:
                    mon.detected_diff = d
                    print(f"[scene][slot{slot}] 难度锁定: {d}")
        except Exception as e:
            print(f"[scene][slot{slot}] OCR 异常: {type(e).__name__}: {e}")
            return

        act = next((v for k, v in scenes.SCENE_ACT.items()
                    if k and k in scene_txt), None)
        act_txt = f"第{act}幕-{scene_txt}" if act else (scene_txt or "未知")
        self.cache[slot] = (act_txt, mon.detected_diff or "未知")
        if act:
            mon.current_act = act