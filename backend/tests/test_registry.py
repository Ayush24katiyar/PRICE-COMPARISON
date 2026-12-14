from app.providers import registry
from app.providers.base import BaseProvider
from app.providers.bigbasket import BigBasketProvider
from app.providers.blinkit import BlinkitProvider
from app.providers.instamart import InstamartProvider
from app.providers.zepto import ZeptoProvider

EXPECTED_NAMES = ["blinkit", "zepto", "instamart", "bigbasket"]
EXPECTED_CLASSES = [
    BlinkitProvider,
    ZeptoProvider,
    InstamartProvider,
    BigBasketProvider,
]


class DummyBrowser:
    """build_providers only stores the engine; it never touches it."""


def test_build_providers_returns_all_four_in_order() -> None:
    providers = registry.build_providers(DummyBrowser())

    assert [provider.name for provider in providers] == EXPECTED_NAMES
    assert [type(provider) for provider in providers] == EXPECTED_CLASSES
    assert all(isinstance(provider, BaseProvider) for provider in providers)
    assert all(provider.display_name.strip() for provider in providers)


def test_configure_replaces_providers_in_place() -> None:
    original = list(registry.PROVIDERS)
    try:
        registry.PROVIDERS.clear()
        before = registry.PROVIDERS

        configured = registry.configure(DummyBrowser())

        assert registry.PROVIDERS is before
        assert configured is before
        assert [provider.name for provider in registry.PROVIDERS] == EXPECTED_NAMES
    finally:
        registry.PROVIDERS[:] = original
