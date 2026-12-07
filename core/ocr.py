# -*- coding: utf-8 -*-
"""OCR 统一入口：引擎加载 + 空白预检 + 可用性降级 + 置信度过滤。

引擎模型缺失时降级为 available=False，调用方按空结果走，
不因为缺个 onnx 就把整个程序带崩。

预检尺寸一律由输入图自身宽高比在运行时算出（_prep_gray）：
只要写死 (W, H)，窗口分辨率或 LOOT_REGIONS 一变就会把字形压扁、
阈值随之失真——960×864 被压成 4:3 就是这个原因。
"""
import os
import threading
import time

import cv2
from PIL import Image
import numpy as np

from .config import MODEL_DIR, OCR_ENABLED, OCR_MIN_CONF

_reader_line = None
_reader_block = None
_lock = threading.Lock()

_EMPTY_STD = 5.0          # 全局标准差低于它 → 纯色/黑屏/加载白屏，判空白
HAS_TEXT_MIN = 0.009      # 顶帽亮细节占比：空 0.0064 / 暗金 0.0128 / 符文 0.0158

_BLANK_TARGET_PX = 40000  # 预检目标像素数（唯一定标入口）：同时约束成本与平滑程度

_tick_cnt = {}
_tick_ts = 0.0


def _prep_gray(img, target_px=_BLANK_TARGET_PX):
    """等比缩到预检尺寸，返回 uint8 连续灰度数组；无法处理返回 None。

    顺序刻意如此：先 PIL resize 到小尺寸，再 convert("L")，最后取 numpy。
    反过来的话，convert("L") 和 np.asarray 都要在 960×864 全图上做——
    np.asarray 走 PIL 的 __array_interface__，每次 tobytes() 整图复制，
    实测 4.15ms，是全流程最大头。缩到 4 万像素后只剩 0.3ms。

    resize 用 Image.BOX：缩小时即面积平均，与 cv2.INTER_AREA 等价；
    BILINEAR 无预低通、慢 1.75ms 且有 aliasing，不用。
    """
    try:
        w, h = img.size
        if w < 16 or h < 8:
            return None
        scale = min(1.0, (target_px / float(w * h)) ** 0.5)
        small = img if scale >= 1.0 else img.resize(
            (max(8, int(round(w * scale))), max(8, int(round(h * scale)))),
            Image.BOX)
        g_pil = small if small.mode == "L" else small.convert("L")
        return np.asarray(g_pil, dtype=np.uint8)
    except Exception:
        return None


def hot_ratio(g, thresh=35):
    """已预处理灰度数组上的亮细节占比 0~1。_prep_gray 的输出直接喂。

    5×5 顶帽：g - boxblur(g)。地面纹理/光照渐变是低频，被 blur 吸收；
    名条笔画是高频，差值仍高于 thresh。
    """
    if g is None or g.size < 200 or g.std() < 5:
        return 0.0
    bg = cv2.blur(g, (5, 5))
    diff = cv2.subtract(g, bg)
    n = cv2.countNonZero(cv2.threshold(diff, thresh, 255, cv2.THRESH_BINARY)[1])
    return n / float(g.size)


def text_ratio(pil_img, thresh=35):
    """给标定脚本用；生产走 _is_blank 内部。"""
    g = _prep_gray(pil_img)
    return 1.0 if g is None else hot_ratio(g, thresh)


def _is_blank(img, std_th=_EMPTY_STD, text_min=HAS_TEXT_MIN):
    """空白预检：标准差异常小的极端帧直接拦，其余交给顶帽亮细节占比。

    std 只兜纯色/黑屏/加载白屏；真实场景的空帧 std 在 37 左右，
    靠它判空必然失效（实测空帧 ink=0.52，远超任何合理阈值）。

    text_min <= 0 时关闭顶帽分支，只保留 std 兜底——供场景/角色等
    未标定区域使用，避免共用掉落区的阈值把它们静默拦空。
    """
    g = _prep_gray(img)
    if g is None:
        return False
    if g.std() < std_th:
        return True
    if text_min <= 0.0:
        return False
    return hot_ratio(g) < text_min


def _count(tag):
    global _tick_ts
    _tick_cnt[tag] = _tick_cnt.get(tag, 0) + 1
    now = time.time()
    if now - _tick_ts >= 10.0:
        _tick_ts = now
        print("[ocr] " + " ".join(f"{k}={v}" for k, v in _tick_cnt.items()))
        _tick_cnt.clear()

