# -*- coding: utf-8 -*-
"""D2R 掉落物关键词。词条唯一真相源是 keywords 表，本模块只做内存索引。

收录口径（用户定）：
  imp=2  20号以上符文、极品暗金、地狱火炬、毁灭小符、三把钥匙、完美宝石
  imp=1  无瑕宝石
  imp=0  其余全部丢弃

补词不用改代码：UI 框选 -> OCR -> 编辑 -> 存表 -> reload()。
"""
import re
import time

# ============ 符文 20-33：规则匹配，不进表 ============
RUNES = {
    "兰姆": 20, "普尔": 21, "乌姆": 22, "玛尔": 23,
    "伊司特": 24, "古尔": 25, "伐克斯": 26, "欧姆": 27,
    "罗": 28, "瑟": 29, "贝": 30, "扎哈": 31,
    "查姆": 32, "佐德": 33,
}
_RUNE_KEYS = sorted(RUNES, key=len, reverse=True)

# ============ 宝石：规则匹配，不进表 ============
GEM_KIND = ("紫宝石", "黄宝石", "蓝宝石", "绿宝石", "红宝石", "钻石")
GEM_PERFECT = "完美的"
GEM_FLAWLESS = "无瑕的"

NOISE = ("退去了", "加入了", "离开了", "已被击杀", "已被杀死",
         "无法", "需要等级", "耐久度", "获得了", "空间不足",
         "游戏已", "服务器", "已满")

# ============ 首次启动时灌进表里的内置词条 ============
_BUILTIN = {}

# ============ 内存索引 ============
_TABLE = {}      # fragment -> (rarity, imp)
_KEYS = []       # 按长度倒序的 fragment 列表
_loaded = False

# ============ 未收录池（内存攒，定时刷库）============
_unk = {}
_unk_dirty = False
_unk_last = 0.0

_QTY = re.compile(r"^\s*[\[\(（【]?\s*(?:[x×*]\s*\d+|\d+\s*[x×*])\s*[+＋]?\s*", re.I)
_SHORT = re.compile(r"([\u4e00-\u9fa5]{1,4})\s*#\s*(\d{1,2})")
_TRIM = "[]()（）【】+＋、,，.。:：-—_ 　\t\r\n"
_COLOR = re.compile(r"ÿc.", re.I)      # D2R 颜色码 ÿc5 / ÿc8


def clean_display(name):
    """剥颜色码、数量前缀、包围符号。UI 与 classify 共用。"""
    if not name:
        return ""
    s = _COLOR.sub("", str(name))
    s = _QTY.sub("", s.strip())
    return s.strip(_TRIM)


# 兼容旧名（icon_db 时代调用过）
_clean = clean_display


# ---------- 加载 ----------
def _seed_if_empty():
    from .repositories import keyword_count, keyword_upsert
    if keyword_count() > 0:
        return
    for frag, (rar, imp) in _BUILTIN.items():
        keyword_upsert(frag, rar, imp, source="builtin")


def reload():
    """从表重建内存索引。UI 保存后、程序启动时各调一次。"""
    global _TABLE, _KEYS, _loaded
    from .repositories import keywords_all
    try:
        _seed_if_empty()
        rows = keywords_all(only_enabled=True)
    except Exception as e:
        print(f"[loot_kw] 读表失败，退化为仅内置：{type(e).__name__}: {e}")
        rows = [{"fragment": k, "rarity": r, "importance": i} for k, (r, i) in _BUILTIN.items()]
    _TABLE = {r["fragment"]: (r["rarity"], int(r["importance"])) for r in rows}
    _KEYS = sorted(_TABLE, key=len, reverse=True)
    _loaded = True


def _ensure():
    if not _loaded:
        reload()


def count():
    _ensure()
    return len(_TABLE)

def add_keyword(fragment, rarity="unique", importance=2, display=""):
    """UI 收录入口：写表 + 立即重建内存。返回是否成功。"""
    frag = clean_display(fragment)
    try:
        imp = int(importance)
    except (TypeError, ValueError):
        imp = 2
    if not frag or imp <= 0:          # 0 表示不收录，直接拒
        return False
    from .repositories import keyword_upsert, unknown_drop
    try:
        keyword_upsert(frag, rarity or "unique", imp, display)
        unknown_drop(frag)
    except Exception as e:
        print(f"[loot_kw] 写表失败: {type(e).__name__}: {e}")
        return False
    reload()
    return True


def drop_keyword(fragment):
    from .repositories import keyword_delete
    keyword_delete(fragment)
    reload()


# ---------- 未收录池 ----------
def _record_unknown(text):
    global _unk_dirty, _unk_last
    if not text:
        return
    _unk[text] = _unk.get(text, 0) + 1
    _unk_dirty = True
    if time.time() - _unk_last > 30.0:
        flush_unknown()


def flush_unknown():
    global _unk_dirty, _unk_last
    if not _unk_dirty or not _unk:
        return
    from .repositories import unknown_bump
    try:
        unknown_bump(_unk)
    except Exception:
        pass
    _unk.clear()
    _unk_dirty = False
    _unk_last = time.time()


def unknown_top(n=50):
    """内存里攒的 + 已落库的合并，供 UI 列出。"""
    from .repositories import unknown_top as _top
    merged = {}
    try:
        for r in _top(n):
            merged[r["text"]] = merged.get(r["text"], 0) + r["n"]
    except Exception:
        pass
    for k, v in _unk.items():
        merged[k] = merged.get(k, 0) + v
    return sorted(merged.items(), key=lambda kv: -kv[1])[:n]


# ---------- 分类 ----------
def _match_rune(n):
    """返回 (符文名, 号数)；认不出返回 (None, None)。"""
    if "符文" in n:
        stem = n.split("符文")[0]
        for k in _RUNE_KEYS:
            if stem.endswith(k):
                return k, RUNES[k]
        return None, None
    m = _SHORT.search(n)
    if m and m.group(1) in RUNES:
        return m.group(1), RUNES[m.group(1)]
    return None, None


def guess(name):
    """宽松推测 (rarity, importance)。UI 清洗用，不做丢弃判断。"""
    _ensure()
    n = clean_display(name)
    if not n:
        return "unique", 2
    rn, _ = _match_rune(n)
    if rn:
        return "rune", 2
    if any(k in n for k in GEM_KIND):
        if GEM_PERFECT in n:
            return "gem", 2
        if GEM_FLAWLESS in n:
            return "gem", 1
        return "gem", 1
    for k in _KEYS:
        if k in n:
            rar, imp = _TABLE[k]
            return rar, imp
    return "unique", 2


def classify(name):
    """单条文本 -> (规范化名字, importance, rarity)。

    imp=0 表示丢弃。未收录的文本顺手记进 unknown_texts，
    供 UI 按频次列出后一键收录。
    """
    _ensure()
    n = clean_display(name)
    if not n:
        return "", 0, None
    if any(w in n for w in NOISE):
        return "", 0, None

    rn, no = _match_rune(n)
    if rn:
        return f"{rn}符文#{no}", 2, "rune"

    if any(k in n for k in GEM_KIND):
        if GEM_PERFECT in n:
            return n, 2, "gem"
        if GEM_FLAWLESS in n:
            return n, 1, "gem"
        return "", 0, None

    for k in _KEYS:
        if k in n:
            rar, imp = _TABLE[k]
            return n, imp, rar

    if len(n) >= 2 and not n.isdigit():
        _record_unknown(n)
    return "", 0, None


def reload_and_log():
    """启动时调一次，顺带打印表状况。"""
    reload()
    print(f"[loot_kw] 关键词 {count()} 条（含内置种子）")