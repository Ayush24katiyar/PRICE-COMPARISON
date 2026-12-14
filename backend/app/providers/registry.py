from app.core.browser import BrowserEngine
from app.providers.base import BaseProvider
from app.providers.bigbasket import BigBasketProvider
from app.providers.blinkit import BlinkitProvider
from app.providers.instamart import InstamartProvider
from app.providers.zepto import ZeptoProvider


def build_providers(browser: BrowserEngine) -> list[BaseProvider]:
    providers: list[BaseProvider] = []
    # ------------------------------------------------------------------
    # add adapters here
    #
    # Each platform adapter lives in app/providers/<platform>.py, subclasses
    # BaseProvider and is constructed with the shared browser engine:
    #
    #   providers.append(BlinkitProvider(browser))
    #
    # Registry order is the order results appear in API responses.
    # ------------------------------------------------------------------
    providers.append(BlinkitProvider(browser))
    providers.append(ZeptoProvider(browser))
    providers.append(InstamartProvider(browser))
    providers.append(BigBasketProvider(browser))
    return providers


# Rebuilt from build_providers() during app startup; empty until adapters land.
PROVIDERS: list[BaseProvider] = []


def configure(browser: BrowserEngine) -> list[BaseProvider]:
    PROVIDERS[:] = build_providers(browser)
    return PROVIDERS
