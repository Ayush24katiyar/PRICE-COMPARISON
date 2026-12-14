import pytest
from fastapi.testclient import TestClient

from app import main
from app.core.config import Settings
from app.core.ratelimit import SlidingWindowLimiter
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


def _make_client(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> TestClient:
    monkeypatch.setattr(main, "BrowserEngine", StubBrowserEngine)
    monkeypatch.setattr(registry, "PROVIDERS", [])
    monkeypatch.setattr(registry, "configure", lambda browser: registry.PROVIDERS)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(search_router, "get_settings", lambda: settings)
    return TestClient(main.create_app())


def test_sliding_window_allows_up_to_limit_then_rejects() -> None:
    now = [0.0]
    limiter = SlidingWindowLimiter(limit=3, window=10.0, clock=lambda: now[0])

    assert limiter.allow("client") == (True, 0.0)
    assert limiter.allow("client") == (True, 0.0)
    assert limiter.allow("client") == (True, 0.0)

    allowed, retry_after = limiter.allow("client")
    assert allowed is False
    assert 0 < retry_after <= 10

    now[0] = 11.0
    assert limiter.allow("client") == (True, 0.0)


def test_zero_limit_disables_limiter() -> None:
    limiter = SlidingWindowLimiter(limit=0, window=10.0, clock=lambda: 0.0)

    for _ in range(5):
        assert limiter.allow("client") == (True, 0.0)


def test_limiter_evicts_least_recently_seen_key() -> None:
    limiter = SlidingWindowLimiter(
        limit=5, window=60.0, max_keys=2, clock=lambda: 0.0
    )

    assert limiter.allow("a")[0] is True
    assert limiter.allow("b")[0] is True
    # Refresh "a" so "b" becomes the least-recently-seen key.
    assert limiter.allow("a")[0] is True
    assert limiter.allow("c")[0] is True

    assert len(limiter._hits) == 2
    assert "b" not in limiter._hits
    assert list(limiter._hits) == ["a", "c"]


def test_search_route_returns_429_with_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(search_rate_limit=2, search_rate_window=60.0)
    client = _make_client(monkeypatch, settings)

    with client:
        assert client.get("/api/v1/search", params={"q": "milk"}).status_code == 200
        assert client.get("/api/v1/search", params={"q": "milk"}).status_code == 200

        response = client.get("/api/v1/search", params={"q": "milk"})
        assert response.status_code == 429
        assert response.json()["detail"] == (
            "Too many searches from this client; try again shortly."
        )
        assert int(response.headers["Retry-After"]) >= 1

        for _ in range(5):
            health = client.get("/api/v1/health")
            assert health.status_code == 200
            ready = client.get("/api/v1/ready")
            assert ready.status_code != 429
            assert ready.status_code in (200, 503)


def test_forwarded_for_is_ignored_when_not_trusted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        search_rate_limit=2, search_rate_window=60.0, trust_forwarded_for=False
    )
    client = _make_client(monkeypatch, settings)

    with client:
        first = client.get(
            "/api/v1/search",
            params={"q": "milk"},
            headers={"X-Forwarded-For": "203.0.113.1"},
        )
        second = client.get(
            "/api/v1/search",
            params={"q": "milk"},
            headers={"X-Forwarded-For": "203.0.113.2"},
        )
        third = client.get(
            "/api/v1/search",
            params={"q": "milk"},
            headers={"X-Forwarded-For": "203.0.113.3"},
        )

        assert first.status_code == 200
        assert second.status_code == 200
        assert third.status_code == 429


def test_forwarded_for_separates_buckets_when_trusted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        search_rate_limit=1, search_rate_window=60.0, trust_forwarded_for=True
    )
    client = _make_client(monkeypatch, settings)

    with client:
        first = client.get(
            "/api/v1/search",
            params={"q": "milk"},
            headers={"X-Forwarded-For": "203.0.113.1, 198.51.100.9"},
        )
        second = client.get(
            "/api/v1/search",
            params={"q": "milk"},
            headers={"X-Forwarded-For": "203.0.113.2"},
        )
        third = client.get(
            "/api/v1/search",
            params={"q": "milk"},
            headers={"X-Forwarded-For": "203.0.113.1"},
        )

        assert first.status_code == 200
        assert second.status_code == 200
        assert third.status_code == 429
