from abc import ABC, abstractmethod

from app.core.browser import BrowserEngine
from app.models.search import Location, PlatformResult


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

    async def warm_up(self) -> bool | None:
        """Optional: prepare a platform session so the first real search is fast.

        Return True when warm and False when not; None is treated as success.
        """
        return None
