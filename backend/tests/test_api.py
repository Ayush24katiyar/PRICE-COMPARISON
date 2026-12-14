import pytest
from fastapi.testclient import TestClient

from app import main
from app.providers import registry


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
    assert body["status"] == "ok"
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
