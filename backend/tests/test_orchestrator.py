import asyncio
from types import SimpleNamespace

from app.core.config import Settings
from app.models.search import Location, Offer, PlatformResult
from app.providers.base import BaseProvider
from app.services import orchestrator
from app.services.cache import TTLMemoryCache


def _offer(
    index: int,
    *,
    price: float | None = None,
    pack_size: str | None = "1 L",
    in_stock: bool = True,
) -> Offer:
    return Offer(
        platform="fake",
        title=f"Milk {index}",
        pack_size=pack_size,
        price=10.0 + index if price is None else price,
        product_url=f"https://example.test/{index}",
        in_stock=in_stock,
    )


def _result(offers: list[Offer]) -> PlatformResult:
    return PlatformResult(
        platform="fake",
        display_name="Fake",
        status="ok",
        offers=offers,
        latency_ms=1,
    )


class _CountingProvider(BaseProvider):
    def __init__(self, name: str, status: str) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.name = name
        self.display_name = name.title()
        self.status = status
        self.calls = 0

    async def search(self, query: str, location: Location) -> PlatformResult:
        self.calls += 1
        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status=self.status,
            offers=[],
            latency_ms=1,
            error=None if self.status == "ok" else "boom",
        )


LOCATION = Location(lat=28.6139, lng=77.2090)


async def test_failures_are_not_cached() -> None:
    provider = _CountingProvider("cache-error", "error")
    cache = TTLMemoryCache()

    await orchestrator.search("milk", LOCATION, providers=[provider], cache=cache)
    await orchestrator.search("milk", LOCATION, providers=[provider], cache=cache)

    assert provider.calls == 2


async def test_empty_ok_results_are_cached() -> None:
    provider = _CountingProvider("cache-ok", "ok")
    cache = TTLMemoryCache()

    await orchestrator.search("milk", LOCATION, providers=[provider], cache=cache)
    await orchestrator.search("milk", LOCATION, providers=[provider], cache=cache)

    assert provider.calls == 1


def test_provider_timeout_fires_before_search_deadline() -> None:
    settings = Settings()
    assert settings.provider_timeout < settings.search_deadline


class _FakeProvider(BaseProvider):
    name = "fake-orchestrator"
    display_name = "Fake"

    def __init__(self) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.queries: list[str] = []

    async def search(self, query: str, location: Location) -> PlatformResult:
        self.queries.append(query)
        offers = [_offer(index) for index in range(3)] if query == "millk" else []
        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status="ok",
            offers=offers,
            latency_ms=1,
        )


async def test_raw_query_fallback_when_corrected_query_has_no_offers() -> None:
    provider = _FakeProvider()

    response = await orchestrator.search(
        "millk",
        Location(lat=28.6139, lng=77.2090),
        providers=[provider],
    )

    assert provider.queries == ["milk", "millk"]
    assert response.corrected_query == "milk"
    assert response.results[0].status == "ok"
    assert len(response.results[0].offers) == 3


async def test_non_grocery_query_is_passed_through_unchanged() -> None:
    provider = _FakeProvider()

    response = await orchestrator.search(
        "iphone charger",
        Location(lat=28.6139, lng=77.2090),
        providers=[provider],
    )

    assert provider.queries == ["iphone charger"]
    assert response.corrected_query == "iphone charger"


def test_out_of_stock_offer_is_never_cheapest() -> None:
    out_of_stock = _offer(1, price=1.0, in_stock=False)
    available = _offer(2, price=60.0)

    cheapest = orchestrator._pick_cheapest(
        [_result([out_of_stock, available])]
    )

    assert cheapest is not None
    assert cheapest.price == 60.0
    assert orchestrator._pick_cheapest([_result([out_of_stock])]) is None


def test_pack_size_fallback_ignores_a_cheaper_sachet() -> None:
    sachet = _offer(1, price=10.0, pack_size="100 ml")
    litre = _offer(2, price=60.0, pack_size="1 L")
    litre_2 = _offer(3, price=65.0, pack_size="1 L")

    cheapest = orchestrator._pick_cheapest([_result([sachet, litre, litre_2])])

    assert cheapest is not None
    assert cheapest.price == 60.0


def test_pack_size_fallback_uses_price_when_nothing_parses() -> None:
    first = _offer(1, price=20.0, pack_size=None)
    second = _offer(2, price=10.0, pack_size="large")

    cheapest = orchestrator._pick_cheapest([_result([first, second])])

    assert cheapest is not None
    assert cheapest.price == 10.0


class _DelayedProvider(BaseProvider):
    def __init__(self, name: str, delay: float) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.name = name
        self.display_name = name.title()
        self.delay = delay
        self.calls = 0

    async def search(self, query: str, location: Location) -> PlatformResult:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        offer = _offer(1)
        offer.platform = self.name
        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status="ok",
            offers=[offer],
            latency_ms=1,
        )


async def test_cold_provider_cut_at_cold_timeout_warm_provider_allowed() -> None:
    orchestrator.reset_ever_ok_for_tests()
    cold = _DelayedProvider("cold-slow", delay=1.0)
    warm = _DelayedProvider("warm-slow", delay=0.25)
    # Listed as cold too, but it has already succeeded once since boot, so
    # it keeps the normal budget: 0.25s exceeds the 0.1s cold budget yet
    # must still return its offers.
    orchestrator._EVER_OK.add("warm-slow")
    settings = Settings(
        cold_provider_timeout=0.1,
        provider_timeout=2.0,
        search_deadline=5.0,
    )

    response = await orchestrator.search(
        "milk",
        LOCATION,
        providers=[cold, warm],
        settings=settings,
        cold_providers={"cold-slow", "warm-slow"},
    )

    by_name = {result.platform: result for result in response.results}
    assert by_name["cold-slow"].status == "timeout"
    assert "0.1s" in (by_name["cold-slow"].error or "")
    assert by_name["warm-slow"].status == "ok"
    assert by_name["warm-slow"].offers


async def test_provider_uses_normal_budget_after_first_success() -> None:
    orchestrator.reset_ever_ok_for_tests()
    provider = _DelayedProvider("cold-then-warm", delay=0.0)
    settings = Settings(
        cold_provider_timeout=0.1,
        provider_timeout=2.0,
        search_deadline=5.0,
    )

    first = await orchestrator.search(
        "milk",
        LOCATION,
        providers=[provider],
        settings=settings,
        cold_providers={"cold-then-warm"},
    )
    assert first.results[0].status == "ok"
    assert first.results[0].offers
    assert "cold-then-warm" in orchestrator._EVER_OK

    # Slower than the cold budget but well inside provider_timeout: only
    # passes if the second call used the normal budget.
    provider.delay = 0.25
    second = await orchestrator.search(
        "milk",
        LOCATION,
        providers=[provider],
        settings=settings,
        cold_providers={"cold-then-warm"},
    )

    assert provider.calls == 2
    assert second.results[0].status == "ok"
    assert second.results[0].offers
