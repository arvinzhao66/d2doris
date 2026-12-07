# -*- coding: utf-8 -*-
"""界面布局层：只负责控件创建、摆位、样式。不含任何业务逻辑。

设计约定
--------
- ``build(window)`` 是唯一入口，它把建好的控件全部挂到 ``window.ui`` 上，
  业务代码通过 ``self.ui.xxx`` 访问，例如 ``self.ui.v_cur.setText(...)``。
- 按钮的 ``clicked`` 信号**不在这里 connect**，由 MainWindow 绑定，
  保持“布局不知道业务”的边界。
- 想改界面（间距、字号、颜色、增删区块）只动这个文件。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QFrame, QScrollArea, QRadioButton, QSizePolicy, QToolButton, QMenu,
)

from .flow_layout import FlowLayout
from .ticker import BroadcastTicker

# 数字专用字体：Consolas 是等宽字体，1 和 4 宽度一致，
# 秒数从 "0:00" 跳到 "14:38" 时不会左右抖动
NUM_FONT = "'Consolas','DejaVu Sans Mono','Microsoft YaHei',monospace"

from .helpers import STATE_COLORS     # noqa: E402  状态灯配色的唯一定义处

# ==================== 样式表（集中管理） ====================
STYLE_SHEET = """
    QWidget { background:#171a21; color:#dfe3ec;
              font-family:'Segoe UI','Microsoft YaHei'; font-size:12px; }
    QPushButton { background:#242a36; border:1px solid #333b4b;
                  border-radius:5px; padding:3px 6px; }
    QPushButton:hover { background:#2e3544; }
    QPushButton:checked { background:#c8892a; color:#15181f; font-weight:700;
                          border-color:#e0a740; }
    QToolButton::menu-indicator { image:none; width:0; }
    QMenu { background:#1e222b; border:1px solid #2b323f; padding:4px 0; }
    QMenu::item { padding:4px 20px; }
    QMenu::item:selected { background:#2e3544; }
    QMenu::separator { height:1px; background:#2b323f; margin:4px 6px; }
    
    QPushButton#runRow { background:transparent; }
    QFrame#card { background:#1e222b; border:1px solid #2b323f;
                  border-radius:6px; }
    QFrame#fold { background:transparent; }
    QScrollArea { border:1px solid #2b323f; border-radius:6px; }
    QLabel#statName { color:#9aa2b4; font-size:10px; }
    QLabel#statNum  { font-size:13px; font-weight:600; font-family:%s; }
    QLabel#statDot  { color:#4d5568; font-size:13px; font-weight:700; }
    QFrame#itemCard { 
        background:#2a313d; 
        border:0px solid #3b4252; /* 边框改为0，或改为 0px solid rgba(255,255,255,0.05) */
        border-radius:4px; 
        padding:0px; /* 去掉卡片自带padding，交给布局控制 */
    }
    QFrame#itemCard:hover { background:#353c4b; border-color:#c8892a; }
    QLabel#itemName { font-size:12px; font-weight:600; color:#dfe3ec; }
    QLabel#itemSub { font-size:10px; color:#9aa2b4; }
    
     /* 纵向滚动条整体 */
    QScrollBar:vertical {
        background: transparent; 
        width: 10px; /* 滚动条宽度 */
        margin: 0px;
    }
    /* 纵向滚动条滑块 */
    QScrollBar::handle:vertical {
        background: rgba(255, 255, 255, 0.2); 
        min-height: 40px; /* 关键：强制滑块最小高度，防止内容多时变得极扁 */
        border-radius: 5px;
    }
    QScrollBar::handle:vertical:hover {
        background: rgba(255, 255, 255, 0.4);
    }
    /* 隐藏滚动条上下箭头 */
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
        height: 0px; width: 0px;
    }
    QScrollBar::sub-page:vertical, QScrollBar::add-page:vertical {
        background: none;
    }
    
    /* 横向滚动条（以防需要） */
    QScrollBar:horizontal {
        background: transparent; 
        height: 10px;
    }
    QScrollBar::handle:horizontal {
        background: rgba(255, 255, 255, 0.2); 
        min-width: 40px;
        border-radius: 5px;
    }
"""

# 统计卡口径行定义：(字典 key, 显示名)。顺序 = 从上到下显示顺序。
# 业务层 db 函数名与 key 的对应关系见 main_window._SUMMARIES
STAT_ROWS = (
    ("session", "本次会话：本程序启动以来的累计"),
    ("recent",  "最近100次：最近 100 局（跨会话）"),
    ("all",     "累计所有：数据库里该实例的全部记录"),
)

class _UI:
    """控件容器：属性即控件，避免 MainWindow 里堆一堆 self.xxx"""
    pass


# ==================== 可复用小部件 ====================
def _make_th(grid, row, cols, height=None):
    """统计表表头行：cols 是 (列号, 文字) 序列，右对齐跟数值列对齐"""
    for col, txt in cols:
        lb = QLabel(txt)
        lb.setStyleSheet("color:#6b7280;font-size:10px;")
        lb.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if height:
            lb.setFixedHeight(height)
        grid.addWidget(lb, row, col)


def _make_fold(title, parent, expanded=False, stretch=0, trailing=None):
    box = QFrame()
    box.setObjectName("fold")
    vpol = QSizePolicy.Expanding if stretch else QSizePolicy.Maximum
    box.setSizePolicy(QSizePolicy.Preferred, vpol)

    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)

    head = QPushButton(("▾ " if expanded else "▸ ") + title)
    head.setFlat(True)
    head.setCursor(Qt.PointingHandCursor)
    head.setStyleSheet(
        "text-align:left;padding:5px;border:none;font-weight:600;")

    head_row = QHBoxLayout()               # ★ 表头改成横排：标题 | 右侧控件
    head_row.setContentsMargins(0, 0, 0, 0)
    head_row.setSpacing(2)
    head_row.addWidget(head, 1)
    if trailing is not None:
        head_row.addWidget(trailing, 0, Qt.AlignVCenter)

    body = QWidget()
    body.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
    body.setVisible(expanded)

    v.addStretch(0)          # idx 0
    v.addLayout(head_row)    # idx 1  ★ 原来是 addWidget(head)
    v.addWidget(body)        # idx 2

    parent.addWidget(box, stretch)

    box.head, box.body, box.title = head, body, title
    box.lay = v
    box._exp = bool(expanded)
    box.on_expand = None
    head.clicked.connect(lambda: _toggle_fold(box))

    return box

def _apply_fold(box, show):
    box._exp = show
    box.body.setVisible(show)
    box.lay.setStretch(0, 0 if show else 1)
    box.lay.setStretch(2, 1 if show else 0)
    # 展开 → 可拉伸吃满；折叠 → 高度锁死在 sizeHint（就是 head 那一行）
    box.setSizePolicy(QSizePolicy.Preferred,
                      QSizePolicy.Expanding if show else QSizePolicy.Maximum)
    box.head.setText(("▾ " if show else "▸ ") + box.title)
    if show and box.on_expand:
        box.on_expand(box)


def _toggle_fold(box):
    if box._exp:                     # 已展开 → 只折叠，不联动
        _apply_fold(box, False)
    else:                            # 折叠 → 先折兄弟，再展开自己
        _apply_fold(box, True)

# ==================== 主构建入口 ====================
def build(window):
    ui = _UI()
    window.ui = ui

    root = QVBoxLayout(window)
    root.setContentsMargins(6, 4, 6, 2)      # 原来是 8,6,8,6
    root.setSpacing(4)                       # 原来是 5

    _build_top_row(ui, root)                # 实例切换 + 状态灯 + 进程信息
    _build_ticker(ui, root)                 # 通知消息栏
    _build_stat_card(ui, root)              # 统计卡
    _build_fold_sections(ui, root)           # # 本局物品 + 历史明细

    window.setStyleSheet(STYLE_SHEET % NUM_FONT)
    window.ticker = ui.ticker  # ★ 让 MainWindow.ticker 拿得到
    return ui


def _build_top_row(ui, root):
    """第1行：[1] [2] ● 进程：xxx              ☰ 菜单"""
    row = QHBoxLayout()
    row.setSpacing(4)

    # ---- 左侧：实例切换按钮 ----
    ui.btn = {}
    for s in (1, 2):
        b = QPushButton(str(s))
        b.setCheckable(True)
        b.setFixedSize(28, 24)
        b.setCursor(Qt.PointingHandCursor)
        ui.btn[s] = b
        row.addWidget(b)

    # ---- 状态灯 ----
    ui.lamp = QLabel("●")
    ui.lamp.setStyleSheet("color:#888888;font-size:13px;")

    # 灯跟在按钮后，留一点间距
    holder = QHBoxLayout()
    holder.setSpacing(6)
    holder.addWidget(ui.lamp)
    row.addLayout(holder)

    # ---- 进程 / 场景信息 ----
    ui.lbl_proc = QLabel("检测中…")
    ui.lbl_proc.setStyleSheet("color:#8d94a8;font-size:11px;")
    ui.lbl_proc.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    ui.lbl_proc.setMinimumWidth(0)
    row.addWidget(ui.lbl_proc, 1)   # stretch=1 占满剩余，不撑宽窗口

    # ---- 右上角工具菜单（QToolButton + QMenu，点一下直接弹）----
    ui.btn_tools = QToolButton()
    ui.btn_tools.setText("☰ 工具")
    ui.btn_tools.setToolTip("低频操作：校准 / 识别新物品")
    ui.btn_tools.setFixedWidth(64)
    ui.btn_tools.setCursor(Qt.PointingHandCursor)
    ui.btn_tools.setPopupMode(QToolButton.InstantPopup)

    m = QMenu(ui.btn_tools)
    m.setToolTipsVisible(True)
    ui.menu = m
    ui.act_cal_role = m.addAction("角色选择校准")
    ui.act_cal_role.setToolTip("站在角色选择界面点一下，自动采样「进入游戏 / 大厅」两块按钮")
    ui.act_cal_lobby = m.addAction("大厅校准")
    ui.act_cal_lobby.setToolTip("站在大厅界面点一下，自动采样大厅标题区域")
    ui.act_cal_ingame = m.addAction("游戏内校准")
    ui.act_cal_ingame.setToolTip("站在游戏内，采样左下角图案")
    m.addSeparator()
    ui.act_learn = m.addAction("识别新物品")
    ui.act_learn.setToolTip("框一块物品图标/名条区域并命名")
    ui.btn_tools.setMenu(m)
    row.addWidget(ui.btn_tools)

    root.addLayout(row)


def _build_stat_card(ui, root):
    """统计卡：左块 4 行现场信息 + 右块 4 行纯数字表（表头 + 3 行）。

    对齐要点
    --------
    - 左右两块都包进**固定高度**的 QWidget 容器（4 * ROW_H），
      不依赖任何 stretch / alignment 去凑高度。
    - 右块用 QGridLayout 直接铺满容器，**不加 addStretch** ——
      之前左右各自居中，5 行和 4 行的中点不同，行就永远错开半行。
    - 所有内层 layout 的 contentsMargins 清零（QGridLayout 默认 9px 边距）。
    - 圆点列宽设 0 并隐藏：只用于视觉分组，不值得占 26px。
    """
    ROW_H = 22

    card = QFrame()
    card.setObjectName("card")
    outer = QHBoxLayout(card)
    outer.setContentsMargins(8, 4, 8, 4)
    outer.setSpacing(8)

    N_ROW = 4

    # ================= 左块：现场信息 4 行 =================
    left = QGridLayout()
    left.setContentsMargins(0, 0, 0, 0)
    left.setHorizontalSpacing(8)
    left.setVerticalSpacing(0)
    left.setColumnStretch(0, 0)
    left.setColumnStretch(1, 1)

    _kv = [
        ("lbl_k_cur",  "当前局", "v_cur",  "0:00 | 0:00"),
        ("lbl_k_sta",  "状态",   "v_sta",  "未就绪"),
        ("lbl_k_char", "角色",   "v_char", "—"),
        ("lbl_k_scn",  "场景",   "v_scn",  "未知 | 未知"),
    ]
    for r, (ka, kt, va, vt) in enumerate(_kv):
        kl = QLabel(kt)
        kl.setObjectName("statName")
        kl.setFixedHeight(ROW_H)
        kl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        setattr(ui, ka, kl)
        left.addWidget(kl, r, 0)

        vl = QLabel(vt)
        vl.setObjectName("statNum")
        vl.setFixedHeight(ROW_H)
        vl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        vl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        vl.setToolTip(vt)
        setattr(ui, va, vl)
        left.addWidget(vl, r, 1)

    left_wrap = QWidget()
    left_wrap.setLayout(left)
    left_wrap.setFixedHeight(N_ROW * ROW_H)
    outer.addWidget(left_wrap, 1)        # stretch=1 吃掉圆点列让出的宽度

    # ================= 竖分隔线 =================
    vline = QFrame()
    vline.setFrameShape(QFrame.VLine)
    vline.setStyleSheet("color:#252b36;")
    vline.setFixedWidth(1)
    outer.addWidget(vline)

    # ================= 右块：表头 + 3 行 =================
    g = QGridLayout()
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(6)
    g.setVerticalSpacing(0)

    # 第 0 列 = 圆点，隐藏后宽度压到 0，位置留给左块
    g.setColumnStretch(0, 0)
    g.setColumnMinimumWidth(0, 0)
    for c in (1, 2, 3, 4):
        g.setColumnStretch(c, 0)
        g.setColumnMinimumWidth(c, 52)

    _make_th(g, 0, [(1, "局数"), (2, "总时长"), (3, "平均"), (4, "冻结")], ROW_H)

    ui.stat_rows = {}
    for i, (key, tip) in enumerate(STAT_ROWS):
        row = 1 + i

        dot = QLabel("●")
        dot.setObjectName("statDot")
        dot.setFixedHeight(ROW_H)
        dot.setAlignment(Qt.AlignCenter)
        dot.setToolTip(tip)
        dot.setMouseTracking(True)
        dot.setVisible(False)            # ★ 隐藏圆点列
        g.addWidget(dot, row, 0)

        cells = {}
        for col in (1, 2, 3, 4):
            v = QLabel("0" if col == 1 else "0:00")
            v.setObjectName("statNum")
            v.setFixedHeight(ROW_H)
            v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            v.setToolTip(tip)
            v.setMouseTracking(True)
            g.addWidget(v, row, col)
            cells[col] = v

        ui.stat_rows[key] = {"dot": dot, "tip": tip, "cells": cells}

    g_wrap = QWidget()
    g_wrap.setLayout(g)
    g_wrap.setFixedHeight(N_ROW * ROW_H)   # 与左块同高，行行对齐
    outer.addWidget(g_wrap, 0)

    root.addWidget(card)

def _build_fold_sections(ui, root):
    # ---- 详细物品（默认展开，内嵌滚动区，物品多时横向换行 + 纵向滚动）----
    # ---- 表头右侧的分享箭头（必须先建好再传给 _make_fold）----
    ui.btn_push = QToolButton()
    ui.btn_push.setText("↗")
    ui.btn_push.setToolTip("分享本局最新一件到播报墙\n"
                           "想分享其中某一件：右键那件物品")
    ui.btn_push.setCursor(Qt.PointingHandCursor)
    ui.btn_push.setAutoRaise(True)
    ui.btn_push.setFixedSize(40, 20)
    ui.btn_push.setEnabled(True)

    ui.sec_items = _make_fold("详细物品 (0)", root, expanded=True, stretch=1,
                              trailing=ui.btn_push)

    iv = QVBoxLayout(ui.sec_items.body)      # ★ 先给 body 建布局
    iv.setContentsMargins(0, 0, 0, 0)
    iv.setSpacing(0)

    ui.scroll_items = QScrollArea()
    ui.scroll_items.setWidgetResizable(True)
    ui.scroll_items.setFrameShape(QFrame.NoFrame)
    ui.scroll_items.setMinimumHeight(52)

    items_container = QWidget()
    ui.lay_items = FlowLayout(items_container, margin=4, spacing=6)
    ui.scroll_items.setWidget(items_container)
    iv.addWidget(ui.scroll_items)

    # ---- 历史明细（默认折叠，stretch=1 吃满剩余高度）----
    ui.sec_hist = _make_fold("历史明细（点开加载）", root, expanded=False, stretch=1)
    hv = QVBoxLayout(ui.sec_hist.body)
    hv.setContentsMargins(0, 0, 0, 0)

    hb = QHBoxLayout()
    ui.chk_imp = QRadioButton("只看有关键物品的局")
    hb.addWidget(ui.chk_imp)
    hb.addStretch()
    ui.b_csv = QPushButton("导出 CSV")
    hb.addWidget(ui.b_csv)
    hv.addLayout(hb)

    ui.sec_items.on_expand = lambda b: _apply_fold(ui.sec_hist, False)
    ui.sec_hist.on_expand = lambda b: _apply_fold(ui.sec_items, False)
    _apply_fold(ui.sec_items, True)  # 启动态：物品展、历史折

    ui.scroll = QScrollArea()
    ui.scroll.setWidgetResizable(True)
    ui.scroll.setMinimumHeight(160)
    ui.hist_host = QWidget()
    ui.lay_hist = QVBoxLayout(ui.hist_host)
    ui.lay_hist.setContentsMargins(0, 0, 0, 0)
    ui.lay_hist.addStretch()                 # _refresh_history 靠它定位插入点，别删
    ui.scroll.setWidget(ui.hist_host)
    hv.addWidget(ui.scroll)


def _build_ticker(ui, root):
    """通栏信息条：在线/同图统计 + 播报轮播。

    为什么不做成「工具按钮左边那一小块」：顶栏留给它的只有一百来像素，
    「在线 1 · 同图 1 人 │ 军帽 ★★★★ · 第1幕」这种一行中文放不下，
    必然被裁掉。单独一条通栏能完整显示，视觉上仍是紧贴顶栏的一条细带。
    """
    ui.ticker = BroadcastTicker()
    ui.ticker.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    ui.ticker.setFixedHeight(18)
    root.addWidget(ui.ticker)