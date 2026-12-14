from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main
from app.data.brands import extract_brand
from app.models.search import Location, Offer, PlatformResult
from app.providers import registry
from app.providers.base import BaseProvider
from app.services.grouping import group_offers
from app.services.units import compute_unit_price


def _offer(
    platform: str,
    title: str,
    price: float,
    pack_size: str | None = "500 ml",
    *,
    in_stock: bool = True,
    unit_price: bool = True,
    brand: str | None = None,
    product_url: str | None = None,
) -> Offer:
    if unit_price:
        display, value, basis = compute_unit_price(price, pack_size)
    else:
        display, value, basis = None, None, None
    return Offer(
        platform=platform,
        title=title,
        brand=brand,
        pack_size=pack_size,
        price=price,
        unit_price=display,
        unit_price_value=value,
        unit_basis=basis,
        product_url=product_url or f"https://example.test/{platform}/{title}",
        in_stock=in_stock,
    )


def test_same_pack_groups_and_other_pack_stays_separate() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Toned Milk 500 ml", 33),
        _offer("zepto", "Amul Taaza Toned Milk 500 ml", 27),
        _offer("instamart", "Amul Taaza Toned Milk 500 ml", 26),
        _offer("bigbasket", "Amul Taaza Toned Milk 1 L", 55, "1 L"),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2
    half_litre = next(group for group in groups if group.pack_size == "500 ml")
    assert half_litre.platform_count == 3
    assert {offer.platform for offer in half_litre.offers} == {
        "blinkit",
        "zepto",
        "instamart",
    }
    assert half_litre.cheapest.price == 26
    assert half_litre.costliest.price == 33

    litre = next(group for group in groups if group.pack_size == "1 L")
    assert litre.platform_count == 1


