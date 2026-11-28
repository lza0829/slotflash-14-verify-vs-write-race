from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    # isolation_level=None：由 db() 显式 BEGIN IMMEDIATE / COMMIT，
    # 保证「读资格 -> 写资格」在同一把写锁内完成，杜绝 check-then-act 竞态。
    conn = sqlite3.connect(DB_PATH, timeout=10.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        # WAL + NORMAL：进程崩溃不丢已提交事务，仅在断电时可能回退最后一个事务，
        # 换来明显更低的提交延迟；写写仍由 BEGIN IMMEDIATE 串行。
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    except sqlite3.OperationalError:
        # 另一写者正持锁时设置 journal_mode 会失败；已建好的库本就是 WAL，忽略即可。
        pass
    return conn


@contextmanager
def db():
    """全局唯一写事务入口：同包校验推进与开写闪以此串行化（推吃写）。"""
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.OperationalError:
            pass
        raise
    finally:
        conn.close()


@contextmanager
def db_read():
    """只读投影：WAL 下取读快照，不抢写锁，供校验屏/列表反复轮询。"""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS firmwares (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          version TEXT NOT NULL,
          digest TEXT NOT NULL,
          verify_state TEXT NOT NULL,
          size_kb INTEGER NOT NULL DEFAULT 0,
          ready_at TEXT,
          verify_epoch INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          active_slot TEXT NOT NULL,
          watchdog_sec INTEGER NOT NULL DEFAULT 30
        );
        CREATE TABLE IF NOT EXISTS slots (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          slot_key TEXT NOT NULL,
          role TEXT NOT NULL,
          firmware_id INTEGER,
          write_state TEXT NOT NULL,
          boot_color TEXT NOT NULL DEFAULT '灰',
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id),
          UNIQUE(board_id, slot_key)
        );
        CREATE TABLE IF NOT EXISTS flash_orders (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          target_slot TEXT NOT NULL,
          firmware_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          note TEXT,
          created_at TEXT NOT NULL,
          stamp_epoch INTEGER NOT NULL DEFAULT 0,
          prev_write_state TEXT,
          prev_firmware_id INTEGER,
          receipt TEXT,
          receipt_at TEXT,
          void_reason TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id)
        );
        CREATE TABLE IF NOT EXISTS boot_chain (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL UNIQUE,
          pending_slot TEXT,
          color TEXT NOT NULL,
          fail_streak INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS rollback_policy (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          mode TEXT NOT NULL,
          hold_sec INTEGER NOT NULL DEFAULT 20
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        -- 入槽资格格：由校验戳授予/回收，是「包能否入槽」的唯一凭据。
        CREATE TABLE IF NOT EXISTS slot_eligibility (
          firmware_id INTEGER PRIMARY KEY,
          eligible INTEGER NOT NULL DEFAULT 0,
          stamp_epoch INTEGER NOT NULL DEFAULT 0,
          reason TEXT NOT NULL,
          updated_at TEXT,
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id)
        );
        -- 校写碰撞桶：推吃写臂下 winner 恒为「校验」；写侧只能记拒单/作废/拒收口/失据/补亮，
        -- 结构上排除「双成」。
        CREATE TABLE IF NOT EXISTS verify_write_collisions (
          id INTEGER PRIMARY KEY,
          firmware_id INTEGER NOT NULL,
          board_id INTEGER,
          slot_key TEXT,
          order_id INTEGER,
          winner TEXT NOT NULL CHECK (winner = '校验'),
          verify_outcome TEXT NOT NULL,
          write_outcome TEXT NOT NULL CHECK (
            write_outcome IN ('拒单', '作废', '拒收口', '失据', '补亮')
          ),
          stamp_epoch INTEGER NOT NULL DEFAULT 0,
          detail TEXT,
          at TEXT NOT NULL,
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id)
        );
        """
    )
    # 兼容既有库：增量补列，不重建表。
    _ensure_column(conn, "firmwares", "verify_epoch", "verify_epoch INTEGER NOT NULL DEFAULT 0")
    for col, ddl in (
        ("stamp_epoch", "stamp_epoch INTEGER NOT NULL DEFAULT 0"),
        ("prev_write_state", "prev_write_state TEXT"),
        ("prev_firmware_id", "prev_firmware_id INTEGER"),
        ("receipt", "receipt TEXT"),
        ("receipt_at", "receipt_at TEXT"),
        ("void_reason", "void_reason TEXT"),
    ):
        _ensure_column(conn, "flash_orders", col, ddl)
