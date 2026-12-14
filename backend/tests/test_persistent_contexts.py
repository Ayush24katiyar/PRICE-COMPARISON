import asyncio
import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.models.search import Location
from app.providers.bigbasket import BigBasketProvider
from app.providers.blinkit import BlinkitProvider
from app.providers.zepto import ZeptoProvider

FIXTURES = Path(__file__).parent / "fixtures"
LOCATION = Location(lat=28.6139, lng=77.2090)

PROVIDER_CASES = [
    (
        "blinkit",
        BlinkitProvider,
        json.loads((FIXTURES / "blinkit_milk.json").read_text(encoding="utf-8")),
        "https://blinkit.com/",
    ),
    (
        "zepto",
        ZeptoProvider,
        json.loads((FIXTURES / "zepto_milk.json").read_text(encoding="utf-8")),
        "https://www.zepto.com/",
    ),
    (
        "bigbasket",
        BigBasketProvider,
        json.loads((FIXTURES / "bigbasket_milk.json").read_text(encoding="utf-8")),
        "https://www.bigbasket.com/",
    ),
]


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.url = (
            "https://bff-gateway.zepto.com/search-federator-service/api/v1/search"
        )
        self.status = 200
        self._payload = payload

    async def json(self) -> dict:
        return self._payload

    async def text(self) -> str:
        return json.dumps(self._payload)


class _FakePage:
    def __init__(
        self,
        *,
        goto_error: Exception | None = None,
        response_payload: dict | None = None,
    ) -> None:
        self.closed = False
        self.goto_error = goto_error
        self.response_payload = response_payload
        self.goto_urls: list[str] = []
        self.wait_calls = 0

    async def goto(self, url: str, **kwargs) -> None:
        self.goto_urls.append(url)
        if self.goto_error is not None:
            raise self.goto_error

    def on(self, event: str, handler) -> None:
        if event == "response" and self.response_payload is not None:
            handler(_FakeResponse(self.response_payload))

    async def wait_for_timeout(self, milliseconds: int) -> None:
        self.wait_calls += 1
        await asyncio.sleep(0)

    async def close(self) -> None:
        self.closed = True


class _FakeContext:
    def __init__(self, page_factory) -> None:
        self._page_factory = page_factory
        self.pages: list[_FakePage] = []
        self.closed = False

    async def new_page(self) -> _FakePage:
        page = self._page_factory()
        self.pages.append(page)
        return page

    async def close(self) -> None:
        self.closed = True


class _FakeBrowser:
    def __init__(
        self,
        payload: dict,
        *,
        available: bool = True,
        goto_error: Exception | None = None,
    ) -> None:
        self.available = available
        self.payload = payload
        self.goto_error = goto_error
        self.profile_names: list[str] = []
        self.new_context_calls = 0
        self.close_context_calls = 0
        self.fetch_calls = 0
        self.context = _FakeContext(self._make_page)

    def _make_page(self) -> _FakePage:
        return _FakePage(
            goto_error=self.goto_error,
            response_payload=self.payload if self.goto_error is None else None,
        )

    async def profile_context(self, name: str) -> _FakeContext:
        self.profile_names.append(name)
        if not self.available:
            # Mirrors BrowserEngine.profile_context, which refuses to hand
            # out a context before the engine is up.
            raise RuntimeError("browser unavailable")
        return self.context

    async def new_context(self) -> _FakeContext:
        self.new_context_calls += 1
        return self.context

    async def close_context(self, context) -> None:
        self.close_context_calls += 1

    async def fetch_json_in_page(
        self,
        page,
        url: str,
        method: str = "GET",
        headers=None,
        body=None,
    ) -> dict:
        self.fetch_calls += 1
        return self.payload


@pytest.mark.parametrize(("name", "provider_cls", "payload", "home_url"), PROVIDER_CASES)
async def test_search_uses_persistent_context_and_closes_only_page(
    name: str, provider_cls, payload: dict, home_url: str
) -> None:
    browser = _FakeBrowser(payload)
    provider = provider_cls(browser)

    result = await provider.search("milk", LOCATION)

    assert result.status == "ok"
    assert result.offers
    assert browser.profile_names == [name]
    assert browser.new_context_calls == 0
    assert browser.close_context_calls == 0
    assert browser.context.closed is False
    assert len(browser.context.pages) == 1
    assert browser.context.pages[0].closed is True


@pytest.mark.parametrize(("name", "provider_cls", "payload", "home_url"), PROVIDER_CASES)
async def test_search_error_still_closes_page(
    name: str, provider_cls, payload: dict, home_url: str
) -> None:
    browser = _FakeBrowser(payload, goto_error=RuntimeError("boom"))
    provider = provider_cls(browser)

    with pytest.raises(RuntimeError):
        await provider.search("milk", LOCATION)

    assert browser.close_context_calls == 0
    assert browser.context.closed is False
    assert len(browser.context.pages) == 1
    assert browser.context.pages[0].closed is True


@pytest.mark.parametrize(("name", "provider_cls", "payload", "home_url"), PROVIDER_CASES)
async def test_warm_up_uses_profile_and_closes_only_page(
    name: str, provider_cls, payload: dict, home_url: str
) -> None:
    # Warm-up is now the base-class probe: it runs the adapter's real
    # search("milk", ...) against the default location, so the page it
    # opens (and closes) is exactly the search page.
    browser = _FakeBrowser(payload)
    provider = provider_cls(browser)

    assert await provider.warm_up() is True

    assert browser.profile_names == [name]
    assert browser.new_context_calls == 0
    assert browser.close_context_calls == 0
    assert browser.context.closed is False
    assert len(browser.context.pages) == 1
    page = browser.context.pages[0]
    assert page.closed is True
    assert page.goto_urls[0] == home_url
    if name == "zepto":
        assert page.goto_urls[1] == "https://www.zepto.com/search?query=milk"


@pytest.mark.parametrize(("name", "provider_cls", "payload", "home_url"), PROVIDER_CASES)
async def test_warm_up_returns_false_when_engine_unavailable(
    name: str, provider_cls, payload: dict, home_url: str
) -> None:
    browser = _FakeBrowser(payload, available=False)
    provider = provider_cls(browser)

    assert await provider.warm_up() is False

    # The probe still goes through search(), whose profile_context call is
    # what fails (the real BrowserEngine raises when unavailable); the
    # failure is swallowed into False and no page is ever opened.
    assert browser.profile_names == [name]
    assert browser.context.pages == []


@pytest.mark.parametrize(("name", "provider_cls", "payload", "home_url"), PROVIDER_CASES)
async def test_warm_up_swallows_navigation_error(
    name: str, provider_cls, payload: dict, home_url: str
) -> None:
    browser = _FakeBrowser(payload, goto_error=RuntimeError("boom"))
    provider = provider_cls(browser)

    assert await provider.warm_up() is False

    assert browser.profile_names == [name]
    assert browser.close_context_calls == 0
    assert browser.context.closed is False
    assert len(browser.context.pages) == 1
    assert browser.context.pages[0].closed is True


def test_deadline_raised_but_provider_timeout_still_lower() -> None:
    assert Settings.model_fields["search_deadline"].default == 20.0
    assert Settings.model_fields["provider_timeout"].default == 17.0
    assert Settings.model_fields["cold_provider_timeout"].default == 6.0
    assert Settings().cold_provider_timeout == 6.0
