"""SQLite storage for locations a device has actually used.

A saved row is a coordinate plus an anonymous device id - never an account,
phone number, email or IP. All sqlite calls run in a worker thread through
``asyncio.to_thread`` so the synchronous driver never blocks the event loop.

Dedupe happens on integer micro-degrees rather than raw REALs: GPS jitter in the
seventh decimal would otherwise mint a new row on every save. ``pincode_key``
folds NULL to '' because SQLite treats NULLs as distinct in a UNIQUE index, so a
NULL pincode would never match an existing row.
"""

import asyncio
import os
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = "data/locations.db"

CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS user_locations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id TEXT NOT NULL,
        lat REAL NOT NULL,
        lng REAL NOT NULL,
        pincode TEXT,
        label TEXT,
        area TEXT,
        city TEXT,
        state TEXT,
        source TEXT NOT NULL,
        created_at TEXT NOT NULL,
        last_used_at TEXT NOT NULL,
        use_count INTEGER NOT NULL DEFAULT 1,
        lat4 INTEGER NOT NULL,
        lng4 INTEGER NOT NULL,
        pincode_key TEXT NOT NULL DEFAULT ''
    )
"""

# Columns added after the first release; older dev databases lack them.
ADDED_COLUMNS = {
    "lat4": "INTEGER NOT NULL DEFAULT 0",
    "lng4": "INTEGER NOT NULL DEFAULT 0",
    "pincode_key": "TEXT NOT NULL DEFAULT ''",
}

BACKFILL = """
    UPDATE user_locations
    SET lat4 = CAST(ROUND(lat * 10000) AS INTEGER),
        lng4 = CAST(ROUND(lng * 10000) AS INTEGER),
        pincode_key = COALESCE(pincode, '')
"""

# The pre-migration table could hold many rows for one key; the unique index
# below cannot be built until the newest of each group is all that remains.
DEDUPE = """
    DELETE FROM user_locations
    WHERE id NOT IN (
        SELECT MAX(id)
        FROM user_locations
        GROUP BY device_id, lat4, lng4, pincode_key
    )
"""

CREATE_UNIQUE_INDEX = """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_user_locations_unique
        ON user_locations(device_id, lat4, lng4, pincode_key)
"""

CREATE_DEVICE_INDEX = """
    CREATE INDEX IF NOT EXISTS idx_user_locations_device
        ON user_locations(device_id, last_used_at DESC)
"""


def database_path() -> Path:
    """Resolve the store on every call so tests can redirect it via the env."""
    return Path(os.getenv("LOCATIONS_DB_PATH", DEFAULT_DB_PATH))


def open_connection() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    return connection


def _columns(connection: sqlite3.Connection) -> set[str]:
    return {row[1] for row in connection.execute("PRAGMA table_info(user_locations)")}


def _migrate_columns(connection: sqlite3.Connection) -> None:
    existing = _columns(connection)
    for name, definition in ADDED_COLUMNS.items():
        if name not in existing:
            connection.execute(
                f"ALTER TABLE user_locations ADD COLUMN {name} {definition}"
            )


def _init_sync() -> None:
    connection = open_connection()
    try:
        with connection:
            connection.execute(CREATE_TABLE)
            _migrate_columns(connection)
            connection.execute(BACKFILL)
            connection.execute(DEDUPE)
            connection.execute(CREATE_UNIQUE_INDEX)
            connection.execute(CREATE_DEVICE_INDEX)
    finally:
        connection.close()


async def init_db() -> None:
    await asyncio.to_thread(_init_sync)
