import asyncio
import time
from types import SimpleNamespace

from app.core.config import Settings
from app.models.search import Location, Offer, PlatformResult
from app.providers.base import BaseProvider
from app.services import orchestrator

LOCATION = Location(lat=28.6139, lng=77.2090)


def _offer(platform: str, price: float = 10.0) -> Offer:
    return Offer(
        platform=platform,
        title="Milk 1 L",
        pack_size="1 L",
        price=price,
        product_url="https://example.test/milk",
    )


class _StubProvider(BaseProvider):
    def __init__(self, name: str, handler) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.name = name
        self.display_name = name.title()
        self._handler = handler
        self.calls = 0

    async def search(self, query: str, location: Location) -> PlatformResult:
        self.calls += 1
        return await self._handler(query)


class _UntouchableBrowser:
    @property
    def available(self) -> bool:
        raise AssertionError("browser must not be touched while the breaker is open")


async def test_identical_concurrent_searches_share_one_call() -> None:
    async def handler(query: str) -> PlatformResult:
        await asyncio.sleep(0.05)
        return PlatformResult(
            platform="single-flight",
            display_name="Single Flight",
            status="ok",
            offers=[_offer("single-flight")],
            latency_ms=1,
        )

    provider = _StubProvider("single-flight", handler)

    responses = await asyncio.gather(
        orchestrator.search("milk", LOCATION, providers=[provider]),
        orchestrator.search("milk", LOCATION, providers=[provider]),
    )

    assert provider.calls == 1
    assert all(len(response.results[0].offers) == 1 for response in responses)
    assert responses[0].results[0] is not responses[1].results[0]


async def test_breaker_disables_after_three_failures() -> None:
    async def handler(query: str) -> PlatformResult:
        return PlatformResult(
            platform="breaker-disable",
            display_name="Breaker Disable",
            status="error",
            offers=[],
            latency_ms=1,
            error="boom",
        )

    provider = _StubProvider("breaker-disable", handler)
    settings = Settings(
        breaker_threshold=3,
        breaker_cooldown=120.0,
        provider_timeout=1.0,
        search_deadline=5.0,
    )

    for _ in range(3):
        response = await orchestrator.search(
            "milk", LOCATION, providers=[provider], settings=settings
        )
        assert response.results[0].status == "error"

    assert provider.calls == 3
    assert orchestrator.breaker_snapshot(provider.name)["disabled"] is True

    provider.browser = _UntouchableBrowser()
    response = await orchestrator.search(
        "milk", LOCATION, providers=[provider], settings=settings
    )

    result = response.results[0]
    assert result.status == "unavailable"
    assert "temporarily disabled after repeated failures" in result.error
    assert "retry in" in result.error
    assert result.latency_ms == 0
    assert provider.calls == 3

    snapshot = orchestrator.breaker_snapshot(provider.name)
    assert snapshot["disabled"] is True
    assert snapshot["disabled_until"] is not None
    assert snapshot["consecutive_failures"] == 0


async def test_success_resets_breaker_counter() -> None:
    statuses = iter(["error", "error", "ok", "error", "error"])

    async def handler(query: str) -> PlatformResult:
        status = next(statuses)
        return PlatformResult(
            platform="breaker-reset",
            display_name="Breaker Reset",
            status=status,
            offers=[_offer("breaker-reset")] if status == "ok" else [],
            latency_ms=1,
            error="boom" if status == "error" else None,
        )

    provider = _StubProvider("breaker-reset", handler)
    settings = Settings(breaker_threshold=3, breaker_cooldown=120.0)

    for _ in range(3):
        await orchestrator.search(
            "milk", LOCATION, providers=[provider], settings=settings
        )

    snapshot = orchestrator.breaker_snapshot(provider.name)
    assert snapshot["disabled"] is False
    assert snapshot["consecutive_failures"] == 0

    for _ in range(2):
        await orchestrator.search(
            "milk", LOCATION, providers=[provider], settings=settings
        )

    snapshot = orchestrator.breaker_snapshot(provider.name)
    assert snapshot["disabled"] is False
    assert snapshot["consecutive_failures"] == 2


async def test_cancelled_provider_runs_shielded_cleanup() -> None:
    cleaned = asyncio.Event()

    class _CancellableProvider(BaseProvider):
        name = "cancelled-cleanup"
        display_name = "Cancelled Cleanup"

        def __init__(self) -> None:
            super().__init__(SimpleNamespace(available=True))

        async def search(self, query: str, location: Location) -> PlatformResult:
            try:
                await asyncio.sleep(10)
            finally:
                try:
                    await asyncio.shield(self._cleanup())
                except Exception:
                    pass

        async def _cleanup(self) -> None:
            cleaned.set()

    provider = _CancellableProvider()
    settings = Settings(provider_timeout=0.05, search_deadline=2.0)

    response = await orchestrator.search(
        "milk", LOCATION, providers=[provider], settings=settings
    )

    assert response.results[0].status == "timeout"
    assert cleaned.is_set()


async def test_deadline_returns_partial_results() -> None:
    async def fast_handler(query: str) -> PlatformResult:
        return PlatformResult(
            platform="fast",
            display_name="Fast",
            status="ok",
            offers=[_offer("fast")],
            latency_ms=1,
        )

    async def slow_handler(query: str) -> PlatformResult:
        await asyncio.Event().wait()
        return PlatformResult(
            platform="slow",
            display_name="Slow",
            status="ok",
            offers=[_offer("slow")],
            latency_ms=1,
        )

    fast = _StubProvider("fast", fast_handler)
    slow = _StubProvider("slow", slow_handler)
    settings = Settings(
        search_deadline=0.2,
        provider_timeout=10.0,
        breaker_threshold=3,
        breaker_cooldown=120.0,
    )

    started = time.perf_counter()
    response = await orchestrator.search(
        "milk", LOCATION, providers=[fast, slow], settings=settings
    )
    elapsed = time.perf_counter() - started

    assert elapsed < settings.search_deadline + 2.0
    assert [result.platform for result in response.results] == ["fast", "slow"]
    assert response.results[0].status == "ok"
    assert len(response.results[0].offers) == 1
    assert response.results[1].status == "timeout"
    assert response.results[1].error == "search deadline exceeded"
    assert response.results[1].offers == []
    assert response.cheapest is not None
