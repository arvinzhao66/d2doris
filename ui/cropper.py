# -*- coding: utf-8 -*-
"""框选覆盖层：全屏显示一帧画面，拖出矩形后回调裁剪结果。

旧实现松开鼠标选区不保留，原因是矩形只在 mouseMoveEvent 里临时算、
画完即丢，press/move/release 之间没有共享状态，release 里也没有把它
交给 paintEvent 重绘（部分版本还在 release 里直接 close，等于抬手即关）。

本版把矩形存成实例状态：
    press     记起点，rect 置零尺寸
    move      更新 rect，update() 触发重绘
    release   只置 _dragging=False，rect 原样保留，边框由虚线切实线
    回车/双击  提交（裁剪原图，回调 on_pick）
    Esc/右键   取消
hint：D2R 独占全屏时任何窗口都盖不上，需先把游戏改成窗口化/无边框。
"""
from PySide6.QtCore import Qt, QRect, QPoint
from PySide6.QtGui import (QPainter, QColor, QPen, QPixmap, QImage,
                           QGuiApplication, QCursor)
from PySide6.QtWidgets import QWidget

MIN_SIZE = 8          # 原图坐标下小于它的框视为误点，不提交


def pil_to_pixmap(img):
    """PIL.Image -> QPixmap。优先 ImageQt，失败则手工 QImage 兜底。"""
    img = img.convert("RGB")
    try:
        from PIL import ImageQt
        return QPixmap.fromImage(ImageQt.ImageQt(img))
    except Exception:
        data = img.tobytes("raw", "RGB")
        qi = QImage(data, img.width, img.height, img.width * 3,
                    QImage.Format.Format_RGB888)
        # 必须 copy：QImage 直接引用 data 内存，data 一旦被回收就是野指针
        return QPixmap.fromImage(qi.copy())


