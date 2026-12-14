import asyncio
import logging
import sys

import pytest
from fastapi.testclient import TestClient

from app import main
from app.core.browser import BrowserEngine
from app.core.config import Settings
from app.core.winloop import event_loop
from app.providers import registry


def test_event_loop_returns_an_event_loop() -> None:
    loop = event_loop()
    try:
        assert isinstance(loop, asyncio.AbstractEventLoop)
        if sys.platform == "win32":
            assert isinstance(loop, asyncio.ProactorEventLoop)
    finally:
        loop.close()


def _factory_raising(exc: BaseException):
    class _Manager:
        async def start(self):
            raise exc

    return lambda: _Manager()


async def test_browser_start_not_implemented_disables_engine_with_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = BrowserEngine(
        Settings(),
        playwright_factory=_factory_raising(
            NotImplementedError("SelectorEventLoop cannot spawn subprocesses")
        ),
    )

    with caplog.at_level(logging.WARNING, logger="app.core.browser"):
        await engine.start()  # must not raise

    assert engine.available is False
    assert engine.error
    assert "subprocess" in engine.error.lower()
    assert "uv run python dev.py" in caplog.text
    assert "uv run fastapi dev --no-reload" in caplog.text
    assert "Traceback" not in caplog.text


async def test_browser_start_other_exceptions_still_disable_engine() -> None:
    engine = BrowserEngine(
        Settings(),
        playwright_factory=_factory_raising(RuntimeError("boom")),
    )

    await engine.start()  # must not raise

    assert engine.available is False


class StubBrowserEngine:
    """Replaces BrowserEngine so tests never launch a real browser."""

    def __init__(self, settings=None) -> None:
        self.settings = settings
        self.available = False
        self.error: str | None = None

    async def start(self) -> None:
        self.available = True

    async def stop(self) -> None:
        self.available = False


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "BrowserEngine", StubBrowserEngine)
    monkeypatch.setattr(registry, "PROVIDERS", [])
    monkeypatch.setattr(registry, "configure", lambda browser: registry.PROVIDERS)
    with TestClient(main.create_app()) as test_client:
        yield test_client


def test_root_health_alias_matches_prefixed_health(client: TestClient) -> None:
    root = client.get("/health")
    prefixed = client.get("/api/v1/health")

    assert root.status_code == 200
    assert prefixed.status_code == 200
    assert set(root.json()) == set(prefixed.json())
    assert root.json()["browser_error"] is None
    # Only /health is aliased at the root; /ready stays under /api/v1.
    assert client.get("/ready").status_code == 404
