# -*- coding: utf-8 -*-
"""业务读写接口：会话 / 局 / 物品 / 统计查询。

和 core.db 的分工：
  core.db          只管连接、建表、迁移
  core.repositories 只管 SQL 语句与结果整形

调用约定：所有写操作都要在 `with _lock, _cursor() as c:` 里做，
因为连接是全局单连接（check_same_thread=False），跨线程要靠这把锁串行化。
"""
import csv
import sqlite3
import time
import threading

from .config import MIN_RUN_SECONDS
from .db import get_conn

_lock = threading.RLock()


class _cursor:
    """拿到连接并自动 commit；不关闭连接本身。

    注意：不能用 contextlib.closing 包 get_conn()，否则第一次 with 结束
    就把连接关了，后续所有查询都会 ProgrammingError。
    """

    def __enter__(self):
        self.c = get_conn()
        return self.c

    def __exit__(self, *a):
        try:
            self.c.commit()
        except Exception:
            pass
        return False


# ============================================================
#  会话
# ============================================================
def session_start(slot: int) -> int:
    with _lock, _cursor() as c:
        cur = c.execute(
            "INSERT INTO sessions(slot, started_at) VALUES(?,?)", (slot, time.time())
        )
        return cur.lastrowid


def session_end(session_id: int):
    if not session_id:
        return
    with _lock, _cursor() as c:
        c.execute("UPDATE sessions SET ended_at=? WHERE id=?", (time.time(), session_id))


# ============================================================
#  局
# ============================================================
def run_open(session_id: int, slot: int, started_at: float, char: str = "") -> int:
    """开一局，返回 run_id。char 为空串表示未识别到。"""
    with _lock, _cursor() as c:
        n = c.execute(
            "SELECT COUNT(*) FROM runs WHERE session_id=?", (session_id,)
        ).fetchone()[0]
        cur = c.execute(
            """INSERT INTO runs(session_id, slot, seq, started_at, char)
               VALUES(?,?,?,?,?)""",
            (session_id, slot, n + 1, started_at, char or ""),
        )
        return cur.lastrowid


def run_close(run_id: int, ended_at: float, duration: float,
              frozen_sec: float = 0.0, char: str = None):
    """结束一局。char 传了才更新（自动识别模式下开局时可能还没认出来）。"""
    if run_id is None:
        return
    with _lock, _cursor() as c:
        if char is None:
            c.execute(
                """UPDATE runs SET ended_at=?, duration=?, frozen_sec=? WHERE id=?""",
                (ended_at, round(duration, 2), round(frozen_sec, 2), run_id),
            )
        else:
            c.execute(
                """UPDATE runs SET ended_at=?, duration=?, frozen_sec=?, char=? WHERE id=?""",
                (ended_at, round(duration, 2), round(frozen_sec, 2), char, run_id),
            )


def run_set_char(run_id: int, char: str):
    """开局后才识别出角色时补写"""
    if run_id is None or not char:
        return
    with _lock, _cursor() as c:
        c.execute("UPDATE runs SET char=? WHERE id=?", (char, run_id))


def run_add_frozen(run_id: int, delta: float):
    if run_id is None:
        return
    with _lock, _cursor() as c:
        c.execute(
            "UPDATE runs SET frozen_sec = COALESCE(frozen_sec,0)+? WHERE id=?",
            (delta, run_id),
        )


def run_discard(run_id: int):
    """废掉一局（时长太短/误触）"""
    if run_id is None:
        return
    with _lock, _cursor() as c:
        c.execute("DELETE FROM run_items WHERE run_id=?", (run_id,))
        c.execute("DELETE FROM runs WHERE id=?", (run_id,))


# ============================================================
#  物品
# ============================================================
def item_add(run_id, ts, name, rarity, importance, confidence, method, screenshot=None):
    if run_id is None:
        return
    with _lock, _cursor() as c:
        c.execute(
            """INSERT INTO run_items(run_id,ts,name,rarity,importance,confidence,method,screenshot)
               VALUES(?,?,?,?,?,?,?,?)""",
            (run_id, ts, name, rarity, importance, confidence, method, screenshot),
        )


def items_of(run_id):
    if run_id is None:
        return []
    with _lock, _cursor() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM run_items WHERE run_id=? ORDER BY ts", (run_id,)
        )]


# ============================================================
#  统计查询
# ============================================================
def _attach_items(rows):
    """把 SQLite Row 转 dict，并挂上 items 列表（供 RunRow 直接消费）"""
    out = []
    for r in rows:
        d = dict(r)
        d["items"] = items_of(d["id"])
        out.append(d)
    return out


def runs_of_history(slot, limit=100):
    if not slot:
        return []
    with _lock, _cursor() as c:
        rows = c.execute(
            "SELECT * FROM runs WHERE slot=? ORDER BY id DESC LIMIT ?",
            (slot, limit),
        ).fetchall()
    return _attach_items(rows)


