import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.db import sqlite as db
from app.models.location import ResolvedLocation
from app.providers import registry
from app.repositories import locations as locations_repo
from app.repositories.locations import LocationRepository
from app.routers import location as location_router

DEVICE = "test-device-1"
OTHER_DEVICE = "test-device-2"

NOIDA = ResolvedLocation(
    pincode="201303",
    lat=28.5506021,
    lng=77.3505128,
    area="Sector 45",
    city="Noida",
    state="Uttar Pradesh",
    source="pincode",
)

EXPECTED_COLUMNS = {
    "id",
    "device_id",
    "lat",
    "lng",
    "pincode",
    "label",
    "area",
    "city",
    "state",
    "source",
    "created_at",
    "last_used_at",
    "use_count",
    "lat4",
    "lng4",
    "pincode_key",
}

OLD_SCHEMA = """
    CREATE TABLE user_locations (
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
        UNIQUE(device_id, lat, lng, pincode)
    )
"""

OLD_INSERT = """
    INSERT INTO user_locations (
        device_id, lat, lng, pincode, label, area, city, state, source,
        created_at, last_used_at, use_count
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


class StubBrowserEngine:
    """Replaces BrowserEngine so tests never launch a real browser."""

    def __init__(self, settings=None) -> None:
        self.settings = settings
        self.available = False

    async def start(self) -> None:
        self.available = True

    async def stop(self) -> None:
        self.available = False


async def fake_resolve(pincode: str) -> ResolvedLocation:
    return NOIDA


@pytest.fixture(autouse=True)
async def store(tmp_path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "locations.db"
    monkeypatch.setenv("LOCATIONS_DB_PATH", str(path))
    monkeypatch.setattr(location_router, "resolve_pincode", fake_resolve)
    await db.init_db()
    return path


@pytest.fixture()
def repo() -> LocationRepository:
    return LocationRepository()


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "BrowserEngine", StubBrowserEngine)
    monkeypatch.setattr(registry, "PROVIDERS", [])
    monkeypatch.setattr(registry, "configure", lambda browser: registry.PROVIDERS)
    with TestClient(main.create_app()) as test_client:
        yield test_client


async def test_init_db_is_idempotent(store, repo: LocationRepository) -> None:
    await db.init_db()
    await db.init_db()

    assert store.exists()
    assert await repo.count_for_device(DEVICE) == 0


async def test_schema_stores_no_identity(store) -> None:
    await db.init_db()

    with sqlite3.connect(store) as connection:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(user_locations)").fetchall()
        }

    assert columns == EXPECTED_COLUMNS
    forbidden = ("phone", "email", "mail", "ip", "address", "user", "name")
    assert not [column for column in columns if any(word in column for word in forbidden)]


async def test_upsert_then_recent_returns_it(repo: LocationRepository) -> None:
    saved = await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, "201303", "Home", "Sector 45", "Noida", "Uttar Pradesh", "pincode"
    )

    rows = await repo.recent(DEVICE)

    assert len(rows) == 1
    assert rows[0]["id"] == saved["id"]
    assert rows[0]["use_count"] == 1
    assert rows[0]["pincode"] == "201303"
    assert rows[0]["label"] == "Home"


async def test_second_upsert_increments_instead_of_duplicating(
    monkeypatch: pytest.MonkeyPatch, repo: LocationRepository
) -> None:
    stamps = iter(
        ["2026-01-01T00:00:00+00:00", "2026-01-01T00:05:00+00:00"]
    )
    monkeypatch.setattr(locations_repo, "_now", lambda: next(stamps))

    first = await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, "201303", "Home", "Sector 45", "Noida", "Uttar Pradesh", "pincode"
    )
    second = await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, "201303", "Home", "Sector 45", "Noida", "Uttar Pradesh", "pincode"
    )

    assert second["id"] == first["id"]
    assert second["use_count"] == 2
    assert second["last_used_at"] == "2026-01-01T00:05:00+00:00"
    assert await repo.count_for_device(DEVICE) == 1


async def test_recent_is_isolated_per_device_and_newest_first(
    repo: LocationRepository,
) -> None:
    await repo.upsert(DEVICE, 28.5506021, 77.3505128, "201303", "Home", None, "Noida", "Uttar Pradesh", "pincode")
    await repo.upsert(DEVICE, 28.6289, 77.2193, "110001", "Office", None, "New Delhi", "Delhi", "coords")
    await repo.upsert(OTHER_DEVICE, 12.9797, 77.5947, "560001", None, None, "Bengaluru", "Karnataka", "pincode")

    rows = await repo.recent(DEVICE)

    assert [row["label"] for row in rows] == ["Office", "Home"]
    assert await repo.count_for_device(OTHER_DEVICE) == 1
    assert (await repo.recent(OTHER_DEVICE))[0]["pincode"] == "560001"


async def test_delete_only_works_for_the_owning_device(
    repo: LocationRepository,
) -> None:
    saved = await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, "201303", "Home", "Sector 45", "Noida", "Uttar Pradesh", "pincode"
    )

    assert await repo.delete(OTHER_DEVICE, saved["id"]) is False
    assert await repo.count_for_device(DEVICE) == 1
    assert await repo.recent(OTHER_DEVICE) == []

    assert await repo.delete(DEVICE, saved["id"]) is True
    assert await repo.recent(DEVICE) == []


async def test_gps_jitter_without_pincode_still_merges(
    repo: LocationRepository,
) -> None:
    first = await repo.upsert(
        DEVICE, 28.5506021, 77.3505128, None, None, None, None, None, "coords"
    )
    second = await repo.upsert(
        DEVICE, 28.5506022, 77.3505128, None, None, None, None, None, "coords"
    )

    assert second["id"] == first["id"]
    assert second["use_count"] == 2
    assert await repo.count_for_device(DEVICE) == 1
    assert len(await repo.recent(DEVICE)) == 1


async def test_identical_coords_with_pincode_merge(repo: LocationRepository) -> None:
    first = await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, "201303", "Home", "Sector 45", "Noida", "Uttar Pradesh", "pincode"
    )
    second = await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, "201303", "Home", "Sector 45", "Noida", "Uttar Pradesh", "pincode"
    )

    assert second["id"] == first["id"]
    assert second["use_count"] == 2
    assert await repo.count_for_device(DEVICE) == 1


async def test_pincode_and_null_pincode_are_separate_rows(
    repo: LocationRepository,
) -> None:
    await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, "201303", None, "Sector 45", "Noida", "Uttar Pradesh", "pincode"
    )
    await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, None, None, None, None, None, "coords"
    )

    assert await repo.count_for_device(DEVICE) == 2


async def test_different_devices_with_same_coords_are_separate_rows(
    repo: LocationRepository,
) -> None:
    await repo.upsert(
        DEVICE, NOIDA.lat, NOIDA.lng, None, None, None, None, None, "coords"
    )
    await repo.upsert(
        OTHER_DEVICE, NOIDA.lat, NOIDA.lng, None, None, None, None, None, "coords"
    )

    assert await repo.count_for_device(DEVICE) == 1
    assert await repo.count_for_device(OTHER_DEVICE) == 1


async def test_init_db_migrates_an_existing_table(
    store, repo: LocationRepository
) -> None:
    for suffix in ("", "-wal", "-shm"):
        Path(f"{store}{suffix}").unlink(missing_ok=True)

    stamp = "2026-01-01T00:00:00+00:00"
    with sqlite3.connect(store) as connection:
        connection.execute(OLD_SCHEMA)
        connection.executemany(
            OLD_INSERT,
            [
                (DEVICE, 28.5506021, 77.3505128, None, "Old", None, None, None, "coords", stamp, stamp, 1),
                (DEVICE, 28.5506022, 77.3505128, None, "Newer", None, None, None, "coords", stamp, stamp, 3),
            ],
        )

    await db.init_db()

    with sqlite3.connect(store) as connection:
        connection.row_factory = sqlite3.Row
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(user_locations)").fetchall()
        }
        indexes = {
            row[1]
            for row in connection.execute("PRAGMA index_list(user_locations)").fetchall()
        }
        rows = connection.execute(
            "SELECT id, lat4, lng4, pincode_key, use_count, label FROM user_locations"
        ).fetchall()

    assert {"lat4", "lng4", "pincode_key"} <= columns
    assert "idx_user_locations_unique" in indexes
    assert len(rows) == 1
    kept = rows[0]
    assert (kept["lat4"], kept["lng4"], kept["pincode_key"]) == (285506, 773505, "")
    assert kept["label"] == "Newer"

    merged = await repo.upsert(
        DEVICE, 28.5506021, 77.3505128, None, None, None, None, None, "coords"
    )
    assert merged["id"] == kept["id"]
    assert merged["use_count"] == kept["use_count"] + 1


def test_api_save_recent_delete(client: TestClient) -> None:
    saved = client.post(
        "/api/v1/location/save",
        json={
            "device_id": DEVICE,
            "lat": NOIDA.lat,
            "lng": NOIDA.lng,
            "pincode": "201303",
            "label": "Home",
            "source": "pincode",
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["area"] == "Sector 45"
    assert body["city"] == "Noida"
    assert body["state"] == "Uttar Pradesh"
    assert body["use_count"] == 1

    recent = client.get("/api/v1/location/recent", params={"device_id": DEVICE})
    assert recent.status_code == 200, recent.text
    assert [row["id"] for row in recent.json()] == [body["id"]]

    deleted = client.delete(
        f"/api/v1/location/{body['id']}", params={"device_id": DEVICE}
    )
    assert deleted.status_code == 204

    assert client.get(
        "/api/v1/location/recent", params={"device_id": DEVICE}
    ).json() == []


def test_api_rejects_bad_lat_and_missing_device(client: TestClient) -> None:
    bad_lat = client.post(
        "/api/v1/location/save",
        json={"device_id": DEVICE, "lat": 999, "lng": NOIDA.lng},
    )
    assert bad_lat.status_code == 422

    # A missing device id fails both a body-level and a query-level save.
    missing_device = client.post(
        "/api/v1/location/save", json={"lat": NOIDA.lat, "lng": NOIDA.lng}
    )
    assert missing_device.status_code == 422
    assert client.get("/api/v1/location/recent").status_code == 422


def test_api_delete_with_wrong_device_is_404(client: TestClient) -> None:
    body = client.post(
        "/api/v1/location/save",
        json={"device_id": DEVICE, "lat": NOIDA.lat, "lng": NOIDA.lng},
    ).json()

    response = client.delete(
        f"/api/v1/location/{body['id']}", params={"device_id": OTHER_DEVICE}
    )

    assert response.status_code == 404
    assert len(
        client.get("/api/v1/location/recent", params={"device_id": DEVICE}).json()
    ) == 1
