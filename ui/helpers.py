# -*- coding: utf-8 -*-
"""主窗口用的小工具与常量。放这里是为了让 main_window.py 只留业务编排。"""
import contextlib
import re
from pathlib import Path

from PySide6.QtCore import QLockFile
from PySide6.QtGui import QImage, QPixmap, Qt
from PySide6.QtWidgets import QMessageBox

from core import db


def fmt(sec):
    sec = int(sec or 0)
    h, m = sec // 3600, (sec % 3600) // 60
    s = sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _short(text, n=18):
    """超长文本截断，末尾加省略号（防止角色名/场景名撑破卡片）"""
    text = str(text or "").replace("\n", " ")
    return text if len(text) <= n else text[:n - 1] + "…"


def _img_size(img, fallback=(0, 0)):
    """PIL.Image / QImage 都能拿到尺寸"""
    if img is None:
        return fallback
    try:
        return img.size                       # PIL.Image -> (w, h)
    except Exception:
        pass
    try:
        return img.width(), img.height()      # QImage
    except Exception:
        return fallback


def _to_pixmap(img):
    """PIL.Image / QImage / QPixmap → QPixmap"""
    if img is None:
        return None
    if isinstance(img, QPixmap):
        return img
    if isinstance(img, QImage):
        return QPixmap.fromImage(img)
    try:
        from PIL import ImageQt
        return QPixmap.fromImage(ImageQt.ImageQt(img))
    except Exception:
        pass
    try:
        rgb = img.convert("RGB")
        data = rgb.tobytes("raw", "RGB")
        q = QImage(data, rgb.width, rgb.height, rgb.width * 3,
                   QImage.Format_RGB888)
        return QPixmap.fromImage(q.copy())     # copy() 保住数据生命周期
    except Exception as e:
        print(f"[img] 转换失败: {type(e).__name__}: {e}")
        return None


# 场景名清洗：去掉 OCR 带出来的 [11/11/11] 之类
_RE_BRACKET = re.compile(r'[\[\(【].*?[\]\)】]')
_RE_OPEN_ONLY = re.compile(r'[\[\(【].*$')


def clean_scene(text):
    if not text:
        return ""
    text = _RE_BRACKET.sub('', text)
    text = _RE_OPEN_ONLY.sub('', text)
    return text.strip()


# 统计卡三套口径：layout.STAT_ROWS 的 key → (slot, session_id) 取统计
_EMPTY_STATS = {"count": 0, "total": 0, "avg": 0, "frozen": 0}
_SUMMARIES = (
    ("session", lambda slot, sid: (db.session_summary(sid)
                                   if sid else _EMPTY_STATS)),
    ("recent",  lambda slot, sid: db.summary_recent(slot, 100)),
    ("all",     lambda slot, sid: db.summary_all(slot)),
)

# 场景缓存缺省值
_UNKNOWN_SCENE = ("未知", "未知")

# ---- 状态灯配色（唯一定义处）----
# ui/painter.py 按状态名查这张表；ui/layout.py 只是把它喂给 QSS。
# 改颜色只动这里。字面量保持原样，避免顺手改掉用户已习惯的观感。
STATE_COLORS = {
    "未就绪":   "#888888",
    "角色选择": "#4a9eda",
    "大厅":     "#9b6dd6",
    "游戏中":   "#5dbb63",
    "已冻结":   "#e0a740",
}

def _warn_single_instance(lock_path: Path) -> None:
    """单实例提示：日志 + stdout 一定有，弹窗置顶防遮挡。"""
    msg = (
        "检测到 d2doris 已有一个实例在运行。\n\n"
        "请先关闭已有窗口。\n"
        f"若确认没有窗口但提示反复出现，删除锁文件：\n{lock_path}"
    )
    print(msg, flush=True)                      # 命令行启动时直接可见

    box = QMessageBox()
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle("程序已在运行")
    box.setText(msg)
    box.setStandardButtons(QMessageBox.Ok)
    box.setWindowFlag(Qt.WindowStaysOnTopHint, True)   # ★ 防被第一个实例压住
    box.exec()

@contextlib.contextmanager
def single_instance(app):
    app.setApplicationName("d2doris")
    lock_path = Path(__file__).resolve().parent.parent / ".d2doris.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(lock_path))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        _warn_single_instance(lock_path)
        raise SystemExit(1)
    try:
        yield lock
    finally:
        lock.unlock()