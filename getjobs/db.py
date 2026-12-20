"""Compatibility facade - unchanged public surface, new storage foundation.

All persistence now lives in ``getjobs/storage`` (one WAL connection per
thread, versioned schema, canonical ``jobs`` table, repository layer).
This module keeps every symbol the 104 HTTP endpoints and workers already
use, so no caller had to change.
"""
from __future__ import annotations

import datetime
from contextlib import contextmanager

from .storage import compat, connection, paths, repository, schema

ROOT = paths.ROOT
DB_PATH = paths.db_path()
DATA_DIR = paths.DATA_DIR

CONFIG_TABLES = compat.CONFIG_TABLES
DATA_TABLES = compat.DATA_TABLES
OPTION_TABLES = compat.OPTION_TABLES
PLATFORMS = compat.PLATFORMS


def ensure_db():
    """Idempotent create/upgrade; safe on a clean clone, CI and every startup."""
    return schema.migrate()


ensure_db()


def now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def db():
    """Legacy transaction context, now backed by the shared thread connection."""
    with connection.transaction() as con:
        yield con


def rows(sql: str, args=()):
    return repository.q(sql, args)


def row(sql: str, args=()):
    return repository.q1(sql, args)


def scalar(sql: str, args=(), default=0):
    r = repository.q1(sql, args)
    return next(iter(r.values())) if r else default


def execute(sql: str, args=()):
    return repository.execute(sql, args)


def columns(table: str):
    return repository.columns(table)


def tables():
    return repository.tables()


# ---- domain helpers (thin delegates) ----
def config_row(table: str):
    return repository.config_row(table)


def update_config_row(table: str, payload: dict):
    return repository.update_config_row(table, payload)


def get_kv(key: str):
    return repository.get_kv(key)


def set_kv(key: str, value: str):
    return repository.set_kv(key, value)


def all_kv():
    return repository.all_kv()


def options(platform: str, type_=None):
    return repository.options(platform, type_)


def option_types(platform: str):
    return repository.option_types(platform)


def find_option_code(platform: str, raw: str):
    return repository.find_option_code(platform, raw)


def cookie(platform: str):
    return repository.cookie(platform)


def save_cookie(platform: str, value: str):
    return repository.save_cookie(platform, value)


def clear_cookie(platform: str):
    return repository.clear_cookie(platform)


def blacklist():
    return repository.blacklist()


def add_blacklist(type_: str, value: str):
    return repository.add_blacklist(type_, value)


def del_blacklist(id_: int):
    return repository.del_blacklist(id_)


def ai_config():
    return repository.ai_config()


def save_ai_config(introduce, prompt):
    return repository.save_ai_config(introduce, prompt)


def insert_job(platform: str, job: dict):
    return repository.insert_job(platform, job)


def list_data(platform: str, limit: int = 50, offset: int = 0):
    return repository.list_data(platform, limit, offset)


def stats(platform: str):
    return repository.stats(platform)


def storage_info():
    """Introspection for /api/playwright/diagnose and CI."""
    return {"data_dir": DATA_DIR, "db_path": DB_PATH,
            "schema_version": schema.SCHEMA_VERSION,
            "pragmas": connection.pragmas(),
            "tables": repository.tables()}
