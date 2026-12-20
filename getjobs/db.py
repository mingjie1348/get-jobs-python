"""SQLite access layer built on the standard library only.

The database file (db/getjobs.db) is the same one shipped with the original
Java release, so existing configuration / cookies / options are preserved.
"""
from __future__ import annotations

import datetime
import json
import os
import sqlite3
from contextlib import contextmanager

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "db", "getjobs.db")


SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


def ensure_db():
    """Bootstrap an empty database on a clean clone / CI (no private data shipped).

    The real db/getjobs.db is gitignored; without this, every SQLite-backed
    endpoint would fail on a fresh checkout and in GitHub Actions.
    """
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    if os.path.exists(DB_PATH):
        return
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        ddl = f.read()
    con = sqlite3.connect(DB_PATH, timeout=15)
    try:
        con.executescript(ddl)
        con.commit()
    finally:
        con.close()


ensure_db()

# whitelists: table names never come from user input
CONFIG_TABLES = {
    "boss": "boss_config",
    "liepin": "liepin_config",
    "51job": "job51_config",
    "zhilian": "zhilian_config",
}
DATA_TABLES = {
    "boss": "boss_data",
    "liepin": "liepin_data",
    "51job": "job51_data",
    "zhilian": "zhilian_data",
}
OPTION_TABLES = {
    "boss": "boss_option",
    "liepin": "liepin_option",
    "51job": "job51_option",
    "zhilian": "zhilian_option",
}
PLATFORMS = tuple(CONFIG_TABLES.keys())


def now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def db():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def rows(sql: str, args=()):
    with db() as con:
        return [dict(r) for r in con.execute(sql, args)]


def row(sql: str, args=()):
    with db() as con:
        r = con.execute(sql, args).fetchone()
        return dict(r) if r else None


def scalar(sql: str, args=(), default=0):
    with db() as con:
        r = con.execute(sql, args).fetchone()
        return r[0] if r else default


def execute(sql: str, args=()):
    with db() as con:
        return con.execute(sql, args).lastrowid


def columns(table: str):
    return [r["name"] for r in rows("pragma table_info(%s)" % table)]


def config_row(table: str):
    return row("select * from %s order by id limit 1" % table)


def update_config_row(table: str, payload: dict):
    """Update only columns that exist in the table; JSON-ish values stay strings."""
    allowed = set(columns(table)) - {"id", "created_at"}
    current = config_row(table) or {}
    keys = [k for k in payload if k in allowed]
    if not keys:
        return current
    sets = ", ".join("%s = ?" % k for k in keys)
    values = [_normalize(payload[k]) for k in keys] + [current.get("id", 1)]
    execute("update %s set %s, updated_at = ? where id = ?" % (table, sets),
            values[:-1] + [now(), values[-1]])
    return config_row(table)


def _normalize(v):
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, bool):
        return int(v)
    return v


def get_kv(key: str):
    r = row("select * from config where config_key = ?", (key,))
    return r


def set_kv(key: str, value: str):
    r = get_kv(key)
    if r:
        execute("update config set config_value = ?, updated_at = ? where id = ?",
                (value, now(), r["id"]))
    else:
        execute("insert into config (config_key, config_value, config_type, category, created_at, updated_at)"
               " values (?, ?, 'string', 'ai', ?, ?)", (key, value, now(), now()))
    return get_kv(key)


def all_kv():
    return {r["config_key"]: r for r in rows("select * from config")}


def options(platform: str, type_: str | None = None):
    table = OPTION_TABLES[platform]
    if type_:
        return rows("select name, code, type from %s where type = ? order by sort_order, id" % table, (type_,))
    return rows("select name, code, type from %s order by type, sort_order, id" % table)


def option_types(platform: str):
    return [r["type"] for r in rows("select distinct type from %s order by type" % OPTION_TABLES[platform])]


def cookie(platform: str):
    return row("select * from cookie where platform = ?", (platform,))


def save_cookie(platform: str, value: str):
    r = cookie(platform)
    if r:
        execute("update cookie set cookie_value = ?, remark = ?, updated_at = ? where id = ?",
                (value, "python", now(), r["id"]))
    else:
        execute("insert into cookie (platform, cookie_value, remark, created_at, updated_at)"
               " values (?, ?, 'python', ?, ?)", (platform, value, now(), now()))
    return cookie(platform)


def clear_cookie(platform: str):
    return save_cookie(platform, "")


def blacklist():
    return rows("select * from boss_blacklist order by id desc")


def add_blacklist(type_: str, value: str):
    return execute("insert into boss_blacklist (type, value, created_at, updated_at)"
                   " values (?, ?, ?, ?)", (type_, value, now(), now()))


def del_blacklist(id_: int):
    execute("delete from boss_blacklist where id = ?", (id_,))
    return True


def ai_config():
    return row("select * from ai order by id limit 1")


def save_ai_config(introduce: str | None, prompt: str | None):
    cur = ai_config() or {}
    sets, vals = [], []
    for k, v in (("introduce", introduce), ("prompt", prompt)):
        if v is not None:
            sets.append("%s = ?" % k)
            vals.append(v)
    if not sets:
        return cur
    vals.extend([now(), cur.get("id", 1)])
    execute("update ai set %s, updated_at = ? where id = ?" % ", ".join(sets), vals)
    return ai_config()


def list_data(platform: str, limit: int = 50, offset: int = 0):
    return rows("select * from %s order by rowid desc limit ? offset ?" %
                (DATA_TABLES[platform]), (limit, offset))


def stats(platform: str):
    table = DATA_TABLES[platform]
    total = scalar("select count(*) from %s" % table)
    delivered_col = "delivered" if "delivered" in columns(table) else (
        "delivery_status" if "delivery_status" in columns(table) else None)
    delivered = 0
    if delivered_col:
        delivered = scalar("select count(*) from %s where %s not in ('', '0', '未投递', null)"
                           % (table, delivered_col))
    return {"total": total, "delivered": delivered, "platform": platform}