class Cropper(QWidget):
    """image 为 PIL.Image；on_pick(crop_image) 在提交时回调。

    last_box 保存最近一次提交的 (x1, y1, x2, y2) 原图坐标。
    """

    def __init__(self, image, on_pick=None):
        super().__init__(None,
                         Qt.WindowType.Window
                         | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.on_pick = on_pick
        self._img = image
        self._pix = pil_to_pixmap(image) if image is not None else QPixmap()

        self._rect = QRect()          # 控件坐标；release 后保留
        self._prev_rect = QRect()     # 双击第二下清空前的一次有效框
        self._origin = QPoint()
        self._dragging = False
        self._scale = 1.0
        self._off = QPoint(0, 0)
        self._status = ""
        self.last_box = None

        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

    # ---------------- 几何 ----------------
    def _fit(self):
        """算缩放比与图像在控件内的居中偏移。幂等，paint 前也调一次。"""
        if self._pix.isNull() or self.width() <= 0 or self.height() <= 0:
            self._scale, self._off = 1.0, QPoint(0, 0)
            return
        self._scale = min(self.width() / float(self._pix.width()),
                          self.height() / float(self._pix.height()))
        w = int(self._pix.width() * self._scale)
        h = int(self._pix.height() * self._scale)
        self._off = QPoint((self.width() - w) // 2, (self.height() - h) // 2)

    def _target_rect(self):
        return QRect(self._off.x(), self._off.y(),
                     int(self._pix.width() * self._scale),
                     int(self._pix.height() * self._scale))

    def _src_rect(self, nz):
        """控件坐标框 -> 原图坐标框（给 drawPixmap 的 source 用）。"""
        s = self._scale or 1.0
        return QRect(int((nz.left() - self._off.x()) / s),
                     int((nz.top() - self._off.y()) / s),
                     max(1, int(nz.width() / s)),
                     max(1, int(nz.height() / s)))

    def _to_image_box(self, rect=None):
        """控件坐标框 -> 原图整数像素 (x1, y1, x2, y2)。过小返回 None。"""
        nz = (self._rect if rect is None else rect).normalized()
        if nz.width() < 2 or nz.height() < 2 or self._scale <= 0:
            return None
        s = self._scale
        x1 = int((nz.left() - self._off.x()) / s)
        y1 = int((nz.top() - self._off.y()) / s)
        x2 = int((nz.right() - self._off.x()) / s)
        y2 = int((nz.bottom() - self._off.y()) / s)
        x1, x2 = sorted((max(0, x1), min(self._img.width, x2)))
        y1, y2 = sorted((max(0, y1), min(self._img.height, y2)))
        if x2 - x1 < MIN_SIZE or y2 - y1 < MIN_SIZE:
            return None
        return x1, y1, x2, y2

    # ---------------- 事件 ----------------
    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.RightButton:
            self.close()
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        self._prev_rect = QRect(self._rect)      # 双击前抢救上一框
        self._origin = ev.position().toPoint()
        self._rect = QRect(self._origin, self._origin)
        self._dragging = True
        self._status = ""
        self.update()

    def mouseMoveEvent(self, ev):
        if not self._dragging:
            return
        self._rect = QRect(self._origin, ev.position().toPoint()).normalized()
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        self._dragging = False
        self._rect = QRect(self._origin, ev.position().toPoint()).normalized()
        self.update()            # 保留并重绘，不 close、不清空

    def mouseDoubleClickEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        # 双击的第二次 press 已把 rect 清零，用 press 里抢救下来的
        self._rect = QRect(self._prev_rect)
        self._dragging = False
        self._commit()

    def mousePressEventFallback(self, ev):      # 占位，防误改
        self.mousePressEvent(ev)

    def contextMenuEvent(self, ev):
        ev.accept()                  # 右键当作取消，别弹菜单

    def keyPressEvent(self, ev):
        k = ev.key()
        if k == Qt.Key.Key_Escape:
            self.close()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._commit()

    def resizeEvent(self, ev):
        self._fit()
        super().resizeEvent(ev)

    def showEvent(self, ev):
        self._fit()
        super().showEvent(ev)

    # ---------------- 绘制 ----------------
    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 200))

        if self._pix.isNull():
            p.setPen(QColor(255, 90, 90))
            p.drawText(self.rect().adjusted(20, 20, -20, -20),
                       Qt.AlignmentFlag.AlignCenter, "截图加载失败")
            p.end()
            return

        self._fit()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)

        # 底图半透明铺满，便于对齐
        p.setOpacity(0.35)
        p.drawPixmap(self._target_rect(), self._pix)
        p.setOpacity(1.0)

        nz = self._rect.normalized()
        if nz.width() > 1 and nz.height() > 1:
            # 选中区域恢复原始亮度
            p.drawPixmap(nz, self._pix, self._src_rect(nz))

            color = QColor(0, 220, 120)
            p.setPen(QPen(
                color, 1.6,
                Qt.PenStyle.DashLine if self._dragging else Qt.PenStyle.SolidLine))
            p.drawRect(nz)

            # 四角加粗，跟手更明显
            p.setPen(QPen(color, 3.0))
            r = 4
            for pt in (nz.topLeft(), nz.topRight(),
                       nz.bottomLeft(), nz.bottomRight()):
                p.drawLine(pt.x() - r, pt.y(), pt.x() + r, pt.y())
                p.drawLine(pt.x(), pt.y() - r, pt.x(), pt.y() + r)

            # 尺寸标签：优先放框上方，贴顶则放下方
            box = self._to_image_box(nz)
            txt = (f"{box[2] - box[0]} × {box[3] - box[1]}"
                   if box else "框太小")
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(txt) + 12
            th = fm.height() + 4
            ty = nz.top() - th - 4
            if ty < 0:
                ty = nz.top() + 6
            tr = QRect(nz.left(), ty, tw, th)
            p.fillRect(tr, QColor(0, 0, 0, 175))
            p.setPen(QColor(210, 255, 225))
            p.drawText(tr.adjusted(6, 0, 0, 0),
                       Qt.AlignmentFlag.AlignVCenter
                       | Qt.AlignmentFlag.AlignLeft, txt)

        # 底部提示
        tip = self._status or "拖动框选   回车/双击 确认   Esc/右键 取消"
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(tip) + 24
        h = fm.height() + 12
        br = QRect((self.width() - w) // 2, self.height() - h - 24, w, h)
        p.fillRect(br, QColor(0, 0, 0, 175))
        p.setPen(QColor(255, 90, 90) if self._status else QColor(230, 230, 230))
        p.drawText(br, Qt.AlignmentFlag.AlignCenter, tip)
        p.end()

    # ---------------- 提交 ----------------
    def _commit(self):
        box = self._to_image_box()
        if box is None:
            self._status = f"框太小（<{MIN_SIZE}px），请重新拖"
            self.update()
            return
        self.last_box = box
        crop = self._img.crop(box)
        cb = self.on_pick
        self.close()
        if cb:
            try:
                cb(crop)
            except Exception as e:
                print(f"[cropper] on_pick 异常: {type(e).__name__}: {e}")


def open_cropper(image, on_pick=None):
    """全屏打开框选。返回实例，调用方必须持有引用，否则被 GC 直接消失。"""
    w = Cropper(image, on_pick)
    scr = QGuiApplication.screenAt(QCursor.pos())
    if scr is None:
        scr = QGuiApplication.primaryScreen()
    if scr is not None:
        w.setGeometry(scr.geometry())    # 多屏时落在鼠标所在那块
    w.showFullScreen()
    w.raise_()
    w.activateWindow()
    w.setFocus()
    return w