def test_variant_keywords_block_merge() -> None:
    offers = [
        _offer("blinkit", "Amul Gold Toned Milk 500 ml", 35),
        _offer("zepto", "Amul Taaza Toned Milk 500 ml", 27),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2
    for group in groups:
        assert group.platform_count == 1


def test_different_pack_does_not_merge_similar_titles() -> None:
    offers = [
        _offer("blinkit", "Heritage Special Milk 450 ml", 30, "450 ml"),
        _offer("zepto", "Heritage Toned Milk 500 ml", 31, "500 ml"),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2


def test_case_and_spacing_differences_merge() -> None:
    offers = [
        _offer("blinkit", "Amul cow milk 500ml", 30),
        _offer("zepto", "Amul Cow Milk 500 ml", 29),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    assert groups[0].platform_count == 2


def test_out_of_stock_offer_still_groups_and_keeps_flag() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Toned Milk 500 ml", 33, in_stock=False),
        _offer("zepto", "Amul Taaza Toned Milk 500 ml", 27),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    grouped = groups[0]
    assert grouped.platform_count == 2
    blinkit = next(offer for offer in grouped.offers if offer.platform == "blinkit")
    assert blinkit.in_stock is False


def test_duplicate_from_same_platform_keeps_cheapest() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Toned Milk 500 ml", 33),
        _offer("blinkit", "Amul Taaza Toned Milk 500ml", 30),
        _offer("zepto", "Amul Taaza Toned Milk 500 ml", 27),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    grouped = groups[0]
    assert grouped.platform_count == 2
    assert [offer.price for offer in grouped.offers] == [27, 30]


def test_spread_saving_math_and_deterministic_ordering() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Toned Milk 500 ml", 26),
        _offer("zepto", "Amul Taaza Toned Milk 500 ml", 33),
        _offer("instamart", "Amul Taaza Toned Milk 500 ml", 27),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    grouped = groups[0]
    assert grouped.cheapest.price == 26
    assert grouped.costliest.price == 33
    assert grouped.spread == 7.0
    assert grouped.saving_pct == round(7 / 33 * 100, 1)
    assert [offer.price for offer in grouped.offers] == [26, 27, 33]

    shuffled = [offers[1], offers[2], offers[0]]
    assert [group.model_dump() for group in group_offers(shuffled)] == [
        group.model_dump() for group in groups
    ]


def test_spread_uses_unit_rate_extremes_not_sticker_order() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Toned Milk 480 ml", 30.0, "480 ml"),
        _offer("zepto", "Amul Taaza Toned Milk 500 ml", 31.2, "500 ml"),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    grouped = groups[0]
    # Sticker price says blinkit is cheapest, but ₹30/480ml is a worse rate
    # than ₹31.20/500ml, so both extremes must come from the unit ordering.
    assert grouped.cheapest.platform == "zepto"
    assert grouped.costliest.platform == "blinkit"
    assert grouped.cheapest.unit_price_value == pytest.approx(62.4)
    assert grouped.costliest.unit_price_value == pytest.approx(62.5)
    assert grouped.saving_pct > 0
    assert grouped.spread >= 0


def test_unparseable_pack_never_becomes_costliest() -> None:
    offers = [
        _offer("blinkit", "Amul Cow Milk", 99.0, None),
        _offer("zepto", "Amul Cow Milk 500 ml", 30.0, "500 ml"),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    grouped = groups[0]
    assert grouped.cheapest.platform == "zepto"
    assert grouped.costliest.platform == "zepto"
    assert grouped.costliest.price == 30.0


def test_duplicate_platform_prefers_better_unit_rate_over_sticker_price() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Toned Milk 480 ml", 30.0, "480 ml"),
        _offer("blinkit", "Amul Taaza Toned Milk 500 ml", 31.2, "500 ml"),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    grouped = groups[0]
    assert grouped.platform_count == 1
    assert len(grouped.offers) == 1
    assert grouped.offers[0].pack_size == "500 ml"
    assert grouped.offers[0].price == pytest.approx(31.2)


def test_unparsable_packs_only_merge_on_exact_normalized_title() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Toned Milk", 30, None),
        _offer("zepto", "Amul Taaza Toned Milk", 27, None),
        _offer("instamart", "Nandini Toned Milk", 25, None),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2
    merged = next(group for group in groups if group.platform_count == 2)
    assert {offer.platform for offer in merged.offers} == {"blinkit", "zepto"}


def test_different_known_brands_never_merge() -> None:
    offers = [
        _offer("bigbasket", "Delite Cow Milk", 22),
        _offer(
            "blinkit",
            "Amul Cow Milk",
            33,
            product_url="https://blinkit.com/prn/x/prid/160704",
        ),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2
    assert {group.offers[0].title for group in groups} == {
        "Delite Cow Milk",
        "Amul Cow Milk",
    }


def test_amul_taaza_family_merges_across_three_platforms() -> None:
    offers = [
        _offer("zepto", "Amul Taaza Toned Fresh Milk | Pouch", 30),
        _offer("instamart", "Amul Taaza Milky Milk", 29),
        _offer("bigbasket", "Taaza Milk", 27),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    grouped = groups[0]
    assert grouped.platform_count == 3
    assert [(offer.platform, offer.price) for offer in grouped.offers] == [
        ("bigbasket", 27),
        ("instamart", 29),
        ("zepto", 30),
    ]
    assert "Amul" in grouped.title


def test_gold_and_taaza_variants_do_not_merge() -> None:
    offers = [
        _offer("blinkit", "Amul Gold Full Cream Fresh Milk | Pouch", 35),
        _offer("zepto", "Amul Taaza Toned Fresh Milk | Pouch", 30),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2


def test_variant_subset_still_merges() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Toned Fresh Milk", 30),
        _offer("zepto", "Amul Taaza", 28),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    assert groups[0].platform_count == 2


def test_sibling_variants_do_not_accumulate_in_one_group() -> None:
    # Platforms put processing (sorted-by-platform) order as Taaza, Taaza
    # Toned, Taaza Gold: blinkit < instamart < zepto.
    offers = [
        _offer("blinkit", "Amul Taaza Milk 500 ml", 30),
        _offer("instamart", "Amul Taaza Toned Milk 500 ml", 28),
        _offer("zepto", "Amul Taaza Gold Milk 500 ml", 35),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2
    assert {
        frozenset(offer.title for offer in group.offers) for group in groups
    } == {
        frozenset(
            {"Amul Taaza Milk 500 ml", "Amul Taaza Toned Milk 500 ml"}
        ),
        frozenset({"Amul Taaza Gold Milk 500 ml"}),
    }


def test_sibling_variants_reversed_input_gives_same_groups() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Milk 500 ml", 30),
        _offer("instamart", "Amul Taaza Toned Milk 500 ml", 28),
        _offer("zepto", "Amul Taaza Gold Milk 500 ml", 35),
    ]

    groups = group_offers([offers[2], offers[1], offers[0]])

    assert len(groups) == 2
    assert {
        frozenset(offer.title for offer in group.offers) for group in groups
    } == {
        frozenset(
            {"Amul Taaza Milk 500 ml", "Amul Taaza Toned Milk 500 ml"}
        ),
        frozenset({"Amul Taaza Gold Milk 500 ml"}),
    }


def test_taaza_merges_with_taaza_toned_subset() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Milk 500 ml", 30),
        _offer("instamart", "Amul Taaza Toned Milk 500 ml", 28),
    ]

    groups = group_offers(offers)

    assert len(groups) == 1
    assert groups[0].platform_count == 2
    assert {offer.title for offer in groups[0].offers} == {
        "Amul Taaza Milk 500 ml",
        "Amul Taaza Toned Milk 500 ml",
    }


def test_different_brands_same_pack_do_not_merge() -> None:
    offers = [
        _offer("blinkit", "Amul Taaza Milk 500 ml", 30),
        _offer("zepto", "Delite Taaza Milk 500 ml", 28),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2
    for group in groups:
        assert group.platform_count == 1


def test_heritage_special_and_toned_separate_on_pack() -> None:
    offers = [
        _offer(
            "blinkit", "Heritage Special Long Life Toned Milk", 30, "450 ml"
        ),
        _offer("zepto", "Heritage Toned Fresh Milk | Pouch", 31, "500 ml"),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2


def test_extract_brand_handles_possessives_and_plurals() -> None:
    assert extract_brand("Sid's Farm Tested Skim Milk") == "sid-s-farm"
    assert extract_brand("Taaza Milk") is None
    assert extract_brand("Amul Amul Gold") == "amul"


def test_offer_brand_field_overrides_title_extraction() -> None:
    offers = [
        _offer("blinkit", "Cow Milk", 33, brand="Amul"),
        _offer("zepto", "Cow Milk", 30, brand="Delite"),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2


def test_one_brand_unknown_generic_title_stays_separate() -> None:
    offers = [
        _offer("blinkit", "Nandini Pasteurised Toned Milk", 30),
        _offer("bigbasket", "Homogenised Pasteurised Cow's Pure Milk", 29),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2


def test_one_brand_unknown_generic_title_blocks_akshayakalpa() -> None:
    offers = [
        _offer("blinkit", "Akshayakalpa A2 Milk", 50),
        _offer("bigbasket", "Farm Fresh Milk", 50),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2


def test_identical_title_merges_parsed_and_unparsed_pack() -> None:
    raw_first = [
        _offer("bigbasket", "Amul Cow Milk", 33, None),
        _offer("zepto", "Amul Cow Milk", 30, "500 ml"),
    ]
    parsed_first = [
        _offer("blinkit", "Amul Cow Milk", 33, "500 ml"),
        _offer("zepto", "Amul Cow Milk", 30, None),
    ]

    for offers in (raw_first, parsed_first):
        groups = group_offers(offers)
        assert len(groups) == 1
        assert groups[0].platform_count == 2
        assert groups[0].pack_size == "500 ml"


def test_different_unparsed_pack_titles_stay_separate() -> None:
    offers = [
        _offer("blinkit", "Farm Cow Milk", 33, None),
        _offer("zepto", "Village Cow Milk", 30, None),
    ]

    groups = group_offers(offers)

    assert len(groups) == 2


class _StubBrowserEngine:
    """Replaces BrowserEngine so API tests never launch a real browser."""

    def __init__(self, settings=None) -> None:
        self.settings = settings
        self.available = False

    async def start(self) -> None:
        self.available = True

    async def stop(self) -> None:
        self.available = False


class _StubProvider(BaseProvider):
    name = "stub"
    display_name = "Stub"

    def __init__(self, name: str, offer: Offer) -> None:
        super().__init__(SimpleNamespace(available=True))
        self.name = name
        self.display_name = name.title()
        self._offer = offer

    async def search(self, query: str, location: Location) -> PlatformResult:
        return PlatformResult(
            platform=self.name,
            display_name=self.display_name,
            status="ok",
            offers=[self._offer],
            latency_ms=1,
        )


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "BrowserEngine", _StubBrowserEngine)
    providers = [
        _StubProvider(
            "stub-blk", _offer("stub-blk", "Amul Taaza Toned Milk 500 ml", 33)
        ),
        _StubProvider(
            "stub-zep", _offer("stub-zep", "Amul Taaza Toned Milk 500 ml", 27)
        ),
        _StubProvider(
            "stub-bb", _offer("stub-bb", "Amul Taaza Toned Milk 1 L", 55, "1 L")
        ),
    ]
    monkeypatch.setattr(registry, "PROVIDERS", providers)
    monkeypatch.setattr(registry, "configure", lambda browser: providers)
    with TestClient(main.create_app()) as test_client:
        yield test_client


def test_api_returns_groups_without_changing_results(client: TestClient) -> None:
    response = client.get("/api/v1/search", params={"q": "milk"})

    assert response.status_code == 200
    body = response.json()
    assert len(body["results"]) == 3
    assert all(platform["offers"] for platform in body["results"])
    assert isinstance(body["groups"], list)
    assert len(body["groups"]) == 2
    assert all(group["offers"] for group in body["groups"])
