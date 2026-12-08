from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS heads (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  media TEXT NOT NULL,
  state TEXT NOT NULL,
  pages_done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  head_id TEXT NOT NULL,
  pages INTEGER NOT NULL,
  status TEXT NOT NULL,
  queue_pos INTEGER NOT NULL DEFAULT 0,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS locks (
  head_id TEXT PRIMARY KEY,
  job_id INTEGER,
  held INTEGER NOT NULL DEFAULT 0,
  since TEXT
);
CREATE TABLE IF NOT EXISTS paper_path (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  jammed INTEGER NOT NULL DEFAULT 0,
  sheet_in_path INTEGER NOT NULL DEFAULT 0,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS policy (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  exclusive_mode TEXT NOT NULL,
  jam_fate TEXT NOT NULL,
  cancel_releases INTEGER NOT NULL,
  requeue_front INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL DEFAULT (datetime('now')),
  kind TEXT NOT NULL,
  detail TEXT NOT NULL
);
-- 暂存匣：与 jobs 是两张表。被剔除的排队稿要么整行消失（消失档），
-- 要么整行搬进这里（暂存档）。两张表互斥，绝不会同时出现同一个号，
-- 所以「消失」与「暂存」不会串档，可开打集合与暂存匣也永远对得上。
CREATE TABLE IF NOT EXISTS stash (
  job_id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  head_id TEXT NOT NULL,
  pages INTEGER NOT NULL,
  erased_pos INTEGER NOT NULL DEFAULT 0,
  note TEXT DEFAULT '',
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- 剔除收口登记：每一笔剔除都有一条记录，指向写到磁盘的剔除档。
-- 进程在提交前被杀 => 本表无此行 => 启动时回收游离剔除档，列上退回剔除前。
CREATE TABLE IF NOT EXISTS erase_ops (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER NOT NULL,
  mode TEXT NOT NULL,
  dir TEXT NOT NULL,
  file TEXT NOT NULL,
  snapshot TEXT NOT NULL,
  recalled INTEGER NOT NULL DEFAULT 0,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None：事务由我们显式 BEGIN/COMMIT 控制，
    # 这样写操作可以统一用 BEGIN IMMEDIATE（见 dbw）。
    con = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=30000")
    # 已建好则跳过 executescript：避免每条连接都抢写锁。
    has = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='stash'"
    ).fetchone()
    if not has:
        con.executescript(SCHEMA)
    return con


@contextmanager
def db():
    """只读访问，单条语句自动提交，不持写锁。"""
    con = connect()
    try:
        yield con
    finally:
        con.close()


@contextmanager
def dbr():
    """只读快照：多表对读（如合缝）时避免读到写入中途的撕裂。"""
    con = connect()
    con.execute("BEGIN")
    try:
        yield con
    except Exception:
        con.execute("ROLLBACK")
        raise
    else:
        con.execute("COMMIT")
    finally:
        con.close()


@contextmanager
def dbw(hold_ms: float = 0.0):
    """写访问。BEGIN IMMEDIATE 先把写锁抢到手，再读再改。

    这是「剔除飞行中」不串档的关键：剔除、开打手取下一笔、召回等所有
    写者都在同一把写锁上排队，且拿到锁之后**重新读取**当前落库状态。
    先读到「排队」再被别的写者剔除的旧快照，不可能再被盲目 UPDATE 覆盖：
    要么剔除先提交（拿到锁者已看不到该号），要么开打先提交（剔除者
    重读后发现已非排队而拒绝）。

    hold_ms>0 时在提交前插入一段可被杀死的窗口，仅供
    fixtures/kill_web_mid_erase.py 制造「剔除飞行中」；生产默认为 0。
    """
    con = connect()
    began = False
    try:
        con.execute("BEGIN IMMEDIATE")
        began = True
        yield con
    except Exception:
        if began:
            try:
                con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        raise
    else:
        if hold_ms and hold_ms > 0:
            import time

            # 测试夹具的确定性信号：进入「已改未提交」窗口时落一个 flag，
            # fixtures/kill_web_mid_erase.py 轮询到它再 SIGKILL，保证杀在窗口内。
            flag = DB_PATH.parent / "inkrun-erase.flying"
            try:
                flag.write_text("flying\n", encoding="utf-8")
            except OSError:
                pass
            time.sleep(hold_ms / 1000.0)
            try:
                flag.unlink()
            except FileNotFoundError:
                pass
        con.execute("COMMIT")
    finally:
        con.close()


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(con, sql, args=()):
    r = con.execute(sql, args).fetchone()
    return dict(r) if r else None


def log(con, kind: str, detail: str) -> None:
    con.execute("INSERT INTO events(kind, detail) VALUES (?, ?)", (kind, detail))
