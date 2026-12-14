import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)

from app.core.config import Settings
from app.core.errors import BROWSER_UNAVAILABLE, ProviderError

logger = logging.getLogger(__name__)

DESKTOP_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)

_STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
window.chrome = { runtime: {} };
"""

# Containers give Chromium a tiny /dev/shm (64 MB) and run as a non-root
# user, so the sandbox cannot start there; these flags are required in a
# container and harmless outside one. Shared by both launch sites below.
_CONTAINER_ARGS = ("--disable-dev-shm-usage", "--no-sandbox", "--disable-gpu")

def _proxy_options(settings: Settings) -> dict[str, Any]:
    if settings.proxy_url:
        return {"proxy": {"server": settings.proxy_url}}
    return {}


_FETCH_SCRIPT = """
async ({ url, method, headers, body }) => {
    let res;
    try {
        res = await fetch(url, {
            method,
            headers: headers || {},
            body: body === null || body === undefined ? undefined : body,
            credentials: 'include',
        });
    } catch (err) {
        return { ok: false, network: true, status: 0, body: String(err) };
    }
    const text = await res.text();
    if (!res.ok) {
        return { ok: false, status: res.status, body: text.slice(0, 300) };
    }
    try {
        return { ok: true, data: JSON.parse(text) };
    } catch (err) {
        return { ok: false, status: res.status, body: text.slice(0, 300) };
    }
}
"""


class BrowserEngine:
    """Owns the single Playwright Chromium instance for the app lifetime.

    Provider adapters share it and open their own contexts; the engine never
    raises out of start()/stop() so a broken browser cannot take the API down.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        persistent_context: bool = False,
        playwright_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings
        self.available = False
        self.error: str | None = None
        self._playwright_factory = playwright_factory
        # Reserved for profile-based warm-up. Launching is still non-persistent.
        self.persistent_context = persistent_context
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._lock = asyncio.Lock()
        self._profile_contexts: dict[str, BrowserContext] = {}
        self._profile_locks: dict[str, asyncio.Lock] = {}

    async def start(self) -> None:
        async with self._lock:
            if self._browser is not None:
                return

            playwright: Playwright | None = None
            try:
                factory = self._playwright_factory or async_playwright
                playwright = await factory().start()
                browser = await playwright.chromium.launch(
                    channel=self.settings.browser_channel,
                    headless=self.settings.headless,
                    args=[
                        *_CONTAINER_ARGS,
                        "--disable-blink-features=AutomationControlled",
                        "--no-first-run",
                        "--window-size=1366,900",
                    ],
                    **_proxy_options(self.settings),
                )
            except NotImplementedError:
                # e.g. uvicorn's Windows Selector loop under reload cannot spawn
                # Playwright's driver process; say so plainly instead of a traceback.
                self.available = False
                self.error = (
                    "event loop cannot spawn subprocesses; "
                    "run `uv run python dev.py` or `uv run fastapi dev --no-reload`"
                )
                logger.warning(
                    "browser engine disabled: event loop cannot spawn subprocesses, "
                    "so Playwright cannot start; run `uv run python dev.py` "
                    "or `uv run fastapi dev --no-reload`"
                )
            except Exception as exc:
                logger.exception(
                    "browser engine failed to launch; providers will report unavailable"
                )
                self.available = False
                self.error = str(exc)[:300] or exc.__class__.__name__
            else:
                self._playwright = playwright
                self._browser = browser
                self.available = True
                self.error = None
                logger.info("browser engine started (channel=%s)", self.settings.browser_channel)
                return

            if playwright is not None:
                try:
                    await playwright.stop()
                except Exception:
                    logger.warning("failed to stop playwright after launch error")
            return

    async def new_context(self) -> BrowserContext:
        if self._browser is None or not self.available:
            raise ProviderError(BROWSER_UNAVAILABLE)

        context = await self._browser.new_context(
            locale="en-IN",
            user_agent=DESKTOP_CHROME_UA,
            viewport={"width": 1366, "height": 900},
            geolocation={
                "latitude": self.settings.default_lat,
                "longitude": self.settings.default_lng,
            },
            permissions=["geolocation"],
            extra_http_headers={"accept-language": "en-IN,en;q=0.9"},
        )
        await context.add_init_script(_STEALTH_INIT_SCRIPT)
        return context

    async def profile_context(self, name: str) -> BrowserContext:
        """Return a cached context backed by <backend>/.browser/<name>."""
        if self._playwright is None or not self.available:
            raise ProviderError(BROWSER_UNAVAILABLE)

        lock = self._profile_locks.get(name)
        if lock is None:
            lock = asyncio.Lock()
            self._profile_locks[name] = lock

        async with lock:
            context = self._profile_contexts.get(name)
            if context is not None:
                return context

            profile_dir = Path(self.settings.profile_dir)
            if not profile_dir.is_absolute():
                profile_dir = Path(__file__).resolve().parents[2] / profile_dir
            profile_dir = profile_dir / name

            try:
                context = await self._playwright.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    channel=self.settings.browser_channel,
                    headless=self.settings.headless,
                    locale="en-IN",
                    user_agent=DESKTOP_CHROME_UA,
                    viewport={"width": 1366, "height": 900},
                    geolocation={
                        "latitude": self.settings.default_lat,
                        "longitude": self.settings.default_lng,
                    },
                    permissions=["geolocation"],
                    extra_http_headers={"accept-language": "en-IN,en;q=0.9"},
                    args=[
                        *_CONTAINER_ARGS,
                        "--disable-blink-features=AutomationControlled",
                        "--disable-features=IsolateOrigins,site-per-process",
                        "--no-first-run",
                        "--window-size=1366,900",
                    ],
                    **_proxy_options(self.settings),
                )
            except Exception as exc:
                logger.exception("persistent profile %r failed to launch", name)
                raise ProviderError(BROWSER_UNAVAILABLE) from exc

            self._profile_contexts[name] = context
            logger.info("persistent profile %r ready at %s", name, profile_dir)
            return context

    async def close_context(self, context: BrowserContext) -> None:
        try:
            await context.close()
        except Exception:
            logger.warning("failed to close browser context", exc_info=True)

    async def stop(self) -> None:
        async with self._lock:
            self.available = False
            browser = self._browser
            playwright = self._playwright
            profile_contexts = list(self._profile_contexts.values())
            self._browser = None
            self._playwright = None
            self._profile_contexts.clear()
            self._profile_locks.clear()

        for context in profile_contexts:
            try:
                await context.close()
            except Exception:
                logger.warning("failed to close persistent profile context", exc_info=True)
        if browser is not None:
            try:
                await browser.close()
            except Exception:
                logger.warning("failed to close browser", exc_info=True)
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception:
                logger.warning("failed to stop playwright", exc_info=True)
        logger.info("browser engine stopped")

    async def fetch_json_in_page(
        self,
        page: Page,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: str | None = None,
    ) -> Any:
        """Run fetch() inside the page (cookies included) and parse the JSON."""
        try:
            result = await page.evaluate(
                _FETCH_SCRIPT,
                {
                    "url": url,
                    "method": method,
                    "headers": headers or {},
                    "body": body,
                },
            )
        except Exception as exc:
            raise ProviderError(f"in-page fetch failed: {str(exc)[:300]}") from exc

        if result.get("ok"):
            return result.get("data")

        status = result.get("status", 0)
        snippet = str(result.get("body", ""))[:300]
        raise ProviderError(
            f"HTTP {status}: {snippet}",
            status_code=status,
            body=snippet,
        )
