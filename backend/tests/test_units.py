from types import SimpleNamespace

import pytest

from app.models.search import Location, Offer, PlatformResult
from app.providers.base import BaseProvider
from app.services import orchestrator
from app.services.units import compute_unit_price, parse_pack_size


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("500 ml", (500.0, "ml")),
        ("1 L", (1000.0, "ml")),
        ("1l", (1000.0, "ml")),
        ("1 litre", (1000.0, "ml")),
        ("6 x 100 ml", (600.0, "ml")),
        ("6x100ml", (600.0, "ml")),
        ("2 x 500 g", (1000.0, "g")),
        ("6 x 1 L", (6000.0, "ml")),
        ("250 g", (250.0, "g")),
        ("1 kg", (1000.0, "g")),
        ("1kg", (1000.0, "g")),
        ("12 pcs", (12.0, "pc")),
        ("12 pieces", (12.0, "pc")),
        ("1 pc", (1.0, "pc")),
        ("6 pack", (6.0, "pc")),
        ("pack of 6", (6.0, "pc")),
    ],
)
def test_parse_pack_size(text: str, expected: tuple[float, str]) -> None:
    assert parse_pack_size(text) == expected


@pytest.mark.parametrize("text", [None, "", "   ", "large", "pack of", "100"])
def test_parse_pack_size_rejects_unparseable(text: str | None) -> None:
    assert parse_pack_size(text) is None


@pytest.mark.parametrize(
    ("price", "pack_size", "expected"),
    [
        (30, "1 L", ("₹30/L", 30.0, "L")),
        (13.5, "100 ml", ("₹135/L", 135.0, "L")),
        (66, "500 ml", ("₹132/L", 132.0, "L")),
        (120, "2 kg", ("₹60/kg", 60.0, "kg")),
        (25, "1 pc", ("₹25/pc", 25.0, "pc")),
        (10, None, (None, None, None)),
    ],
)
def test_compute_unit_price(
    price: float,
    pack_size: str | None,
    expected: tuple[str | None, float | None, str | None],
) -> None:
    assert compute_unit_price(price, pack_size) == expected


def test_compute_unit_price_rejects_invalid_input() -> None:
    assert compute_unit_price(0, "1 L") == (None, None, None)
    assert compute_unit_price(-5, "1 L") == (None, None, None)
    assert compute_unit_price(10, "large") == (None, None, None)


class _FakeProvider(BaseProvider):
    name = "fake"
    display_name = "Fake"

    def __init__(self, offers: list[Offer]) -> None:
        super().__init__(SimpleNamespace(available=True))
        self._offers = offers

    async def search(self, query: str, location: Location) -> PlatformResult:
        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status="ok",
            offers=list(self._offers),
            latency_ms=1,
        )


async def test_cheapest_uses_unit_price_not_pack_price() -> None:
    small = Offer(
        platform="fake",
        title="Milk 100 ml",
        pack_size="100 ml",
        price=13.5,
        product_url="https://example.test/small",
    )
    litre = Offer(
        platform="fake",
        title="Milk 1 L",
        pack_size="1 L",
        price=60.0,
        product_url="https://example.test/litre",
    )

    response = await orchestrator.search(
        "milk",
        Location(lat=28.6139, lng=77.2090),
        providers=[_FakeProvider([small, litre])],
    )

    result = response.results[0]
    assert [offer.pack_size for offer in result.offers] == ["1 L", "100 ml"]
    assert response.cheapest is not None
    assert response.cheapest.price == 60.0
    assert response.cheapest.unit_price == "₹60/L"
    assert response.cheapest.unit_price_value == 60.0
    assert result.offers[1].unit_price == "₹135/L"
