import time
from unittest import TestCase
import os

import numpy as np
from PIL import ImageDraw, ImageFont
from core.config import DATA_DIR, LOOT_REGIONS
from core.capture import FrameSource
from core import window, ocr

from core.loot_detector import LootDetector

slot=1
loot_detector = LootDetector()
src = FrameSource(slot)

class test_loot_detector(TestCase):
    def test_scan(self):
        try:
            font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 32)
        except Exception:
            font = ImageFont.load_default()

        hwnd = window.resolve_slot(slot)
        if not hwnd:
            self.skipTest("找不到窗口，先开游戏")

        _, full = src.grab(hwnd)
        if full is None:
            self.skipTest("抓帧失败（最小化 / 独占全屏？）")

        W, H = full.size
        print(f"截图尺寸: {W} x {H}")

        hits = loot_detector.scan(full)

        for name, imp, rar, conf, method in hits:
            if imp >= 2:
                print(f"[loot][slot{slot}] ★★ {name} ({method} {conf:.2f})")

        # ---- 画框：按 list 遍历 ----
        draw = ImageDraw.Draw(full)
        for reg in LOOT_REGIONS:
            name = reg.get("name", "?")
            try:
                bx1 = int(round(float(reg["x1"]) * W))
                by1 = int(round(float(reg["y1"]) * H))
                bx2 = int(round(float(reg["x2"]) * W))
                by2 = int(round(float(reg["y2"]) * H))
            except (KeyError, TypeError, ValueError):
                print(f"[skip] 无效区域: {reg}")
                continue

            bx1, bx2 = sorted((max(0, bx1), min(W - 1, bx2)))
            by1, by2 = sorted((max(0, by1), min(H - 1, by2)))
            if bx2 - bx1 < 2 or by2 - by1 < 2:
                continue

            box = (bx1, by1, bx2, by2)
            draw.rectangle(box, outline="yellow", width=4)

            tx, ty = bx1, max(0, by1 - 36)
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                draw.text((tx + dx, ty + dy), name, font=font, fill="black")
            draw.text((tx, ty), name, font=font, fill="yellow")

        out = os.path.join(DATA_DIR, "debug_loot_detector.png")
        full.save(out)
        print(f"\n已保存: {out}")


    def test_convert_cost(self):
        hwnd = window.resolve_slot(1)
        if not hwnd:
            self.skipTest("找不到窗口")
        src = FrameSource(1)
        _, full = src.grab(hwnd)
        if full is None:
            self.skipTest("抓帧失败")
        print(f"\nmode={full.mode}")
        for m in ("RGB", "L"):
            t = time.perf_counter()
            for _ in range(50):
                full.convert(m)
            print(f"convert('{m}') {(time.perf_counter() - t) / 50 * 1000:.2f} ms")

    def test_convert_vs_cvtcolor(self):
        hwnd = window.resolve_slot(1)
        if not hwnd:
            self.skipTest("找不到窗口")
        src = FrameSource(1)
        _, full = src.grab(hwnd)
        if full is None:
            self.skipTest("抓帧失败")
        W, H = full.size
        crop = full.crop((int(.25 * W), int(.20 * H), int(.75 * W), int(.80 * H)))
        print(f"\ncrop={crop.width}x{crop.height} mode={crop.mode}")

        n = 50
        import numpy as np, cv2
        arr = np.asarray(crop)  # 一次取视图

        t = time.perf_counter()
        for _ in range(n): crop.convert("RGB")
        t_pil_rgb = (time.perf_counter() - t) / n * 1000

        t = time.perf_counter()
        for _ in range(n): crop.convert("L")
        t_pil_l = (time.perf_counter() - t) / n * 1000

        t = time.perf_counter()
        for _ in range(n): np.asarray(crop)
        t_asarray = (time.perf_counter() - t) / n * 1000

        t = time.perf_counter()
        for _ in range(n): cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        t_cv = (time.perf_counter() - t) / n * 1000

        print(f"PIL convert('RGB') {t_pil_rgb:.2f} | convert('L') {t_pil_l:.2f} | "
              f"np.asarray {t_asarray:.2f} | cv2.cvtColor {t_cv:.2f} ms")

    def test_classify_sanity(self):
        from core.loot_keywords import classify
        for s in ["放血者", "角斗短剑", "佐德符文#33", "瑟符文#29", "无瑕的紫宝石"]:
            print(f"{s} -> {classify(s)}")

    def test_prep_pipeline(self):
        """对比四种预检预处理路线的实际成本"""
        from PIL import Image
        import numpy as np, cv2
        hwnd = window.resolve_slot(1)
        if not hwnd:
            self.skipTest("找不到窗口")
        src = FrameSource(1)
        _, full = src.grab(hwnd)
        if full is None:
            self.skipTest("抓帧失败")
        W, H = full.size
        crop = full.crop((int(.25 * W), int(.20 * H), int(.75 * W), int(.80 * H)))
        tw, th = 211, 190
        n = 50
        print(f"\ncrop={crop.width}x{crop.height} -> {tw}x{th}")

        def bench(label, fn):
            t = time.perf_counter()
            for _ in range(n):
                fn()
            print(f"{label:<38} {(time.perf_counter() - t) / n * 1000:>6.2f} ms")

        bench("A 现版 cv2: asarray+cvtColor+resize",
              lambda: cv2.resize(
                  cv2.cvtColor(np.asarray(crop), cv2.COLOR_RGB2GRAY),
                  (tw, th), interpolation=cv2.INTER_AREA))

        bench("B 先缩: resize(BOX)+convert(L)+asarray",
              lambda: np.asarray(crop.resize((tw, th), Image.BOX).convert("L")))

        bench("B2 先缩: resize(BILINEAR)+convert(L)+asarray",
              lambda: np.asarray(crop.resize((tw, th), Image.BILINEAR).convert("L")))

        bench("C 先灰: convert(L)+resize(BOX)+asarray",
              lambda: np.asarray(crop.convert("L").resize((tw, th), Image.BOX)))

    def test_region_sizes(self):
        from core.config import LOOT_REGIONS
        W, H = 1920, 1080  # 换成你实际截图尺寸
        print()
        for reg in LOOT_REGIONS:
            x1 = int(round(reg["x1"] * W));
            y1 = int(round(reg["y1"] * H))
            x2 = int(round(reg["x2"] * W));
            y2 = int(round(reg["y2"] * H))
            px = (x2 - x1) * (y2 - y1)
            print(f"{reg.get('name', '?'):<10} {x2 - x1:>4}x{y2 - y1:<4} "
                  f"{px:>8} px  {'✅ 不缩' if px <= 40000 else '❌ resize 1.5ms'}")

    def test_blank_probe(self):
        hwnd = window.resolve_slot(slot)
        if not hwnd:
            self.skipTest("找不到窗口")
        _, full = src.grab(hwnd)
        if full is None:
            self.skipTest("抓帧失败")
        W, H = full.size
        crop = full.crop((int(.25 * W), int(.20 * H), int(.75 * W), int(.80 * H)))
        g = ocr._prep_gray(crop)
        med = int(np.median(g))
        d = np.abs(np.subtract(g, med, dtype=np.int16))
        print(f"\nstd={g.std():.2f}  ink={(d > 18).mean():.5f}  "
              f"(阈值 std<{ocr._EMPTY_STD} / ink<{ocr._EMPTY_INK})")