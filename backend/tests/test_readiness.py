import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main
from app.core.config import Settings
from app.models.search import Location, Offer, PlatformResult, SearchResponse
from app.providers import registry
from app.providers.base import BaseProvider
from app.routers import health
from app.routers import search as search_router
from app.services import orchestrator
from app.services.readiness import Readiness

LOCATION = Location(lat=28.6139, lng=77.2090)


@pytest.fixture(autouse=True)
def _fresh_warmup_state(monkeypatch: pytest.MonkeyPatch):
    main._WARMUP_LOCK = asyncio.Lock()
    monkeypatch.setattr(main, "_WARMUP_RETRY_DELAY", 0.0)
    yield


def _offer(platform: str) -> Offer:
    return Offer(
        platform=platform,
        title="Milk 1 L",
        pack_size="1 L",
        price=10.0,
        product_url=f"https://example.test/{platform}",
    )


class _CountingProvider(BaseProvider):
    def __init__(self, name: str) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.name = name
        self.display_name = name.title()
        self.calls = 0

    async def search(self, query: str, location: Location) -> PlatformResult:
        self.calls += 1
        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status="ok",
            offers=[_offer(self.name)],
            latency_ms=1,
        )


class _SleepyProvider(BaseProvider):
    def __init__(self, name: str) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.name = name
        self.display_name = name.title()

    async def search(self, query: str, location: Location) -> PlatformResult:
        raise NotImplementedError

    async def warm_up(self) -> bool:
        await asyncio.sleep(0.2)
        return True


class _RaisingProvider(BaseProvider):
    name = "bad"
    display_name = "Bad"

    def __init__(self) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.calls = 0

    async def search(self, query: str, location: Location) -> PlatformResult:
        raise NotImplementedError

    async def warm_up(self) -> bool:
        self.calls += 1
        raise RuntimeError("boom")


class _StubEngine:
    def __init__(self, settings=None) -> None:
        self.available = False

    async def start(self) -> None:
        self.available = True

    async def stop(self) -> None:
        self.available = False


async def _noop_init_db() -> None:
    return None


