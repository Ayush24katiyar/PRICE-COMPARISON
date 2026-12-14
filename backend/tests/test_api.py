import pytest
from fastapi.testclient import TestClient

from app import main
from app.providers import registry
from app.routers import search as search_router


class StubBrowserEngine:
    """Replaces BrowserEngine so tests never launch a real browser."""

    def __init__(self, settings=None) -> None:
        self.settings = settings
        self.available = False

    async def start(self) -> None:
        self.available = True

    async def stop(self) -> None:
        self.available = False

    async def new_context(self):  # pragma: no cover - adapters are not registered
        raise NotImplementedError

    async def close_context(self, context) -> None:  # pragma: no cover
        return None


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "BrowserEngine", StubBrowserEngine)
    # These tests cover the spine, not installed adapters.
    monkeypatch.setattr(registry, "PROVIDERS", [])
    monkeypatch.setattr(registry, "configure", lambda browser: registry.PROVIDERS)
    with TestClient(main.create_app()) as test_client:
        yield test_client


def test_health(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200

    body = response.json()
    assert body["status"] == "ready"
    assert isinstance(body["browser_available"], bool)
    assert body["providers"] == []


def test_search_with_empty_registry(client: TestClient) -> None:
    response = client.get("/api/v1/search", params={"q": "milk"})
    assert response.status_code == 200

    body = response.json()
    assert body["results"] == []
    assert body["cheapest"] is None
    assert body["corrected_query"] == "milk"


def test_empty_query_is_rejected(client: TestClient) -> None:
    assert client.get("/api/v1/search", params={"q": ""}).status_code == 422
    assert client.get("/api/v1/search").status_code == 422


def test_out_of_range_coordinates_are_rejected(client: TestClient) -> None:
    assert (
        client.get(
            "/api/v1/search", params={"q": "milk", "lat": 999, "lng": 77.2}
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/v1/search", params={"q": "milk", "lat": 28.5, "lng": 999}
        ).status_code
        == 422
    )


def test_search_without_location_reports_default(client: TestClient) -> None:
    body = client.get("/api/v1/search", params={"q": "milk"}).json()
    assert body["default_location_used"] is True


def test_search_with_pin_is_not_the_default_location(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_coords_from(pin, lat, lng, default_lat, default_lng):
        return 12.9797, 77.5947

    monkeypatch.setattr(search_router, "coords_from", fake_coords_from)

    body = client.get(
        "/api/v1/search", params={"q": "milk", "pincode": "560001"}
    ).json()
    assert body["default_location_used"] is False
    assert body["location"] == {"lat": 12.9797, "lng": 77.5947}
