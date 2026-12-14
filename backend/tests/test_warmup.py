import asyncio
import logging
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main
from app.core.config import Settings
from app.models.search import Location, Offer, PlatformResult
from app.providers import base as base_module
from app.providers.base import BaseProvider


class _StubEngine:
    def __init__(self, settings=None) -> None:
        self.settings = settings
        self.available = False

    async def start(self) -> None:
        self.available = True

    async def stop(self) -> None:
        self.available = False


class _UnavailableEngine(_StubEngine):
    async def start(self) -> None:
        self.available = False


class _Provider(BaseProvider):
    name = "warmup-fake"
    display_name = "Warmup Fake"

    def __init__(self) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.calls = 0
        self.event = threading.Event()

    async def search(self, query: str, location: Location) -> PlatformResult:
        raise NotImplementedError

    async def warm_up(self) -> None:
        self.calls += 1
        self.event.set()


@pytest.fixture(autouse=True)
def _fresh_warmup_state(monkeypatch: pytest.MonkeyPatch):
    main._WARMUP_LOCK = asyncio.Lock()
    monkeypatch.setattr(main, "_WARMUP_RETRY_DELAY", 0.0)
    yield


async def _noop_init_db() -> None:
    return None


def _make_app(
    monkeypatch: pytest.MonkeyPatch,
    providers: list[BaseProvider],
    *,
    interval: float = 600.0,
    engine_cls: type[_StubEngine] = _StubEngine,
):
    monkeypatch.setattr(main, "BrowserEngine", engine_cls)
    monkeypatch.setattr(main, "init_db", _noop_init_db)
    monkeypatch.setattr(main.registry, "PROVIDERS", providers)
    monkeypatch.setattr(main.registry, "configure", lambda browser: providers)
    settings = Settings(warmup_interval=interval)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    return main.create_app()


