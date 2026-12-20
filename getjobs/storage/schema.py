"""Versioned, idempotent schema creation and public-dictionary seeding.

One table per concern instead of four near-duplicates per platform. The
version lives in ``PRAGMA user_version`` plus ``schema_meta`` so future
migrations can be applied in order without destroying data.
"""
from __future__ import annotations

import datetime
import json
import os

from . import connection

SCHEMA_VERSION = 2
SEED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "options_seed.json")

DDL = """
CREATE TABLE IF NOT EXISTS jobs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    platform        TEXT NOT NULL,
    job_key         TEXT,
    job_name        TEXT,
    company_name    TEXT,
    salary          TEXT,
    location        TEXT,
    experience      TEXT,
    degree          TEXT,
    job_link        TEXT,
    hr_name         TEXT,
    hr_position     TEXT,
    delivery_status TEXT,
    raw             TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT,
    updated_at      TEXT,
    UNIQUE (platform, job_key)
);
CREATE INDEX IF NOT EXISTS idx_jobs_platform_created ON jobs(platform, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_platform_name ON jobs(platform, job_name);

CREATE TABLE IF NOT EXISTS platform_config (
    platform    TEXT PRIMARY KEY,
    settings    TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT,
    updated_at  TEXT
);

CREATE TABLE IF NOT EXISTS platform_option (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    platform    TEXT NOT NULL,
    type        TEXT NOT NULL,
    name        TEXT NOT NULL,
    code        TEXT NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (platform, type, name, code)
);
CREATE INDEX IF NOT EXISTS idx_option_lookup ON platform_option(platform, type);
CREATE INDEX IF NOT EXISTS idx_option_name ON platform_option(platform, name, code);

CREATE TABLE IF NOT EXISTS config (
    config_key    TEXT PRIMARY KEY,
    config_value  TEXT,
    config_type   TEXT NOT NULL DEFAULT 'string',
    category      TEXT NOT NULL DEFAULT 'general',
    description   TEXT,
    created_at    TEXT,
    updated_at    TEXT
);

CREATE TABLE IF NOT EXISTS cookie (
    platform      TEXT PRIMARY KEY,
    cookie_value  TEXT NOT NULL,
    remark        TEXT,
    created_at    TEXT,
    updated_at    TEXT
);

CREATE TABLE IF NOT EXISTS ai (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    introduce    TEXT,
    prompt       TEXT,
    created_at   TEXT,
    updated_at   TEXT
);

CREATE TABLE IF NOT EXISTS blacklist (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    platform    TEXT NOT NULL DEFAULT 'boss',
    type        TEXT NOT NULL,
    value       TEXT NOT NULL,
    created_at  TEXT,
    updated_at  TEXT,
    UNIQUE (platform, type, value)
);

CREATE TABLE IF NOT EXISTS schema_meta (
    version     INTEGER NOT NULL,
    applied_at  TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _seed_options(con) -> int:
    """Load the public city/salary/industry dictionaries (no private data)."""
    if con.execute("select count(*) from platform_option").fetchone()[0]:
        return 0
    if not os.path.isfile(SEED_PATH):
        return 0
    with open(SEED_PATH, encoding="utf-8") as f:
        seed = json.load(f)
    n = 0
    for platform, rows in seed.items():
        con.executemany(
            "insert or ignore into platform_option (platform, type, name, code, sort_order)"
            " values (?, ?, ?, ?, ?)",
            [(platform, r["type"], r["name"], r["code"], r.get("sort_order", 0))
             for r in rows])
        n += len(rows)
    return n


def _seed_platform_configs(con) -> int:
    """One config row per platform so the legacy config endpoints always return a row."""
    n = 0
    for platform in ("boss", "liepin", "51job", "zhilian"):
        cur = con.execute(
            "insert or ignore into platform_config (platform, settings, created_at, updated_at)"
            " values (?, '{}', ?, ?)", (platform, now(), now()))
        n += cur.rowcount
    return n


def migrate() -> dict:
    """Create/upgrade the database. Safe to call on every startup."""
    con = connection.connection()
    con.executescript(DDL)
    _seed_platform_configs(con)
    current = con.execute("PRAGMA user_version").fetchone()[0]
    if current < SCHEMA_VERSION:
        # Future migrations go here, ordered by version, e.g.:
        # if current < 2: con.executescript(V2_DELTA)
        con.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)
        con.execute("insert into schema_meta (version, applied_at) values (?, ?)",
                    (SCHEMA_VERSION, now()))
    seeded = _seed_options(con)
    con.commit()
    return {"version": SCHEMA_VERSION, "previous_version": current, "seeded_options": seeded}
