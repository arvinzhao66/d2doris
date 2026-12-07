# -*- coding: utf-8 -*-
"""角色面板识别：角色名 / 职业 / 等级 / 四属性 / 战斗属性 / 四抗。

触发口径（按最新要求）
----------------------
**不做任何属性反推。** 只有游戏里出现过「角色」这个窗口（C 键面板）才解析，
职业只从标题下方那行「91级巫师」里直接读。读不到就是 None，界面显示「沿用上次」，
绝不猜——之前用四属性门槛反推会把巫师判成圣骑士。

面板没出现过时，由 main_window 用 ``db.profile_last(slot)`` 沿用本实例上次的信息。
"""
import re

# 调试开关统一用 config.DEBUG（原来这里另有一个模块级 debug=False，
# 和 config.DEBUG 是两套开关，改了 config 这边不生效）
from .config import DEBUG as _DEBUG

# 职业表：只用于**从 OCR 文本里认职业名**，不参与任何推断。
# key 是规范中文名，value 是可能出现的写法（含英文与常见误识别）。
CLASS_ALIAS = {
    "圣骑士": ("圣骑士", "圣骑土", "paladin"),
    "野蛮人": ("野蛮人", "野貿人", "barbarian"),
    "德鲁伊": ("德鲁伊", "德鲁依", "druid"),
    "刺客":   ("刺客", "assassin"),
    "死灵法师": ("死灵法师", "死灵", "necromancer"),
    "亚马逊": ("亚马逊", "亚礁逊", "amazon"),
    "巫师":   ("巫师", "巫帅", "sorceress", "sorc"),
}

# 面板标题闸门：认到「角色」就算面板开着。
# 「角」字笔画密，小字号下常被 OCR 丢掉只剩「色」，所以单「色」也放行 ——
# 游戏里别的界面几乎不会出现单独的「色」字在屏幕左上这块区域。
_TITLE_KEY = ("角色")

_NUM = r"([+-]?\d+)"



# ---------------- 主入口 ----------------
def recognize(full) -> dict:
    """从一帧游戏截图里识别角色面板。

    Returns
    -------
    dict  含 name / char_class / level / stats / resists / combat / raw
    None  角色面板没开着，或开了但一个字都没认出来
    """
    if full is None:
        return None

    open_ = is_panel_open(full)
    if not open_:
        return None

    t_name = _read(_crop(full, "char_name"))
    t_cls = _read(_crop(full, "char_class"))      # 「91级 巫师」

    # 四属性：config 里是四个独立 ROI
    t_str = _read(_crop(full, "char_str"))
    t_dex = _read(_crop(full, "char_dex"))
    t_vit = _read(_crop(full, "char_vit"))
    t_ene = _read(_crop(full, "char_ene"))

    # 战斗属性：config 里是多个独立 ROI
    t_dmg_l = _read(_crop(full, "char_damage_left"))
    t_dmg_r = _read(_crop(full, "char_damage_right"))
    t_ar    = _read(_crop(full, "char_attack_rating"))
    t_def   = _read(_crop(full, "char_defense"))
    t_sta   = _read(_crop(full, "char_stamina"))
    t_life  = _read(_crop(full, "char_life"))
    t_mana  = _read(_crop(full, "char_mana"))

    resists = {
        "fire": _read_num(_crop(full, "char_resist1")),
        "lightning": _read_num(_crop(full, "char_resist2")),
        "cold": _read_num(_crop(full, "char_resist3")),
        "poison": _read_num(_crop(full, "char_resist4")),
    }
    resists = {k: v for k, v in resists.items() if v is not None}

    if _DEBUG:
        print(f"[char] raw name={t_name!r} cls={t_cls!r} "
              f"str={t_str!r} dex={t_dex!r} vit={t_vit!r} ene={t_ene!r} "
              f"resists={resists}")

    name = clean_name(t_name)
    cls = class_from_text(t_cls)
    level = level_from_text(t_cls)

    stats = {
        "str": _to_num(t_str),
        "agi": _to_num(t_dex),
        "vit": _to_num(t_vit),
        "enr": _to_num(t_ene),
    }
    stats = {k: v for k, v in stats.items() if v is not None}

    combat = {
        "damage_left":  _to_range(t_dmg_l),
        "damage_right": _to_range(t_dmg_r),
        "attack_rating": _to_range(t_ar),
        "defense": _to_num(t_def),
        "stamina": _num_after_slash(t_sta),
        "life":    _num_after_slash(t_life),
        "mana":    _num_after_slash(t_mana),
    }
    combat = {k: v for k, v in combat.items() if v is not None}

    if not any((name, cls, level, stats)):
        print("[char] 身份全空，返回 None（走沿用上次）")
        return None

    return {
        "name": name,
        "char_class": cls,
        "level": level,
        "stats": stats,
        "resists": resists,
        "combat": combat,
        "raw": {"name": t_name, "cls": t_cls,
                "stats": f"{t_str}|{t_dex}|{t_vit}|{t_ene}",
                "combat": f"{t_dmg_l}|{t_dmg_r}|{t_ar}|{t_def}|{t_sta}|{t_life}|{t_mana}",
                "resists": resists},
    }

