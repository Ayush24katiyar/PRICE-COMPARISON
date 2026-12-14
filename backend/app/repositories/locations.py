"""Persistence for saved user locations.

The interface is async and returns plain dicts, so a Postgres implementation can
replace the sqlite one without touching callers: only this module knows how the
rows are stored.
"""

import asyncio
from contextlib import closing
from datetime import datetime, timezone

from app.db.sqlite import open_connection

_COLUMNS = """
    id, device_id, lat, lng, pincode, label, area, city, state, source,
    created_at, last_used_at, use_count
"""

_UPSERT = f"""
    INSERT INTO user_locations (
        device_id, lat, lng, pincode, label, area, city, state, source,
        created_at, last_used_at, use_count, lat4, lng4, pincode_key
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
    ON CONFLICT(device_id, lat4, lng4, pincode_key) DO UPDATE SET
        last_used_at = ?,
        use_count = user_locations.use_count + 1,
        label = COALESCE(?, user_locations.label),
        area = COALESCE(?, user_locations.area),
        city = COALESCE(?, user_locations.city),
        state = COALESCE(?, user_locations.state)
    RETURNING {_COLUMNS}
"""

_RECENT = f"""
    SELECT {_COLUMNS}
    FROM user_locations
    WHERE device_id = ?
    ORDER BY last_used_at DESC, id DESC
    LIMIT ?
"""

_DELETE = "DELETE FROM user_locations WHERE id = ? AND device_id = ?"

_COUNT = "SELECT COUNT(*) FROM user_locations WHERE device_id = ?"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _micro(degrees: float) -> int:
    """Round half away from zero, like SQLite's ROUND(lat * 10000) backfill."""
    scaled = degrees * 10000
    return int(scaled + 0.5) if scaled >= 0 else int(scaled - 0.5)


class LocationRepository:
    async def upsert(
        self,
        device_id: str,
        lat: float,
        lng: float,
        pincode: str | None,
        label: str | None,
        area: str | None,
        city: str | None,
        state: str | None,
        source: str,
    ) -> dict:
        return await asyncio.to_thread(
            self._upsert,
            device_id,
            lat,
            lng,
            pincode,
            label,
            area,
            city,
            state,
            source,
        )

    async def recent(self, device_id: str, limit: int = 5) -> list[dict]:
        return await asyncio.to_thread(self._recent, device_id, limit)

    async def delete(self, device_id: str, location_id: int) -> bool:
        return await asyncio.to_thread(self._delete, device_id, location_id)

    async def count_for_device(self, device_id: str) -> int:
        return await asyncio.to_thread(self._count, device_id)

    @staticmethod
    def _upsert(
        device_id: str,
        lat: float,
        lng: float,
        pincode: str | None,
        label: str | None,
        area: str | None,
        city: str | None,
        state: str | None,
        source: str,
    ) -> dict:
        now = _now()
        with closing(open_connection()) as connection, connection:
            row = connection.execute(
                _UPSERT,
                (
                    device_id,
                    lat,
                    lng,
                    pincode,
                    label,
                    area,
                    city,
                    state,
                    source,
                    now,
                    now,
                    _micro(lat),
                    _micro(lng),
                    pincode or "",
                    now,
                    label,
                    area,
                    city,
                    state,
                ),
            ).fetchone()
        return dict(row)

    @staticmethod
    def _recent(device_id: str, limit: int) -> list[dict]:
        with closing(open_connection()) as connection:
            rows = connection.execute(_RECENT, (device_id, limit)).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _delete(device_id: str, location_id: int) -> bool:
        with closing(open_connection()) as connection, connection:
            cursor = connection.execute(_DELETE, (location_id, device_id))
        return cursor.rowcount > 0

    @staticmethod
    def _count(device_id: str) -> int:
        with closing(open_connection()) as connection:
            row = connection.execute(_COUNT, (device_id,)).fetchone()
        return int(row[0])


__all__ = ["LocationRepository"]
