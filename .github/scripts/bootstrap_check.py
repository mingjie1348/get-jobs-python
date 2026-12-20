"""Verify a clean checkout bootstraps the versioned storage foundation."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from getjobs import db  # noqa: E402

CANONICAL_TABLES = {"jobs", "platform_config", "platform_option", "config",
                    "cookie", "ai", "blacklist", "schema_meta"}
SEED_COUNTS = {"boss": 579, "liepin": 14, "51job": 39, "zhilian": 42}


def main() -> int:
    info = db.storage_info()
    assert info["schema_version"] == 2, "schema version not applied"
    assert info["pragmas"]["journal_mode"] == "wal", "WAL not enabled"
    assert info["pragmas"]["user_version"] == 2
    assert CANONICAL_TABLES <= set(info["tables"]), "canonical tables missing: %s" % (
        CANONICAL_TABLES - set(info["tables"]))
    assert os.path.isfile(db.DB_PATH), "database was not bootstrapped"

    for platform, expected in SEED_COUNTS.items():
        got = len(db.options(platform))
        assert got == expected, "%s options: expected %d, got %d" % (platform, expected, got)
    assert db.find_option_code("zhilian", "上海") == "538", "option dictionary unusable"

    stats = db.stats("51job")
    assert set(stats) == {"total", "delivered", "platform"} and stats["platform"] == "51job"
    assert isinstance(db.all_kv(), dict)
    assert db.config_row("boss_config") is None or "keywords" in db.config_row("boss_config")

    print("storage bootstrap OK: v%s, %d tables, WAL, %d public option rows" %
          (info["schema_version"], len(info["tables"]), sum(SEED_COUNTS.values())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