def _wait_for(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def _bare_client(readiness: Readiness | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(health.router, prefix="/api/v1")
    if readiness is not None:
        app.state.readiness = readiness
    return TestClient(app)


def test_readiness_transitions() -> None:
    readiness = Readiness(["a", "b"])

    assert readiness.snapshot() == {"a": "pending", "b": "pending"}
    assert readiness.pending == ["a", "b"]
    assert readiness.failed == []
    assert readiness.ready is False
    assert readiness.elapsed_s >= 0

    readiness.mark("a", "ready")
    assert readiness.state("a") == "ready"
    assert readiness.pending == ["b"]

    readiness.mark("b", "failed")
    assert readiness.failed == ["b"]
    assert readiness.pending == []
    assert readiness.ready is True

    readiness.mark("unknown", "ready")
    assert "unknown" not in readiness.snapshot()


def test_readiness_never_returns_to_pending() -> None:
    readiness = Readiness(["a"])
    readiness.mark("a", "ready")
    readiness.mark("a", "pending")

    assert readiness.state("a") == "ready"


async def test_skip_providers_are_not_dispatched() -> None:
    fast = _CountingProvider("fast")
    slow = _CountingProvider("slow")

    response = await orchestrator.search(
        "milk",
        LOCATION,
        providers=[fast, slow],
        skip_providers={"slow"},
    )

    assert fast.calls == 1
    assert slow.calls == 0
    assert [result.platform for result in response.results] == ["fast", "slow"]
    assert response.results[0].status == "ok"
    assert response.results[0].offers
    assert response.results[1].status == "warming"
    assert response.results[1].error == "platform session is still starting"
    assert response.warming == ["slow"]


async def test_failed_provider_is_not_skipped() -> None:
    provider = _CountingProvider("failed-platform")
    readiness = Readiness(["failed-platform"])
    readiness.mark("failed-platform", "failed")

    response = await orchestrator.search(
        "milk",
        LOCATION,
        providers=[provider],
        skip_providers=set(readiness.pending),
    )

    assert readiness.pending == []
    assert provider.calls == 1
    assert response.warming == []
    assert response.results[0].status == "ok"


def test_router_passes_failed_as_cold_and_pending_as_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    async def fake_search(q, location, cache=None, skip_providers=None, cold_providers=None):
        captured["skip_providers"] = skip_providers
        captured["cold_providers"] = cold_providers
        return SearchResponse(
            query=q,
            corrected_query=q,
            location=location,
            results=[],
            fetched_at=datetime.now(timezone.utc),
        )

    monkeypatch.setattr(orchestrator, "search", fake_search)
    readiness = Readiness(["pending-p", "failed-p", "ready-p"])
    readiness.mark("failed-p", "failed")
    readiness.mark("ready-p", "ready")

    app = FastAPI()
    app.include_router(search_router.router, prefix="/api/v1")
    app.state.readiness = readiness

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/search",
            params={"q": "milk", "lat": 28.6139, "lng": 77.2090},
        )

    assert response.status_code == 200
    assert captured["skip_providers"] == {"pending-p"}
    assert captured["cold_providers"] == {"failed-p"}


def test_ready_endpoint_pending_then_ready() -> None:
    readiness = Readiness(["solo"])

    with _bare_client(readiness) as client:
        response = client.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
        assert response.json() == {"ready": False, "warming": ["solo"]}

        readiness.mark("solo", "ready")
        response = client.get("/api/v1/ready")
        assert response.status_code == 200
        assert response.json() == {"ready": True, "degraded": []}


def test_health_reports_starting_ready_and_degraded() -> None:
    readiness = Readiness(["a", "b"])

    with _bare_client(readiness) as client:
        body = client.get("/api/v1/health").json()
        assert body["status"] == "starting"
        assert body["ready"] is False
        assert body["warming"] == ["a", "b"]
        assert body["degraded"] == []
        assert isinstance(body["uptime_s"], float)

        readiness.mark("a", "ready")
        readiness.mark("b", "ready")
        body = client.get("/api/v1/health").json()
        assert body["status"] == "ready"
        assert body["ready"] is True

        readiness.mark("b", "failed")
        body = client.get("/api/v1/health").json()
        assert body["status"] == "degraded"
        assert body["ready"] is True
        assert body["degraded"] == ["b"]


def test_health_reports_provider_warm_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        registry, "PROVIDERS", [SimpleNamespace(name="a", display_name="A")]
    )
    readiness = Readiness(["a"])

    with _bare_client(readiness) as client:
        body = client.get("/api/v1/health").json()
        assert body["providers"][0]["warm"] == "pending"

        readiness.mark("a", "ready")
        body = client.get("/api/v1/health").json()
        assert body["providers"][0]["warm"] == "ready"


def test_health_without_readiness_treats_all_ready() -> None:
    with _bare_client(None) as client:
        body = client.get("/api/v1/health").json()
        assert body["status"] == "ready"
        assert body["ready"] is True
        assert body["warming"] == []
        assert body["degraded"] == []
        assert client.get("/api/v1/ready").status_code == 200


async def test_initial_warm_up_runs_providers_in_parallel() -> None:
    providers = [_SleepyProvider("a"), _SleepyProvider("b")]
    readiness = Readiness(["a", "b"])

    started = time.perf_counter()
    await main._initial_warm_up(providers, readiness)
    elapsed = time.perf_counter() - started

    assert elapsed < 0.35
    assert readiness.pending == []
    assert readiness.state("a") == "ready"
    assert readiness.state("b") == "ready"


async def test_raising_warm_up_marks_failed() -> None:
    provider = _RaisingProvider()
    readiness = Readiness(["bad"])

    await main._initial_warm_up([provider], readiness)

    assert provider.calls == 3
    assert readiness.state("bad") == "failed"
    assert readiness.ready is True


def test_startup_is_fast_and_app_survives_failed_warm_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _RaisingProvider()
    monkeypatch.setattr(main, "BrowserEngine", _StubEngine)
    monkeypatch.setattr(main, "init_db", _noop_init_db)
    monkeypatch.setattr(main.registry, "PROVIDERS", [provider])
    monkeypatch.setattr(main.registry, "configure", lambda browser: [provider])
    settings = Settings(warmup_interval=600.0)
    monkeypatch.setattr(main, "get_settings", lambda: settings)

    app = main.create_app()
    started = time.perf_counter()
    with TestClient(app) as client:
        elapsed = time.perf_counter() - started
        assert elapsed < 1.0
        assert client.get("/api/v1/health").status_code == 200

        assert _wait_for(lambda: app.state.readiness.state("bad") == "failed")
        body = client.get("/api/v1/health").json()
        assert body["status"] == "degraded"
        assert body["ready"] is True
