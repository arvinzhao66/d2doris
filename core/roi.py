# -*- coding: utf-8 -*-
"""
ROI 局部匹配：按归一化坐标从完整截图里裁一块，缩放后算 SSIM。

和原来的整帧匹配比：
  + 只比静态 UI（按钮 / 标题框），背景火焰动画、角色切换、聊天滚动都不影响
  + 模板可以一个 ROI 存多张（不同 slot 的 DPI/亮度差异）
  - 区域小，SSIM 绝对值比整帧低，阈值要重新标
"""
import os
import re
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity as ssim

from .config import TEMPLATE_DIR, UI_ROI

ROOT = os.path.join(TEMPLATE_DIR, "roi")
EXTS = (".png", ".jpg", ".jpeg")
_ILLEGAL = re.compile(r'[\\/:*?"<>|]')

# 统一归一化尺寸：裁出来的小块缩到这个尺寸再比
ROI_W, ROI_H = 128, 48


def _safe(name):
    return _ILLEGAL.sub("_", str(name).strip()).strip(". ")


def crop_roi(full_img, key):
    """
    full_img: PIL.Image（客户区原尺寸截图）
    key:      UI_ROI 里的键名
    返回 np.uint8 灰度数组 (ROI_H, ROI_W)，找不到 key 返回 None
    """
    box = UI_ROI.get(key)
    if box is None or full_img is None:
        return None
    W, H = full_img.size
    x1, y1 = max(0, int(box[0] * W)), max(0, int(box[1] * H))
    x2, y2 = min(W, int(box[2] * W)), min(H, int(box[3] * H))
    if x2 <= x1 or y2 <= y1:
        return None
    small = full_img.crop((x1, y1, x2, y2)).convert("L").resize(
        (ROI_W, ROI_H), Image.BILINEAR)
    return np.asarray(small, dtype=np.uint8)


# ---------------- 模板持久化 ----------------
def _dir_for(slot, key):
    # 优先 slot 专属，缺失则回落到公共目录，保证双开不再因缺模板全灭
    d = os.path.join(ROOT, f"slot{slot}", _safe(key))
    if os.path.isdir(d) and os.listdir(d):
        return d
    d2 = os.path.join(ROOT, "common", _safe(key))
    if os.path.isdir(d2) and os.listdir(d2):
        return d2
    return d

def save(slot, key, roi_gray):
    """追加保存一张 ROI 模板，返回路径"""
    d = _dir_for(slot, key)
    os.makedirs(d, exist_ok=True)
    nums = [int(f[:-4]) for f in os.listdir(d)
            if f.lower().endswith(".png") and f[:-4].isdigit()]
    idx = (max(nums) + 1) if nums else 1
    path = os.path.join(d, f"{idx:03d}.png")
    Image.fromarray(roi_gray).save(path)
    return path


def list_samples(slot, key):
    d = _dir_for(slot, key)
    if not os.path.isdir(d):
        return []
    return [os.path.join(d, f) for f in sorted(os.listdir(d))
            if f.lower().endswith(EXTS)]


def clear(slot, key):
    import shutil
    d = _dir_for(slot, key)
    if os.path.isdir(d):
        shutil.rmtree(d)


def _load(path):
    img = Image.open(path).convert("L")
    if img.size != (ROI_W, ROI_H):
        img = img.resize((ROI_W, ROI_H), Image.BILINEAR)
    return np.asarray(img, dtype=np.uint8)


def match_one(slot, key, roi_gray):
    """单个 ROI 对已存模板取最高分，返回 (score, path)。无模板返回 (-1, None)"""
    if roi_gray is None:
        return -1.0, None
    best, best_p = -1.0, None
    for p in list_samples(slot, key):
        tpl = _load(p)
        if tpl.shape != roi_gray.shape:
            continue
        s = ssim(roi_gray, tpl, data_range=255)
        if s > best:
            best, best_p = s, p
    return best, best_p


def match_any(slot, keys, full_img):
    """多个 ROI 里取最高分，返回 (best_score, best_key)"""
    best, best_key = -1.0, None
    for k in keys:
        g = crop_roi(full_img, k)
        s, _ = match_one(slot, k, g)
        if s > best:
            best, best_key = s, k
    return best, best_key


def calibrated_keys(slot):
    """该 slot 已校准过哪些 ROI"""
    base = os.path.join(ROOT, f"slot{slot}")
    if not os.path.isdir(base):
        return []
    return sorted([d for d in os.listdir(base)
                   if os.path.isdir(os.path.join(base, d))
                   and list_samples(slot, d)])

def crop_raw(full_img, key):
    """原尺寸裁剪（不缩放），给 OCR 用。找不到 key 返回 None"""
    from .config import UI_ROI
    box = UI_ROI.get(key)
    if box is None or full_img is None:
        return None
    W, H = full_img.size
    x1, y1 = max(0, int(box[0] * W)), max(0, int(box[1] * H))
    x2, y2 = min(W, int(box[2] * W)), min(H, int(box[3] * H))
    if x2 <= x1 or y2 <= y1:
        return None
    return full_img.crop((x1, y1, x2, y2)).convert("L")