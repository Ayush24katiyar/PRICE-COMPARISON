import copy
import json
from pathlib import Path
from types import SimpleNamespace

from app.models.search import Location
from app.providers import registry
from app.providers.blinkit import parse_search_response

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "blinkit_milk.json").read_text(
        encoding="utf-8"
    )
)
LOCATION = Location(lat=28.6139, lng=77.2090)


def _cards(payload: dict) -> list[dict]:
    return [
        snippet["data"]
        for snippet in payload["response"]["snippets"]
        if snippet.get("widget_type") == "product_card_snippet_type_2"
    ]


def test_parses_real_cards() -> None:
    offers = parse_search_response(FIXTURE, LOCATION)
    raw_cards = {card["product_id"]: card for card in _cards(FIXTURE)}

    assert len(offers) == len(raw_cards) == 3
    assert all(offer.platform == "blinkit" for offer in offers)
    assert {offer.title: offer.price for offer in offers} == {
        "Mother Dairy Cow Milk": 65.0,
        "Country Delight Buffalo Milk": 59.0,
        "Amul Cow Milk": 33.0,
    }

    for offer in offers:
        product_id = offer.product_url.rsplit("/", 1)[-1]
        data = raw_cards[product_id]
        assert offer.title == data["name"]["text"]
        assert offer.pack_size == data["variant"]["text"]
        assert offer.image_url == data["image"]["url"]
        assert offer.product_url == f"https://blinkit.com/prn/x/prid/{product_id}"


def test_mrp_null_and_discounted() -> None:
    offers = {offer.title: offer for offer in parse_search_response(FIXTURE, LOCATION)}

    assert offers["Country Delight Buffalo Milk"].mrp == 62.0
    assert offers["Mother Dairy Cow Milk"].mrp is None


def test_price_parsing_strips_rupee_and_commas() -> None:
    payload = copy.deepcopy(FIXTURE)
    payload["response"]["snippets"][0]["data"]["normal_price"]["text"] = "₹1,234.50"

    offers = parse_search_response(payload, LOCATION)

    assert offers[0].price == 1234.5


def test_card_without_price_is_skipped() -> None:
    payload = copy.deepcopy(FIXTURE)
    data = payload["response"]["snippets"][0]["data"]
    title = data["name"]["text"]
    del data["normal_price"]

    offers = parse_search_response(payload, LOCATION)

    assert len(offers) == 2
    assert all(offer.title != title for offer in offers)


def test_empty_snippets_returns_empty_list() -> None:
    payload = {"is_success": True, "response": {"snippets": []}}

    assert parse_search_response(payload, LOCATION) == []


def test_blinkit_is_registered() -> None:
    providers = registry.build_providers(SimpleNamespace())

    assert "blinkit" in [provider.name for provider in providers]