# ---------------- 底层小工具 ----------------
def _crop(full, key):
    """按 CHARACTER_ROI_RAW 裁一块 PIL 图；找不到 key 返回 None"""
    from .config import UI_ROI
    box = UI_ROI.get(key)
    if box is None or full is None:
        return None
    W, H = full.size
    x1, y1 = max(0, int(box[0] * W)), max(0, int(box[1] * H))
    x2, y2 = min(W, int(box[2] * W)), min(H, int(box[3] * H))
    if x2 <= x1 or y2 <= y1:
        return None
    return full.crop((x1, y1, x2, y2))

def _read(img, roi_rang = None):
    if img is None:
        return ""
    try:
        from . import ocr
        if roi_rang is not None:
            corp = _crop(img,roi_rang)
            return (ocr.read_text(corp, tag="profile") or "").strip()
        return (ocr.read_text(img,tag="profile") or "").strip()
    except Exception:
        return ""

def _read_num(img):
    """把单个抗性 ROI 读成带符号整数；读不到数字返回 None。

    D2R 负抗显示成红色 "-15%"，OCR 通常能带出负号，
    所以这里只清洗符号与数字，不反推任何东西。
    """
    t = _read(img)
    if not t:
        return None
    neg = "－" in t or "-" in t
    digits = re.sub(r"[^\d]", "", t)
    if not digits:
        return None
    v = int(digits)
    return -v if neg else v

def clean_name(text):
    """角色名清洗：去掉换行、空格、OCR 噪声"""
    if not text:
        return ""
    t = re.sub(r"\s+", "", text)
    t = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9·'\-\.]", "", t)
    return t.strip("·'-.")

def _to_num(s):
    try:
        return int(re.sub(r"[^\d]", "", s))
    except Exception:
        return None

def _to_range(s):
    """只留数字、- 、/ 。其余全丢。"""
    if not s:
        return ""
    t = s.translate(str.maketrans({
        "−": "-", "－": "-", "–": "-", "—": "-", "／": "/",
    }))
    return re.sub(r"[^\d\-/]", "", t)

def _num_after_slash(s):
    """有 '/' 就取最后一段数字，没有就原样清洗"""
    t = _to_range(s)
    if "/" in t:
        return t.rsplit("/", 1)[-1]
    return t
# ---------------- 职业 / 等级 ----------------
def class_from_text(text):
    """从 '91级巫师' / '91 级 巫师' 里直接抠职业名。

    只认文本，不做推断；抠不到返回 None（上层走「沿用上次」）。
    """
    if not text:
        return None
    t = text.strip()
    # 优先「数字 + 级 + 职业名」这种最稳的结构
    m = re.search(r"\d+\s*级\s*([\u4e00-\u9fa5]{2,4})", t)
    cand = m.group(1) if m else ""
    for name, alias in CLASS_ALIAS.items():
        if cand and any(cand == a or cand in a for a in alias):
            return name
    # 兜底：整行里找职业关键词（OCR 可能把「级」认错）
    for name, alias in CLASS_ALIAS.items():
        if any(a in t for a in alias):
            return name
    return None


def level_from_text(text):
    """从 '91级巫师' 里取等级；取不到返回 None"""
    if not text:
        return None
    m = re.search(r"(\d{1,3})\s*级", text)
    return int(m.group(1)) if m else None


# ---------------- 面板闸门 ----------------
def is_panel_open(full):
    """游戏里是否正开着「角色」面板。

    只靠标题那两个字判断，不靠任何画面统计特征——这是用户要求的口径。
    """
    t = _read(_crop(full, "char_title"))
    return any(k in t for k in _TITLE_KEY)

def _fmt_resist(v):
    """resists 的值现在是带符号整数（如 -15 / 75）"""
    return f"{v:+d}%" if isinstance(v, int) else "-"


def print_info(info):
    """把识别结果打到控制台，供校准时用肉眼核对。由 state.py 调用。"""
    if not info:
        if _DEBUG:
            print("[char] recognize 返回 None（面板没开 / 什么都没读到）")
        return

    print("=" * 48)
    print(f"角色名  : {info.get('name') or '-'}")
    print(f"职业    : {info.get('char_class') or '-'}")
    print(f"等级    : {info.get('level') or '-'}")
    print("-" * 48)

    stats = info.get("stats") or {}
    if stats:
        print("四属性  :")
        for k in ("str", "agi", "vit", "enr"):
            if k in stats:
                print(f"    {k:<4}= {stats[k]}")
    else:
        print("四属性  : -")

    resists = info.get("resists") or {}
    if resists:
        print("四抗    :")
        for k in ("fire", "lightning", "cold", "poison"):
            if k in resists:
                print(f"    {k:<10}= {_fmt_resist(resists[k])}")
    else:
        print("四抗    : -")

    combat = info.get("combat") or {}
    if combat:
        print("战斗属性:")
        for k, v in combat.items():
            print(f"    {k:<13}= {v}")
    else:
        print("战斗属性: -")

    raw = info.get("raw") or {}
    if raw:
        print("-" * 48)
        print("原始 OCR:")
        for k, v in raw.items():
            print(f"    {k:<6}= {v!r}")

    print("=" * 48)
