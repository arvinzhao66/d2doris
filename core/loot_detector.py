# -*- coding: utf-8 -*-
"""物品识别调度器：把一帧截图变成命中列表。

三层结构（越往上越准，越往下越省）：
  L1 OCR 读地面名条 / 掉落弹窗     —— core.ocr.OCR

本模块只负责「按区域调度 + 局内去重 + 静止帧跳检」，具体算法都在上面三个模块里。
"""
import logging
import time

import numpy as np
from PIL import Image

from .config import LOOT_REGIONS
from .ocr import OCR, split_pairs
from .loot_keywords import classify,clean_display

GONE_SEC = 2.5           # 连续这么久没再看到 → 认为已捡走/已消失，允许重新上报

THUMB_SIZE = (32, 32)    # 帧间差分缩略图尺寸
THUMB_DIFF_MIN = 12      # 单格灰度差超过它才算这一格「变了」（抗压缩/抖动噪声）
THUMB_CHANGED_MIN = 4    # 至少这么多格变化才算画面变了，否则静止跳检
EMPTY_RUN_MIN = 4        # 该区域连续这么多次无判定结果后，才允许静止跳检

class LootDetector:
    def __init__(self, ocr=None):
        self.ocr = ocr if ocr is not None else OCR()
        self.log = logging.getLogger("loot.detector")
        self.seen_this_run = {}   # (name, rar) -> 最近一次命中时间
        self._thumb = {}          # rname -> 32×32 float32 灰度缩略图
        self._empty_run = {}      # rname -> 连续无判定结果次数
        self._empty_run = {}
        self.ignore_names = set()  # ★ 在场角色名，排除名条误报

    def reset_run(self):
        """换局/换角色时调用：去重与跳检状态全部作废。"""
        self.seen_this_run.clear()
        self._thumb.clear()
        self._empty_run.clear()

    @staticmethod
    def _thumb_of(crop):
        """把 crop 压成缩略图供帧间差分用；失败返回 None（不影响主流程）。

        差分值偏低会被误判「画面未变」→ 漏检。BOX 是面积平均，
        每个像素代表源块均值，名条出现必然改变至少若干格。

        先 resize 再 convert("L")：灰度化在 32×32 上做，比在全图上省 1.4ms。
        """
        try:
            return np.asarray(
                crop.resize(THUMB_SIZE, Image.BOX).convert("L"),
                dtype=np.float32)
        except Exception:
            return None

    def scan(self, full_img):
        """对一帧完整客户区截图做物品扫描。

        Returns
        -------
        [(name, importance, rarity, confidence, method), ...]
        """
        if full_img is None:
            return []

        W, H = full_img.size
        out = []

        # 1) 本轮开始前，先释放「已经看不见」的物品
        now = time.time()
        for k, ts in list(self.seen_this_run.items()):
            if now - ts > GONE_SEC:
                del self.seen_this_run[k]
                self.log.debug("[loot] 已消失，解除去重 %r", k)

        for reg in LOOT_REGIONS:
            try:
                x1 = int(round(float(reg["x1"]) * W))
                y1 = int(round(float(reg["y1"]) * H))
                x2 = int(round(float(reg["x2"]) * W))
                y2 = int(round(float(reg["y2"]) * H))
            except (KeyError, TypeError, ValueError) as e:
                self.log.warning("[loot] LOOT_REGIONS 项无效 %r: %s", reg, e)
                continue
            rname = reg.get("name", "?")

            x1, x2 = sorted((max(0, x1), min(W, x2)))
            y1, y2 = sorted((max(0, y1), min(H, y2)))
            if x2 <= x1 or y2 <= y1:
                self.log.debug("[loot] 区域为空，跳过 %s: %r", rname, reg)
                continue

            try:
                crop = full_img.crop((x1, y1, x2, y2))
            except Exception as e:
                self.log.debug("[loot] 裁剪失败 %s: %s", rname, e)
                continue

            # 2) 帧间差分：画面未变 + 该区域连续多次无判定结果 → 跳过 OCR。
            #    按「变化格数」判，不用平均差：32×32 下一个小名条只占几格，
            #    平均差会被 1024 格稀释到阈值以下，漏掉符文/宝石这类小件。
            cur = self._thumb_of(crop)
            if cur is not None:
                prev = self._thumb.get(rname)
                self._thumb[rname] = cur
                if (prev is not None
                        and self._empty_run.get(rname, 0) >= EMPTY_RUN_MIN
                        and int((np.abs(cur - prev) > THUMB_DIFF_MIN).sum())
                            < THUMB_CHANGED_MIN):
                    continue

            lines = split_pairs(self.ocr.read(crop))
            if not lines:
                self._empty_run[rname] = self._empty_run.get(rname, 0) + 1
                continue

            judged = []
            has_rune = False
            for text, conf in lines:
                if self._is_player_name(text):
                    self.log.debug("[loot] 跳过玩家名条 %r", text)
                    continue
                name, imp, rar = classify(text)
                if imp <= 0:
                    continue
                if rar == "rune":
                    has_rune = True
                judged.append((name, imp, rar, conf))

            if has_rune:
                judged = [x for x in judged if x[2] != "gem"]
            if not judged:
                # 有噪声文本但没判出物品，同样计入「空」，否则跳检永远不启用
                self._empty_run[rname] = self._empty_run.get(rname, 0) + 1
                continue

            self._empty_run[rname] = 0

            now = time.time()
            for name, imp, rar, conf in judged:
                key = (name, rar)
                if key in self.seen_this_run:
                    self.seen_this_run[key] = now  # 还在屏幕上 → 续期，不重复报
                    continue
                self.seen_this_run[key] = now
                out.append((name, imp, rar, round(float(conf), 3), "ocr"))
                self.log.info("[loot] 命中 %s (imp=%d, %s, region=%s)",
                              name, imp, rar, rname)
        return out

    def set_ignore_names(self, names):
        """设置要忽略的玩家角色名。跨局有效，不随 reset_run 清空。

        双开时两个实例的角色名都要传进来：同一房间会互相看到对方名条。
        """
        s = {clean_display(n) for n in (names or ()) if n}
        if s != self.ignore_names:
            self.ignore_names = s
            self.log.debug("[loot] ignore_names=%r", s)

    def _is_player_name(self, text):
        """输入文本是否包含当前在场角色名（容忍各种后缀和场景前缀）。"""
        names = self.ignore_names
        if not names:
            return False
        t = clean_display(text)
        if not t:
            return False

        for n in names:
            if not n:
                continue
            if t == n:
                return True
            if len(n) >= 3 and n in t:
                self.log.debug("[loot] 跳过玩家名条 text=%r clean=%r names=%r", text, t, names)
                return True
        return False
