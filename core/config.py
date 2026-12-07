# -*- coding: utf-8 -*-
"""
全局配置。所有可调参数集中在这里，改完重启生效。

清理说明（2026-12 重构）：
  - 删除旧整帧 SSIM 状态机遗留项：SSIM_ENTER/EXIT、SSIM_LOBBY_ENTER/EXIT、
    ACTS、COOLDOWN_SEC、POLL_INTERVAL_SEC、FREEZE_ON_MINIMIZE、
    FROZEN_HEARTBEAT_SEC —— 现存状态机（state.py）走
    ROI 局部匹配 + 迟滞，冻结由 helpers 的 _SCENE_GAP_* 节流自然形成。
  - STATE_COLORS 迁到 ui/helpers.py。
  - db 读写接口迁到 core/repositories.py，core/db.py 只留连接与建表。
  - window.py 拆出 core/win32.py（ctypes 封装）。
"""
import os
import sys

# ---------------- 路径 ----------------
if getattr(sys, "frozen", False):          # PyInstaller 打包后
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR      = os.path.join(BASE_DIR, "data")
MODEL_DIR     = os.path.join(BASE_DIR, "models")
TEMPLATE_DIR  = os.path.join(BASE_DIR, "templates")
for _d in (DATA_DIR, MODEL_DIR, TEMPLATE_DIR):
    os.makedirs(_d, exist_ok=True)

DB_PATH          = os.path.join(DATA_DIR, "runs.db")
ICON_DB_PATH     = os.path.join(DATA_DIR, "icon_db.json")     # 物品小图样本库
STUDY_PATH       = os.path.join(DATA_DIR, "study.json")       # 主动学习样本

# ---------------- 游戏进程 ----------------
# 双开路径：用于从 HWND 反查是哪个实例（GetWindowThreadProcessId -> psutil）
GAME_PATHS = {
    1: r"C:\Apps\games\D21\D2R.exe",
    2: r"C:\Apps\games\D22\D2R.exe",
}
GAME_WINDOW_TITLE = "Diablo II: Resurrected"

# ---------------- 抓取 ----------------
RESIZE_W, RESIZE_H = 160, 120  # 4:3，匹配 1920x1440。抓帧缩略图尺寸

# ---------------- 冻结 ----------------
FREEZE_NOCHANGE_SEC = 10.0     # 画面连续 N 秒无变化 -> 冻结（capture.FrameSource 用）

# ---------------- 状态判定 ----------------
# 一局的边界 = 进入安全区（角色选择界面 或 大厅界面）
LOBBY_ACT = "大厅"

MIN_RUN_SECONDS = 30.0  # 短于此时长的局不计入平均（读图/误触过滤）

# ---------------- 物品识别 ----------------
LOOT_REGIONS        = [         # 地面名条区域（相对窗口尺寸的比例，需在校准里微调）
    {"name": "掉落区", "x1": 0.25, "y1": 0.20, "x2": 0.75, "y2": 0.80},
]
ICON_SIZE = 64  # 物品小图归一化尺寸（64x64 RGB）
ICON_MATCH_THRESH   = 0.90     # 小图模板匹配阈值（余弦相似度）
OCR_ENABLED         = True     # 总开关：False 则完全不加载 rapidocr
OCR_MIN_CONF        = 0.65     # OCR 置信度下限

# ---------------- UI ----------------
UI_TITLE        = "D2Doirs 暗黑2刷宝搭子"
UI_SIZE         = (520, 600)
UI_TOPMOST      = True
UI_OPACITY      = 0.95

