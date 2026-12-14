import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main
from app.core.config import Settings
from app.models.search import Location, PlatformResult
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
def _fresh_warmup_lock():
    main._WARMUP_LOCK = asyncio.Lock()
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
