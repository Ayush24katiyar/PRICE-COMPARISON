import asyncio
import json
import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main
from app.core.config import Settings
from app.core.errors import ProviderError
from app.models.search import Location, PlatformResult
from app.providers import instamart as instamart_module
from app.providers.base import BaseProvider
from app.providers.instamart import InstamartProvider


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


_FIXTURES = Path(__file__).parent / "fixtures"
_COLD_PAYLOAD = {"data": {"cards": []}}
_WARM_PAYLOAD = json.loads(
    (_FIXTURES / "instamart_milk.json").read_text(encoding="utf-8")
)


class _FakeInstamartPage:
    def __init__(self) -> None:
        self.goto_urls: list[str] = []
        self.wait_calls = 0
        self.close_calls = 0

    async def goto(self, url: str, **kwargs) -> None:
        self.goto_urls.append(url)

    async def inner_text(self, selector: str) -> str:
        # No WAF marker text: the instamart challenge is invisible.
        return ""

    def locator(self, selector: str) -> SimpleNamespace:
        async def count() -> int:
            return 0

        return SimpleNamespace(count=count)

    async def wait_for_timeout(self, milliseconds: int) -> None:
        self.wait_calls += 1
        await asyncio.sleep(0)

    async def close(self) -> None:
        self.close_calls += 1


class _FakeInstamartContext:
    def __init__(self, page: _FakeInstamartPage) -> None:
        self.page = page
        self.close_calls = 0

    async def new_page(self) -> _FakeInstamartPage:
        return self.page

    async def close(self) -> None:
        self.close_calls += 1


class _FakeInstamartBrowser:
    def __init__(
        self,
        payloads: list[dict],
        *,
        page: _FakeInstamartPage | None = None,
        error: Exception | None = None,
    ) -> None:
        self.page = page if page is not None else _FakeInstamartPage()
        self.context = _FakeInstamartContext(self.page)
        self.payloads = payloads
        self.error = error
        self.profile_names: list[str] = []
        self.fetch_calls = 0

    async def profile_context(self, name: str) -> _FakeInstamartContext:
        self.profile_names.append(name)
        return self.context

    async def fetch_json_in_page(
        self,
        page,
        url: str,
        method: str = "GET",
        headers=None,
        body=None,
    ):
        self.fetch_calls += 1
        if self.error is not None:
            raise self.error
        # Repeat the last payload once the sequence is exhausted.
        return self.payloads[min(self.fetch_calls - 1, len(self.payloads) - 1)]


async def test_warm_up_turns_warm_only_after_payload_has_offers() -> None:
    browser = _FakeInstamartBrowser([_COLD_PAYLOAD, _WARM_PAYLOAD])
    provider = InstamartProvider(browser)

    assert await provider.warm_up() is True
    assert browser.fetch_calls == 2


async def test_warm_up_gives_up_when_payload_never_has_offers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _FakeInstamartPage()

    async def _noop_wait(milliseconds: int) -> None:
        return None

    monkeypatch.setattr(page, "wait_for_timeout", _noop_wait)
    monkeypatch.setattr(instamart_module, "_WARM_UP_BUDGET", 0.05)
    browser = _FakeInstamartBrowser([_COLD_PAYLOAD], page=page)
    provider = InstamartProvider(browser)

    started = time.perf_counter()
    assert await provider.warm_up() is False
    elapsed = time.perf_counter() - started

    assert elapsed < 0.5
    assert browser.fetch_calls > 1


async def test_warm_up_absorbs_probe_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(instamart_module, "_WARM_UP_BUDGET", 0.05)
    browser = _FakeInstamartBrowser([], error=RuntimeError("probe exploded"))
    provider = InstamartProvider(browser)

    assert await provider.warm_up() is False
    assert browser.fetch_calls > 0


async def test_warm_up_closes_only_the_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(instamart_module, "_WARM_UP_BUDGET", 0.05)
    warm_browser = _FakeInstamartBrowser([_COLD_PAYLOAD, _WARM_PAYLOAD])
    cold_browser = _FakeInstamartBrowser([_COLD_PAYLOAD])

    assert await InstamartProvider(warm_browser).warm_up() is True
    assert await InstamartProvider(cold_browser).warm_up() is False

    for browser in (warm_browser, cold_browser):
        assert browser.profile_names == ["swiggy"]
        assert browser.page.close_calls == 1
        assert browser.context.close_calls == 0
