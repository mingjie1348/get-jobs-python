"""SQLite connection management: one WAL connection per thread, explicit transactions.

Before the redesign every helper opened and closed a fresh connection, which
made concurrent daemon workers contend on the file without WAL. Now each
thread reuses a connection configured once, and ``transaction()`` commits or
rolls back atomically.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager

from . import paths

_local = threading.local()


def connection() -> sqlite3.Connection:
    con = getattr(_local, "con", None)
    if con is None:
        con = sqlite3.connect(paths.db_path(), timeout=30,
                             isolation_level="DEFERRED", check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=30000")
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA synchronous=NORMAL")
        _local.con = con
    return con


@contextmanager
def transaction():
    con = connection()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise


def close_thread_connection() -> None:
    con = getattr(_local, "con", None)
    if con is not None:
        con.close()
        _local.con = None


def pragmas() -> dict:
    con = connection()
    return {k: con.execute("PRAGMA %s" % k).fetchone()[0]
            for k in ("journal_mode", "busy_timeout", "foreign_keys", "user_version")}
