# -*- coding: utf-8 -*-
"""可视化 UI_ROI_RAW 裁剪框，跑一次看框在哪"""
import os
from PIL import ImageDraw
from core.config import UI_ROI, DATA_DIR
from core.capture import FrameSource
from core import window, character
from PIL import ImageFont

# 字体：优先用系统雅黑，找不到就退回默认（默认太小）
try:
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 32)
except Exception:
    font = ImageFont.load_default()

slot = 2
hwnd = window.resolve_slot(slot)
if not hwnd:
    print("找不到窗口，先开游戏")
    raise SystemExit

src = FrameSource(slot)
_, full = src.grab(hwnd)
if full is None:
    print("抓帧失败（最小化 / 独占全屏？）")
    raise SystemExit

W, H = full.size
print(f"截图尺寸: {W} x {H}")

draw = ImageDraw.Draw(full)
colors = {"scene_name": "red", "difficulty": "lime"}
for key, (x1, y1, x2, y2) in UI_ROI.items():
    box = (int(x1 * W), int(y1 * H), int(x2 * W), int(y2 * H))
    txt = character._read(full,key)
    print(f"{key:12s} 像素 {box}: {txt}")
    color = colors.get(key, "yellow")
    draw.rectangle(box, outline=color, width=4)
    # 2) 在框左上角外侧写 key（往上偏 36px，避免压住文字）
    tx, ty = box[0], max(0, box[1] - 36)
    # 描边：先黑后彩，深色背景也能看清
    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
        draw.text((tx + dx, ty + dy), key, font=font, fill="black")
    draw.text((tx, ty), key, font=font, fill=color)

out = os.path.join(DATA_DIR, f"debug_roi_{slot}.png")
full.save(out)
print(f"\n已保存: {out}")

_, full = src.grab(hwnd)
if full is None:
    print("抓帧失败（最小化 / 独占全屏？）")
    raise SystemExit

W, H = full.size
print(f"截图尺寸: {W} x {H}")