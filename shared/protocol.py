# -*- coding: utf-8 -*-
"""客户端与服务端的唯一契约。

两边都只 import 这个模块，不 import 对方的代码。
改协议 = 改这里 + bump PROTO_VERSION。
"""
import time

PROTO_VERSION = 1

# 只收这些字段。绝不包含：账号、窗口标题、文件路径、IP、机器名。
# char_* 是玩家主动点 ↗ 时的展示信息，视为公开播报内容。
ALLOWED_FIELDS = ("act", "item", "rarity", "run_sec", "client_id",
                  "char_name", "char_cls", "char_lv")

# 服务端不接受的物品名（防随手刷屏）
BLOCKED_WORDS = ("测试", "test", "asdf", "aaa")


def make_event(client_id, act, item, rarity=0, run_sec=0,
               char_name="", char_cls="", char_lv=""):
    item = (item or "").strip()
    if not item or len(item) > 40:
        return None
    low = item.lower()
    if any(w in low for w in BLOCKED_WORDS):
        return None
    return {
        "v": PROTO_VERSION,
        "client_id": (client_id or "")[:32],
        "act": (act or "").strip()[:24],
        "item": item,
        "rarity": int(rarity or 0),
        "run_sec": int(run_sec or 0),
        "char_name": (char_name or "").strip()[:24],
        "char_cls": (char_cls or "").strip()[:12],
        "char_lv": (char_lv or "").strip()[:3],
        "ts": int(time.time()),
    }


def event_key(ev):
    """去重键：同一 client 同一物品 60 秒内只算一次。

    没有这个，同一次掉落会被 200ms 轮询重复上报几十条。
    """
    return f"{ev['client_id']}|{ev['item']}|{ev['ts'] // 60}"