def recent_runs(limit=100, slot=None):
    """最近 N 条已结束的局，新的在前。slot=None 表示两个实例混排。

    排序用 ``id DESC`` 而不是 ``started_at DESC``：同一秒开两局时
    started_at 相同，LIMIT 切边会不稳，导致统计卡和历史明细取到不同的 100 条。
    """
    with _lock, _cursor() as c:
        if slot is None:
            rows = c.execute(
                """SELECT * FROM runs
                   WHERE duration IS NOT NULL AND duration>=?
                   ORDER BY id DESC LIMIT ?""",
                (MIN_RUN_SECONDS, limit),
            ).fetchall()
        else:
            rows = c.execute(
                """SELECT * FROM runs
                   WHERE slot=? AND duration IS NOT NULL AND duration>=?
                   ORDER BY id DESC LIMIT ?""",
                (slot, MIN_RUN_SECONDS, limit),
            ).fetchall()
    return _attach_items(rows)


def _summary_row(c, where, params):
    r = c.execute(
        f"""SELECT COUNT(*) n,
                   COALESCE(SUM(duration),0) total,
                   COALESCE(AVG(duration),0) avg,
                   COALESCE(SUM(frozen_sec),0) frozen
            FROM runs WHERE {where}""",
        params,
    ).fetchone()
    return {"count": r["n"], "total": r["total"],
            "avg": r["avg"], "frozen": r["frozen"]}


def summary_all(slot):
    """该实例全部有效局（跨 session 累计）"""
    with _lock, _cursor() as c:
        return _summary_row(c, "slot=? AND duration IS NOT NULL AND duration>=?",
                            (slot, MIN_RUN_SECONDS))


def summary_recent(slot, limit=100):
    """最近 N 局（跨 session）"""
    with _lock, _cursor() as c:
        r = c.execute(
            """SELECT COUNT(*) n,
                      COALESCE(SUM(duration),0) total,
                      COALESCE(AVG(duration),0) avg,
                      COALESCE(SUM(frozen_sec),0) frozen
               FROM (SELECT duration, frozen_sec FROM runs
                     WHERE slot=? AND duration IS NOT NULL AND duration>=?
                     ORDER BY id DESC LIMIT ?)""",
            (slot, MIN_RUN_SECONDS, limit),
        ).fetchone()
    return {"count": r["n"], "total": r["total"],
            "avg": r["avg"], "frozen": r["frozen"]}


def session_summary(session_id):
    """本次会话（程序启动以来的累计）"""
    if not session_id:
        return {"count": 0, "total": 0, "avg": 0, "frozen": 0}
    with _lock, _cursor() as c:
        return _summary_row(c, "session_id=? AND duration IS NOT NULL AND duration>=?",
                            (session_id, MIN_RUN_SECONDS))


def stats_by_char(session_id=None, slot=None):
    """按角色分组统计。都不指定 -> 全库；只统计过 MIN_RUN_SECONDS 的局。"""
    where, params = ["duration IS NOT NULL", "duration >= ?"], [MIN_RUN_SECONDS]
    if session_id is not None:
        where.append("session_id = ?")
        params.append(session_id)
    if slot is not None:
        where.append("slot = ?")
        params.append(slot)

    sql = f"""
        SELECT COALESCE(NULLIF(char,''), '_unknown') AS char,
               COUNT(*)                   AS runs,
               COALESCE(SUM(duration),0)  AS total,
               COALESCE(AVG(duration),0)  AS avg,
               COALESCE(SUM(frozen_sec),0) AS frozen
        FROM runs
        WHERE {' AND '.join(where)}
        GROUP BY char
        ORDER BY runs DESC
    """
    with _lock, _cursor() as c:
        return [dict(r) for r in c.execute(sql, params)]


# ============================================================
#  导出
# ============================================================
def export_runs_csv(rows, path):
    """把 runs（已带 items）写成 CSV，返回 path。"""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["seq", "角色", "开始时间", "结束时间",
                    "用时(秒)", "冻结(秒)", "关键物品"])
        for r in rows:
            names = "; ".join(f"{i['name']}({i['importance']})"
                              for i in r["items"])
            w.writerow([
                r["seq"],
                r.get("char") or "",
                time.strftime("%Y-%m-%d %H:%M:%S",
                              time.localtime(r["started_at"])),
                time.strftime("%Y-%m-%d %H:%M:%S",
                              time.localtime(r["ended_at"])) if r["ended_at"] else "",
                r["duration"] or "", r["frozen_sec"] or "", names,
            ])
    return path

