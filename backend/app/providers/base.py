import asyncio
import logging
import time
from abc import ABC, abstractmethod

from app.core.browser import BrowserEngine
from app.core.config import get_settings
from app.models.search import Location, PlatformResult

logger = logging.getLogger(__name__)

_WARM_UP_TIMEOUT = 30.0


class BaseProvider(ABC):
    """Contract every platform adapter implements.

    Adapters own all knowledge of their platform (navigation, selectors, API
    shapes). They receive the shared browser engine and must return a single
    PlatformResult, including a normalized Offer per product.
    """

    name: str
    display_name: str

    def __init__(self, browser: BrowserEngine) -> None:
        self.browser = browser

    @abstractmethod
    async def search(self, query: str, location: Location) -> PlatformResult:
        """Fetch offers for ``query`` near ``location``."""

    async def warm_up(self) -> bool:
        """Prove warmth by running one real search at the default location.

        A homepage load proves nothing about the search path, so this runs
        ``search("milk", ...)`` -- the same navigation and API a user search
        needs -- and reports warm only when it returns ok with offers. Never
        raises (except cancellation, which propagates).
        """
        started = time.perf_counter()
        warm = False
        try:
            settings = get_settings()
            location = Location(lat=settings.default_lat, lng=settings.default_lng)
            result = await asyncio.wait_for(
                self.search("milk", location), timeout=_WARM_UP_TIMEOUT
            )
            warm = result.status == "ok" and bool(result.offers)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.info(
                "%s warm-up failed in %d ms (%s: %s)",
                self.name,
                int((time.perf_counter() - started) * 1000),
                type(exc).__name__,
                exc,
            )
            return False
        logger.info(
            "%s warm-up %s in %d ms",
            self.name,
            "succeeded" if warm else "found no offers",
            int((time.perf_counter() - started) * 1000),
        )
        return warm
