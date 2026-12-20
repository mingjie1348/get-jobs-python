"""Repository layer: all reads/writes go through here, none through raw SQL strings.

``jobs`` is the single canonical table; ``raw`` keeps every platform-specific
field as JSON so the legacy per-platform column shapes can be reconstructed
exactly when serving the unchanged HTTP API.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from . import compat, connection

CANONICAL_FIELDS = ("job_key", "job_name", "company_name", "salary", "location",
                    "experience", "degree", "job_link", "hr_name", "hr_position",
                    "delivery_status")


def now() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _normalize(v):
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, bool):
        return int(v)
    return v


def q(sql: str, args=()) -> list[dict]:
    return [dict(r) for r in connection.connection().execute(sql, args)]


def q1(sql: str, args=()):
    r = connection.connection().execute(sql, args).fetchone()
    return dict(r) if r else None


def execute(sql: str, args=()):
    with connection.transaction() as con:
        return con.execute(sql, args).lastrowid


def columns(logical_table: str) -> list[str]:
    if logical_table in compat.LEGACY_CONFIG_COLUMNS:
        return list(compat.LEGACY_CONFIG_COLUMNS[logical_table])
    if logical_table in compat.LEGACY_DATA_COLUMNS:
        return list(compat.LEGACY_DATA_COLUMNS[logical_table])
    if logical_table in compat.OPTION_TABLE_TO_PLATFORM:
        return list(compat.LEGACY_OPTION_COLUMNS)
    return [r["name"] for r in q("pragma table_info(%s)" % logical_table)]


def tables() -> list[str]:
    return [r["name"] for r in q("select name from sqlite_master where type='table' order by name")]


# ------------------------------------------------------------------ config
def config_row(logical_table: str):
    platform = compat.CONFIG_TABLE_TO_PLATFORM.get(logical_table)
    if not platform:
        return None
    r = q1("select * from platform_config where platform = ?", (platform,))
    if not r:
        return None
    try:
        settings = json.loads(r["settings"] or "{}")
    except (ValueError, TypeError):
        settings = {}
    out = {c: None for c in compat.LEGACY_CONFIG_COLUMNS[logical_table]}
    out.update({k: v for k, v in settings.items() if k in out})
    out["id"] = 1
    out["created_at"] = r["created_at"]
    out["updated_at"] = r["updated_at"]
    return out


def update_config_row(logical_table: str, payload: dict):
    platform = compat.CONFIG_TABLE_TO_PLATFORM.get(logical_table)
    if not platform:
        return None
    allowed = set(compat.LEGACY_CONFIG_COLUMNS[logical_table]) - {"id", "created_at", "updated_at"}
    r = q1("select * from platform_config where platform = ?", (platform,))
    try:
        settings = json.loads(r["settings"]) if r and r["settings"] else {}
    except (ValueError, TypeError):
        settings = {}
    for k, v in payload.items():
        if k in allowed:
            settings[k] = _normalize(v)
    with connection.transaction() as con:
        if r:
            con.execute("update platform_config set settings = ?, updated_at = ? where platform = ?",
                        (json.dumps(settings, ensure_ascii=False), now(), platform))
        else:
            con.execute("insert into platform_config (platform, settings, created_at, updated_at)"
                        " values (?, ?, ?, ?)",
                        (platform, json.dumps(settings, ensure_ascii=False), now(), now()))
    return config_row(logical_table)


# ------------------------------------------------------------------ kv / ai / cookie / blacklist
def get_kv(key: str):
    return q1("select * from config where config_key = ?", (key,))


def set_kv(key: str, value: str):
    with connection.transaction() as con:
        con.execute(
            "insert into config (config_key, config_value, config_type, category, created_at, updated_at)"
            " values (?, ?, 'string', 'ai', ?, ?)"
            " on conflict(config_key) do update set config_value = excluded.config_value,"
            " updated_at = excluded.updated_at",
            (key, str(value), now(), now()))
    return get_kv(key)


def all_kv():
    return {r["config_key"]: r for r in q("select * from config")}


def ai_config():
    return q1("select * from ai order by id limit 1")


def save_ai_config(introduce, prompt):
    cur = ai_config() or {}
    sets, vals = [], []
    for k, v in (("introduce", introduce), ("prompt", prompt)):
        if v is not None:
            sets.append("%s = ?" % k)
            vals.append(v)
    if not sets:
        return cur
    vals.extend([now(), cur.get("id", 1)])
    with connection.transaction() as con:
        con.execute("update ai set %s, updated_at = ? where id = ?" % ", ".join(sets), vals)
    return ai_config()


def cookie(platform: str):
    return q1("select * from cookie where platform = ?", (platform,))


def save_cookie(platform: str, value: str):
    with connection.transaction() as con:
        con.execute(
            "insert into cookie (platform, cookie_value, remark, created_at, updated_at)"
            " values (?, ?, 'python', ?, ?)"
            " on conflict(platform) do update set cookie_value = excluded.cookie_value,"
            " remark = excluded.remark, updated_at = excluded.updated_at",
            (platform, str(value), now(), now()))
    return cookie(platform)


def clear_cookie(platform: str):
    return save_cookie(platform, "")


def blacklist():
    return q("select * from blacklist order by id desc")


def add_blacklist(type_: str, value: str):
    return execute("insert or ignore into blacklist (platform, type, value, created_at, updated_at)"
                   " values ('boss', ?, ?, ?, ?)", (type_, value, now(), now()))


def del_blacklist(id_: int):
    execute("delete from blacklist where id = ?", (id_,))
    return True


# ------------------------------------------------------------------ options
def options(platform: str, type_: str | None = None):
    if type_:
        return q("select name, code, type from platform_option where platform = ? and type = ?"
                 " order by sort_order, id", (platform, type_))
    return q("select name, code, type from platform_option where platform = ?"
             " order by type, sort_order, id", (platform,))


def option_types(platform: str):
    return [r["type"] for r in q(
        "select distinct type from platform_option where platform = ? order by type", (platform,))]


def find_option_code(platform: str, raw: str):
    """Resolve a city/salary name or code for search-URL building."""
    r = q1("select code from platform_option where platform = ? and (name = ? or code = ?)"
           " order by sort_order, id limit 1", (platform, raw, raw))
    return str(r["code"]) if r else None


# ------------------------------------------------------------------ jobs
def _job_key(job: dict) -> str:
    for k in ("job_id", "encrypt_id", "job_link", "job_url"):
        v = job.get(k)
        if v:
            return str(v)
    basis = "|".join(str(job.get(k) or "") for k in ("job_name", "job_title",
                                                      "company_name", "comp_name", "salary"))
    return "h-" + hashlib.sha1(basis.encode("utf-8", "replace")).hexdigest()[:24]


def insert_job(platform: str, job: dict) -> bool:
    """Upsert-free idempotent insert (unique on platform+job_key)."""
    if not job:
        return False
    canonical = {}
    for legacy, canon in compat.FIELD_MAP.items():
        if job.get(legacy) is not None and canon not in canonical:
            canonical[canon] = job[legacy]
    raw = {k: v for k, v in job.items() if v is not None}
    extra = {k: v for k, v in canonical.items() if k != "job_key"}
    cols = ["platform", "job_key", "raw", "created_at", "updated_at"] + list(extra)
    vals = [platform, _job_key(job), json.dumps(raw, ensure_ascii=False), now(), now()] + list(extra.values())
    try:
        with connection.transaction() as con:
            con.execute("insert or ignore into jobs (%s) values (%s)" %
                        (", ".join(cols), ", ".join("?" for _ in cols)), vals)
        return True
    except Exception:
        return False


def _legacy_row(platform: str, r: dict) -> dict:
    logical = compat.DATA_TABLES[platform]
    cols = compat.LEGACY_DATA_COLUMNS[logical]
    try:
        raw = json.loads(r["raw"] or "{}")
    except (ValueError, TypeError):
        raw = {}
    out = {c: raw.get(c) for c in cols}
    for key, value in (("id", r["id"]), ("created_at", r["created_at"]),
                       ("updated_at", r["updated_at"]), ("update_time", r["updated_at"]),
                       ("create_time", r["created_at"])):
        if key in out:
            out[key] = value
    # canonical values fill legacy aliases that were not in raw
    for canon, legacy in compat.CANONICAL_TO_LEGACY.items():
        if legacy in out and out[legacy] is None and r.get(canon) is not None:
            out[legacy] = r[canon]
    return out


def list_data(platform: str, limit: int = 50, offset: int = 0):
    rows = q("select * from jobs where platform = ? order by id desc limit ? offset ?",
             (platform, limit, offset))
    return [_legacy_row(platform, r) for r in rows]


def stats(platform: str):
    total = q1("select count(*) as n from jobs where platform = ?", (platform,))["n"]
    delivered = q1("select count(*) as n from jobs where platform = ?"
                   " and delivery_status is not null and delivery_status not in ('', '0', '未投递')",
                   (platform,))["n"]
    return {"total": total, "delivered": delivered, "platform": platform}