def profile_last(slot):
    """该实例最近一次识别到的角色名 / 幕，供「沿用上次」用。无记录返回 None。

    char 和 act 分开查：char 只认非空，避免新局开局写空把上局好记录遮蔽。
    """
    with _lock, _cursor() as c:
        rc = c.execute(
            """SELECT char FROM runs
               WHERE slot=? AND COALESCE(char,'')<>''
               ORDER BY id DESC LIMIT 1""", (slot,)).fetchone()
        ra = c.execute(
            """SELECT act FROM runs
               WHERE slot=? AND act IS NOT NULL
               ORDER BY id DESC LIMIT 1""", (slot,)).fetchone()
    char = (rc["char"] if rc else "") or ""
    act = ra["act"] if ra else None
    if act is None and not char:
        return None
    return {"char": char, "act": act}


def start_run(slot: int, session_id=None, act=None, char: str = "",
              started_at=None) -> int:
    """RunStore.start 的入口：没会话就补一个，返回 run_id。"""
    if not session_id:
        session_id = session_start(slot)
    rid = run_open(session_id, slot,
                   time.time() if started_at is None else started_at,
                   char or "")
    if act is not None:
        with _lock, _cursor() as c:
            _migrate(c)
            c.execute("UPDATE runs SET act=? WHERE id=?", (act, rid))
    return rid


def save_run(run_id=None, slot: int = 1, session_id=None, act=None, char: str = "",
             started_at=None, duration: float = 0.0, frozen_sec: float = 0.0,
             items=None):
    """RunStore.finish 的入口：收尾该局并写入本局物品。返回 run_id。"""
    items = list(items or [])
    duration = float(duration or 0.0)
    if started_at is None:
        started_at = time.time() - duration

    if run_id is None:                      # 没有开局记录（程序中途启动）
        run_id = start_run(slot=slot, session_id=session_id, act=act,
                           char=char or "", started_at=started_at)

    run_close(run_id, time.time(), duration, frozen_sec or 0.0,
              char=(char or None))
    if act is not None:
        with _lock, _cursor() as c:
            c.execute("UPDATE runs SET act=? WHERE id=?", (act, run_id))

    for it in items:
        name = (it.get("name") or "").strip()
        if not name:
            continue
        item_add(run_id, it.get("ts") or time.time(), name,
                 it.get("rarity"), int(it.get("importance") or 0),
                 it.get("confidence"), it.get("method"),
                 it.get("screenshot"))
    return run_id


def _migrate(c):
    cols = {r[1] for r in c.execute("PRAGMA table_info(runs)")}
    if "act" not in cols:
        c.execute("ALTER TABLE runs ADD COLUMN act INTEGER")
        print("[db] 迁移：runs 表新增 act 列")
        c.commit()

def keywords_all(only_enabled=True):
    with _lock, _cursor() as c:
        q = ("SELECT fragment, display, rarity, importance, source, enabled "
             "FROM keywords")
        if only_enabled:
            q += " WHERE enabled=1"
        q += " ORDER BY length(fragment) DESC"
        return [dict(r) for r in c.execute(q).fetchall()]


def keyword_upsert(fragment, rarity="unique", importance=2,
                   display="", source="manual", enabled=1):
    with _lock, _cursor() as c:
        c.execute(
            """INSERT INTO keywords(fragment, display, rarity, importance, source, enabled, ts)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(fragment) DO UPDATE SET
                 display=excluded.display, rarity=excluded.rarity,
                 importance=excluded.importance, source=excluded.source,
                 enabled=excluded.enabled, ts=excluded.ts""",
            (fragment, display, rarity, int(importance), source,
             int(enabled), time.time()))


def keyword_delete(fragment):
    with _lock, _cursor() as c:
        c.execute("DELETE FROM keywords WHERE fragment=?", (fragment,))


def keyword_count():
    with _lock, _cursor() as c:
        return c.execute("SELECT COUNT(*) FROM keywords").fetchone()[0]


def unknown_bump(counter):
    """counter: {text: 增量次数}，UPSERT 累加"""
    if not counter:
        return
    with _lock, _cursor() as c:
        now = time.time()
        c.executemany(
            """INSERT INTO unknown_texts(text, n, last_ts) VALUES(?,?,?)
               ON CONFLICT(text) DO UPDATE SET n=n+excluded.n, last_ts=excluded.last_ts""",
            [(k, int(v), now) for k, v in counter.items()])

def unknown_top(limit=50):
    with _lock, _cursor() as c:
        return [dict(r) for r in c.execute(
            "SELECT text, n, last_ts FROM unknown_texts ORDER BY n DESC LIMIT ?",
            (limit,)).fetchall()]


def unknown_drop(text):
    with _lock, _cursor() as c:
        c.execute("DELETE FROM unknown_texts WHERE text=?", (text,))


def item_delete(item_id):
    if item_id is None:
        return
    with _lock, _cursor() as c:
        c.execute("DELETE FROM run_items WHERE id=?", (item_id,))