"""Verify a clean checkout can bootstrap its SQLite schema (no private data shipped)."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from getjobs import db  # noqa: E402

EXPECTED_TABLES = {
    "config", "cookie", "ai", "boss_blacklist",
    "boss_config", "boss_data", "boss_option",
    "liepin_config", "liepin_data", "liepin_option",
    "job51_config", "job51_data", "job51_option",
    "zhilian_config", "zhilian_data", "zhilian_option",
}


def main() -> int:
    assert os.path.isfile(db.DB_PATH), "db/getjobs.db was not bootstrapped"
    tables = {r["name"] for r in db.rows("select name from sqlite_master where type='table'")}
    missing = EXPECTED_TABLES - tables
    assert not missing, "missing tables: %s" % sorted(missing)
    stats = db.stats("51job")
    assert set(stats) == {"total", "delivered", "platform"} and stats["platform"] == "51job"
    assert isinstance(db.all_kv(), dict)
    assert db.options("boss", "city") == [] or isinstance(db.options("boss", "city"), list)
    print("bootstrap OK: %d tables, stats/config/options queries work" % len(tables))
    return 0


if __name__ == "__main__":
    sys.exit(main())