def _wait_for(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_startup_does_not_block_on_slow_warm_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _Provider()

    async def forever() -> None:
        await asyncio.sleep(3600)

    provider.warm_up = forever  # type: ignore[method-assign]
    app = _make_app(monkeypatch, [provider])

    started = time.perf_counter()
    with TestClient(app) as client:
        elapsed = time.perf_counter() - started
        assert elapsed < 2.0
        assert client.get("/api/v1/health").status_code == 200


def test_warm_up_is_invoked_once(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _Provider()
    app = _make_app(monkeypatch, [provider])

    with TestClient(app):
        assert provider.event.wait(2.0)
        assert provider.calls == 1

    assert provider.calls == 1


class _RaisingProvider(_Provider):
    async def warm_up(self) -> None:
        self.calls += 1
        raise RuntimeError("boom")


def test_raising_warm_up_does_not_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raiser = _RaisingProvider()
    counter = _Provider()
    app = _make_app(monkeypatch, [raiser, counter], interval=0.1)

    with TestClient(app) as client:
        assert _wait_for(lambda: counter.calls >= 2)
        assert _wait_for(lambda: raiser.calls >= 2)
        assert client.get("/api/v1/health").status_code == 200


def test_shutdown_cancels_warm_up_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _Provider()

    async def forever() -> None:
        await asyncio.sleep(3600)

    provider.warm_up = forever  # type: ignore[method-assign]
    app = _make_app(monkeypatch, [provider])

    with TestClient(app):
        pass

    assert app.state.warmup_task is not None
    assert app.state.warmup_loop_task is not None
    assert app.state.warmup_task.cancelled()
    assert app.state.warmup_loop_task.cancelled()


def test_zero_interval_disables_periodic_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _Provider()
    app = _make_app(monkeypatch, [provider], interval=0)

    with TestClient(app):
        assert provider.event.wait(2.0)
        assert app.state.warmup_loop_task is None

    assert provider.calls == 1


def test_unavailable_engine_skips_warm_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _Provider()
    app = _make_app(monkeypatch, [provider], engine_cls=_UnavailableEngine)

    with TestClient(app):
        assert app.state.warmup_task is None
        assert app.state.warmup_loop_task is None
        assert provider.calls == 0


async def test_concurrent_tick_is_skipped() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    class _BlockingProvider(_Provider):
        async def warm_up(self) -> None:
            self.calls += 1
            started.set()
            await release.wait()

    provider = _BlockingProvider()

    first = asyncio.create_task(main._warm_up_once([provider]))
    await asyncio.wait_for(started.wait(), timeout=1.0)

    assert await main._warm_up_once([provider]) is False
    assert provider.calls == 1

    release.set()
    assert await first is True


class _FlakyProvider(_Provider):
    async def warm_up(self) -> bool:
        self.calls += 1
        return self.calls >= 2


class _AlwaysFailingProvider(_Provider):
    async def warm_up(self) -> bool:
        self.calls += 1
        return False


async def test_initial_warm_up_retries_until_success(caplog) -> None:
    provider = _FlakyProvider()

    with caplog.at_level(logging.INFO, logger="app.main"):
        await main._initial_warm_up([provider])

    assert provider.calls == 2
    successes = [
        record
        for record in caplog.records
        if "warm-up succeeded" in record.getMessage()
    ]
    assert len(successes) == 1


async def test_initial_warm_up_gives_up_after_three_attempts() -> None:
    provider = _AlwaysFailingProvider()

    started = time.perf_counter()
    await main._initial_warm_up([provider])

    assert provider.calls == 3
    assert time.perf_counter() - started < 1.0


async def test_initial_warm_up_cancels_during_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _AlwaysFailingProvider()
    monkeypatch.setattr(main, "_WARMUP_RETRY_DELAY", 3600.0)

    task = asyncio.create_task(main._initial_warm_up([provider]))
    for _ in range(100):
        if provider.calls:
            break
        await asyncio.sleep(0)
    assert provider.calls == 1

    await asyncio.sleep(0)
    started = time.perf_counter()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert time.perf_counter() - started < 1.0
    assert task.cancelled()


class _ProbeProvider(BaseProvider):
    name = "probe-fake"
    display_name = "Probe Fake"

    def __init__(
        self,
        *,
        status: str = "ok",
        with_offers: bool = True,
        error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        super().__init__(SimpleNamespace(available=True))
        self._status = status
        self._with_offers = with_offers
        self._error = error
        self._delay = delay
        self.calls: list[tuple[str, Location]] = []

    async def search(self, query: str, location: Location) -> PlatformResult:
        self.calls.append((query, location))
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        offers = (
            [
                Offer(
                    platform=self.name,
                    title="Milk 1 L",
                    pack_size="1 L",
                    price=10.0,
                    product_url="https://example.test/milk",
                )
            ]
            if self._with_offers
            else []
        )
        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status=self._status,  # type: ignore[arg-type]
            offers=offers,
            latency_ms=1,
            error=None if self._status == "ok" else "boom",
        )


async def test_base_warm_up_true_for_ok_with_offers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        base_module,
        "get_settings",
        lambda: Settings(default_lat=12.5, default_lng=77.5),
    )
    provider = _ProbeProvider()

    assert await provider.warm_up() is True
    assert provider.calls == [("milk", Location(lat=12.5, lng=77.5))]


async def test_base_warm_up_false_for_ok_without_offers() -> None:
    assert await _ProbeProvider(with_offers=False).warm_up() is False


async def test_base_warm_up_false_for_error_status() -> None:
    assert await _ProbeProvider(status="error").warm_up() is False


async def test_base_warm_up_false_when_search_raises() -> None:
    provider = _ProbeProvider(error=RuntimeError("boom"))

    assert await provider.warm_up() is False


async def test_base_warm_up_false_when_search_exceeds_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(base_module, "_WARM_UP_TIMEOUT", 0.05)
    provider = _ProbeProvider(delay=1.0)

    started = time.perf_counter()
    assert await provider.warm_up() is False

    assert time.perf_counter() - started < 0.5


async def test_base_warm_up_reraises_cancellation() -> None:
    provider = _ProbeProvider(delay=3600.0)
    task = asyncio.create_task(provider.warm_up())
    await asyncio.sleep(0)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


