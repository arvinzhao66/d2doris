# -*- coding: utf-8 -*-
"""SQLite 连接管理 + 建表/迁移。

单连接 + WAL，写操作在采集线程里做，读操作在 UI 线程做，SQLite 自己会串行化。
业务读写接口在 core.repositories，本模块只管"连得上、表结构对"。
"""
import os
import json
import time
import sqlite3
import threading

from .config import DB_PATH, MIN_RUN_SECONDS

_lock = threading.RLock()
_conn = None


def get_conn():
    """全局单连接。注意：不能用 contextlib.closing 包它，否则第一次 with 结束
    就把连接关了，后续所有查询都会 ProgrammingError: Cannot operate on a closed database."""
    global _conn
    if _conn is None:
        with _lock:
            if _conn is None:
                d = os.path.dirname(DB_PATH)
                if d:
                    os.makedirs(d, exist_ok=True)  # ← 加这行
                _conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
                _conn.row_factory = sqlite3.Row
                _conn.execute("PRAGMA journal_mode=WAL")
                _conn.execute("PRAGMA synchronous=NORMAL")
                _init(_conn)
    return _conn

def reset_conn():
    """测试 / 切换数据库文件用"""
    global _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
        _conn = None


def _has_column(c, table, col):
    """SQLite 的 ALTER TABLE ADD COLUMN 不支持 IF NOT EXISTS，手动查"""
    return any(r[1] == col for r in c.execute(f"PRAGMA table_info({table})"))


def _init(c):
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            slot        INTEGER NOT NULL,              -- 1 / 2
            started_at  REAL    NOT NULL,
            ended_at    REAL,
            note        TEXT
        );

        CREATE TABLE IF NOT EXISTS runs (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id   INTEGER NOT NULL REFERENCES sessions(id),
            slot         INTEGER NOT NULL,
            seq          INTEGER NOT NULL,             -- 该实例内的局序号
            started_at   REAL    NOT NULL,             -- 进入游戏的时刻（epoch）
            ended_at     REAL,                         -- 回到角色选择的时刻
            duration     REAL,                         -- 有效时长（秒，已扣暂停）
            char         TEXT    DEFAULT '',           -- 角色名（自动识别或指定）
            territory    TEXT,                         -- 刷点名（预留）
            frozen_sec   REAL    DEFAULT 0,            -- 本局被冻结的累计秒数
            act          INTEGER,                      -- 本局所在幕（1..5）
            note         TEXT
        );

        CREATE TABLE IF NOT EXISTS run_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id      INTEGER NOT NULL REFERENCES runs(id),
            ts          REAL    NOT NULL,
            name        TEXT    NOT NULL,
            rarity      TEXT,                          -- unique / set / rune / ...
            importance  INTEGER DEFAULT 0,             -- 0 普通 1 关注 2 重要
            confidence  REAL,
            method      TEXT,                          -- ocr / icon / study
            screenshot  TEXT                           -- 命中截图路径（可选）
        );

        CREATE INDEX IF NOT EXISTS idx_runs_slot   ON runs(slot, started_at);
        CREATE INDEX IF NOT EXISTS idx_items_run   ON run_items(run_id);
        
        CREATE TABLE IF NOT EXISTS keywords (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            fragment    TEXT    NOT NULL UNIQUE,   -- 匹配片段（短名优先命中）
            display     TEXT    DEFAULT '',        -- 展示名，空则用 fragment
            rarity      TEXT    DEFAULT 'unique',  -- unique/set/rune/gem/key/...
            importance  INTEGER DEFAULT 2,
            source      TEXT    DEFAULT 'manual',  -- builtin / manual
            enabled     INTEGER DEFAULT 1,
            ts          REAL
        );

        CREATE TABLE IF NOT EXISTS unknown_texts (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            text        TEXT    NOT NULL UNIQUE,   -- 读出但没收录的原文
            n           INTEGER DEFAULT 1,
            last_ts     REAL
        );

        CREATE INDEX IF NOT EXISTS idx_kw_frag ON keywords(fragment);
        CREATE INDEX IF NOT EXISTS idx_unk_n   ON unknown_texts(n DESC);
        """
    )

    # ---------- 迁移：老库补 char 列 ----------
    if not _has_column(c, "runs", "char"):
        c.execute("ALTER TABLE runs ADD COLUMN char TEXT DEFAULT ''")
        print("[db] 迁移：runs 表新增 char 列")

    # 补索引（char 列建好之后）
    c.execute("CREATE INDEX IF NOT EXISTS idx_runs_char ON runs(slot, char, started_at)")
    # 统计卡三套口径都按 (slot, id) 倒序切 LIMIT，覆盖 idx_runs_slot 的前缀
    c.execute("CREATE INDEX IF NOT EXISTS idx_runs_slot_id ON runs(slot, id)")

    c.commit()


# ============================================================
#  向后兼容重导出
# ============================================================
# 业务读写接口已迁到 core.repositories，这里保留同名导入，
# 让 `from .db import run_open` 之类的旧写法继续可用。
# 新代码请直接 from .repositories import ...
from .repositories import (          # noqa: E402,F401
    session_start, session_end,
    run_open, run_close, run_set_char, run_add_frozen, run_discard,
    item_add, items_of, item_delete,
    runs_of_history, recent_runs,
    summary_all, summary_recent, session_summary, stats_by_char,
    export_runs_csv, profile_last, start_run, save_run
)


def summary_by_slot(slot):
    """废弃别名：等价于 summary_all，保留以免旧调用报错"""
    return summary_all(slot)


def export_session_csv(session_id, path):
    """按会话导出 CSV（repositories.export_runs_csv 的会话版包装）"""
    return export_runs_csv(runs_of_history(session_id), path)