# ---------------- 状态判定（ROI 局部匹配）----------------
# 整帧 SSIM 改成只截静态 UI 区域比，抗背景动画/角色切换干扰。
# 坐标是相对客户区的比例 (x1, y1, x2, y2)，换分辨率不用改。
UI_ROI = {
    # 角色选择界面：中下部两个按钮
    "btn_enter_game": (0.348, 0.878, 0.430, 0.915),  # "进入游戏"
    "btn_lobby": (0.587, 0.878, 0.635, 0.915),  # "大厅"
    # 大厅界面：左上角标题框
    "lobby_title": (0.245, 0.040, 0.280, 0.065),  # "大厅"
    # 游戏中判定 左下角
    "ingame_mark": (0.060, 0.850, 0.095, 0.995), #游戏中判定

    "scene_name": (0.820, 0.100, 0.990, 0.130),  # "混沌要塞"
    "difficulty": (0.920, 0.130, 0.990, 0.160),  # "难度: 地狱"

    "char_title":   (0.260, 0.125, 0.305, 0.160),   # 「角色」标题
    "char_name":    (0.120, 0.165, 0.300, 0.200),   # 毁灭护身符七号
    "char_class":   (0.120, 0.205, 0.230, 0.235),   # 91级巫师
    "char_str":     (0.120, 0.275, 0.230, 0.305),   # 力量
    "char_dex":     (0.120, 0.395, 0.230, 0.425),   # 敏捷
    "char_vit":     (0.120, 0.515, 0.230, 0.545),   # 活力
    "char_ene":     (0.120, 0.590, 0.230, 0.620),   # 能量
    "char_damage_left": (0.280, 0.245, 0.450, 0.285),   # 左手攻击
    "char_damage_right": (0.280, 0.295, 0.450, 0.335),   # 右手攻击
    "char_attack_rating": (0.280, 0.345, 0.450, 0.385),   # 攻击准确率
    "char_defense": (0.280, 0.430, 0.450, 0.470),   # 防御
    "char_stamina": (0.280, 0.480, 0.450, 0.520),   # 耐力
    "char_life":    (0.280, 0.530, 0.450, 0.570),   # 生命
    "char_mana":    (0.280, 0.580, 0.450, 0.620),   # 法力
    "char_resist1":  (0.120, 0.645, 0.280, 0.675),   # 抗性 火75
    "char_resist2":  (0.300, 0.645, 0.455, 0.675),   # 抗性 电58
    "char_resist3":  (0.120, 0.680, 0.280, 0.703),   # 抗性 冰29
    "char_resist4":  (0.300, 0.680, 0.455, 0.703),   # 抗性 毒75
}

# 角色选择界面的判定用哪些 ROI（命中任意一个即算在角色选择界面）
CHARSELECT_ROIS = ["btn_enter_game", "btn_lobby"]
# 大厅界面的判定用哪些 ROI
LOBBY_ROIS = ["lobby_title"]

INGAME_ROIS = ["ingame_mark"]

DEBUG=False

# 局部匹配阈值（局部区域纹理少，SSIM 波动比整帧大，阈值要比整帧低一些）
ROI_SSIM_ENTER = 0.70  # 进入安全区的阈值
ROI_SSIM_EXIT = 0.58  # 迟滞下限
DEFAULT_ACT = 1

# 难度关键词
DIFFICULTIES = ("普通", "噩梦", "地狱")

# ---- 轮询节流（秒）----
# OCR 是主线程里的重活，一律用这里的时间间隔挡，不在各模块里硬编码。
SCENE_GAP_CUR = 3.0     # 场景名 OCR：当前显示槽
SCENE_GAP_BG = 10.0     # 场景名 OCR：后台槽
LOOT_GAP_CUR = 2.0      # 地上物品 OCR：当前显示槽
LOOT_GAP_BG = 5.0       # 地上物品 OCR：后台槽
CHAR_GAP = 3.0          # 角色面板 OCR（识别到 name 即锁，不再重试）
CHAR_TPL_MIN = 0.75



BOARD_URL = "http://d2.arvinzhao.com:8765"          # 例如 "https://你的域名"
BOARD_TOKEN = ""        # 与服务端 D2D_TOKEN 一致
