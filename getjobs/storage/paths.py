"""Single source of truth for every runtime data location.

All mutable state lives under one directory (default ``<repo>/data``), which
can be relocated with ``GETJOBS_DATA_DIR``. Nothing under it is committed.
"""
from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.abspath(os.environ.get("GETJOBS_DATA_DIR", os.path.join(ROOT, "data")))

# Legacy location kept only so existing human-verification sessions are reused.
LEGACY_PROFILE_ROOT = os.path.join(ROOT, ".pw-profile")


def data_dir() -> str:
    os.makedirs(DATA_DIR, exist_ok=True)
    return DATA_DIR


def db_path() -> str:
    return os.path.join(data_dir(), "getjobs.db")


def profile_root() -> str:
    if os.path.isdir(LEGACY_PROFILE_ROOT) and not os.path.isdir(os.path.join(DATA_DIR, "profiles")):
        return LEGACY_PROFILE_ROOT
    p = os.path.join(data_dir(), "profiles")
    os.makedirs(p, exist_ok=True)
    return p


def profile_dir(platform: str) -> str:
    return os.path.join(profile_root(), platform)


def qr_preview_dir() -> str:
    p = os.path.join(data_dir(), "qr-preview")
    os.makedirs(p, exist_ok=True)
    return p


def resume_path() -> str:
    return os.path.join(data_dir(), "resume.png")


def legacy_db_path() -> str:
    """The pre-redesign database (db/getjobs.db), kept for backup reference only."""
    return os.path.join(ROOT, "db", "getjobs.db")
