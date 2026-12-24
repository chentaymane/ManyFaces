"""SQLite persistence for profiles.

Metadata is stored as JSON in a single column so the schema never has to change as
the Profile model grows. The persistent browser data (cookies, storage) lives on
disk per-profile under PROFILES_DIR, not in this DB.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

from . import config
from .models import Profile, ProfileUpdate


_SCHEMA = """
    CREATE TABLE IF NOT EXISTS profiles (
        id         TEXT PRIMARY KEY,
        name       TEXT NOT NULL,
        data       TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
"""


@contextmanager
def _connect():
    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    # Wait instead of instantly failing with "database is locked" when two requests
    # (e.g. launching several profiles at once) write concurrently.
    try:
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(_SCHEMA)
        config.make_private(config.DB_PATH, 0o600)
        with conn:
            yield conn
    finally:
        conn.close()


def init() -> None:
    with _connect() as conn:
        conn.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create(profile: Profile) -> Profile:
    return create_many([profile])[0]


def create_many(profiles: list[Profile]) -> list[Profile]:
    """Insert profiles in one transaction: all of them are saved, or none."""
    for profile in profiles:
        # One timestamp each keeps "newest first" in creation order.
        profile.created_at = profile.updated_at = _now()
    with _connect() as conn:
        conn.executemany(
            "INSERT INTO profiles (id, name, data, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            [(p.id, p.name, p.model_dump_json(), p.created_at, p.updated_at) for p in profiles],
        )
        conn.commit()
    return profiles


def list_all() -> list[Profile]:
    with _connect() as conn:
        rows = conn.execute("SELECT data FROM profiles ORDER BY created_at DESC").fetchall()
    return [Profile.model_validate_json(r["data"]) for r in rows]


def profile_ids() -> list[str]:
    with _connect() as conn:
        return [row["id"] for row in conn.execute("SELECT id FROM profiles")]


def get(profile_id: str) -> Optional[Profile]:
    with _connect() as conn:
        row = conn.execute("SELECT data FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    return Profile.model_validate_json(row["data"]) if row else None


def update(profile_id: str, patch: ProfileUpdate) -> Optional[Profile]:
    with _connect() as conn:
        # Lock before reading: unrelated concurrent patches must not overwrite
        # each other's changes, or resurrect a concurrently deleted profile.
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT data FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        if row is None:
            return None
        data = Profile.model_validate_json(row["data"]).model_dump()
        data.update(patch.model_dump(exclude_unset=True))
        profile = Profile.model_validate(data)
        profile.updated_at = _now()
        conn.execute(
            "UPDATE profiles SET name = ?, data = ?, updated_at = ? WHERE id = ?",
            (profile.name, profile.model_dump_json(), profile.updated_at, profile_id),
        )
        conn.commit()
    return profile


def prepare_for_launch(profile: Profile, *, persist: bool = True) -> Profile:
    """Migrate a stored fingerprint to what the installed engine accepts, in place.

    Profiles created against an older Camoufox can hold values the current one
    rejects (a GPU pair no longer in its database aborts the launch) or would
    silently rewrite. `fingerprint.normalize` fixes them deterministically; the
    result is normally persisted so the dashboard shows what pages will see.
    Pass persist=False when a launch still needs to pass validation.
    """
    from .fingerprint import normalize
    from .models import FingerprintModel

    fp = profile.fingerprint.to_fingerprint()
    fixed = normalize(fp, seed=profile.id)
    if fixed != fp:
        profile.fingerprint = FingerprintModel.from_fingerprint(fixed)
        if persist:
            update(profile.id, ProfileUpdate(fingerprint=profile.fingerprint))
    return profile


def delete(profile_id: str) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        conn.commit()
        return cur.rowcount > 0