def split_pairs(raw, strip_brackets=True):
    """OCR 返回结构 -> [(line, conf)]。多行文本拆行，缺 conf 记 1.0。

    兼容 [("a", .93)] / [["a", .93]] / ["a"] / "行1\\n行2"。
    """
    out = []
    for item in raw or []:
        if isinstance(item, str):
            text, conf = item, 1.0
        elif isinstance(item, (list, tuple)) and item:
            text = item[0]
            try:
                conf = float(item[1]) if len(item) > 1 else 1.0
            except (TypeError, ValueError):
                conf = 1.0
        else:
            continue
        if not isinstance(text, str):
            continue
        for line in text.splitlines():
            if strip_brackets:
                line = line.strip().strip("[]()（）【】").strip()
            else:
                line = line.strip()
            if line:
                out.append((line, conf))
    return out

def _build(use_det):
    from rapidocr import EngineType, OCRVersion, ModelType, RapidOCR

    model_dir = os.path.join(MODEL_DIR, "rapidocr")
    os.makedirs(model_dir, exist_ok=True)
    r = RapidOCR(params={
        "Det.engine_type": EngineType.ONNXRUNTIME,
        "Det.model_type": ModelType.SMALL,
        "Det.ocr_version": OCRVersion.PPOCRV6,
        "Det.model_path": os.path.join(model_dir, "PP-OCRv6_det_small.onnx"),
        "Global.use_cls": False,
        "Global.use_det": bool(use_det),
        "Rec.engine_type": EngineType.ONNXRUNTIME,
        "Rec.model_type": ModelType.SMALL,
        "Rec.ocr_version": OCRVersion.PPOCRV6,
        "Rec.model_path": os.path.join(model_dir, "PP-OCRv6_rec_small.onnx"),
        "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    })

    print("[ocr] build det=%s threads = %d %d"
          % (bool(use_det),
             int(r.cfg.EngineConfig.onnxruntime.intra_op_num_threads),
             int(r.cfg.EngineConfig.onnxruntime.inter_op_num_threads)))

    return r


def _get_reader(multi_line=False):
    global _reader_line, _reader_block
    with _lock:
        if multi_line:
            if _reader_block is None:
                _reader_block = _build(True)
            return _reader_block
        if _reader_line is None:
            _reader_line = _build(False)
        return _reader_line


def _run(img, multi_line, tag):
    """唯一真正调引擎的地方。"""
    #_count(tag)
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    out = _get_reader(multi_line)(np.array(rgb))
    txts = getattr(out, "txts", None)
    scores = getattr(out, "scores", None)
    return (list(txts) if txts is not None else [],
            list(scores) if scores is not None else [])


# ---------- 底层 API：返回纯文本，场景 / 角色用 ----------
def read_text(img, multi_line=False, tag="?", text_min=0.0):
    """单行返回 str；多行返回 list[str]。空白/异常一律返回空。

    text_min 默认 0.0：关闭顶帽闸门，只保留 std 兜底。HAS_TEXT_MIN 是在
    掉落区标定的，场景/角色区域的高频分布不同，共用会静默拦掉它们的
    全部识别结果。等各自标定过再单独开。
    """
    if img is None or _is_blank(img, text_min=text_min):
        return [] if multi_line else ""
    try:
        txts, _ = _run(img, multi_line, tag)
    except Exception as e:
        print(f"[ocr] {tag} 失败: {type(e).__name__}: {e}")
        return [] if multi_line else ""
    if multi_line:
        return [t.strip() for t in txts if t and t.strip()]
    return "".join(txts).replace(" ", "").strip()


# ---------- 门面：返回带置信度，掉落物用 ----------
class OCR:
    def __init__(self):
        self._probed = False
        self._ok = False

    @property
    def available(self):
        if not OCR_ENABLED:
            return False
        if not self._probed:
            self._probed = True
            try:
                _get_reader(True)      # 与 read() 走同一 reader，不再白建一套引擎
                self._ok = True
            except Exception as e:
                print(f"[OCR] rapidocr 初始化失败：{type(e).__name__}: {e}"
                      f"（需 pip install rapidocr onnxruntime，"
                      f"模型放 MODEL_DIR/rapidocr/）")
                self._ok = False
        return self._ok

    def read(self, pil_img, multi_line=True, tag="loot"):
        """返回 [(text, conf)]，已按 OCR_MIN_CONF 过滤。

        预检尺寸由 _is_blank 内部按输入图比例决定，调用方不再传尺寸。
        """
        if pil_img is None or not self.available:
            return []
        if _is_blank(pil_img):
            return []
        try:
            txts, scores = _run(pil_img, multi_line, tag)
        except Exception as e:
            print(f"[ocr] {tag} 失败: {type(e).__name__}: {e}")
            return []
        res = []
        for i, t in enumerate(txts):
            t = (t or "").strip()
            if not t:
                continue
            conf = float(scores[i]) if i < len(scores) else 1.0
            if conf >= OCR_MIN_CONF:
                res.append((t, conf))
        return res