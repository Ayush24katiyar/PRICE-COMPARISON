import copy
import json
from pathlib import Path
from types import SimpleNamespace

from app.providers import registry
from app.providers.instamart import parse_search_response

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "instamart_milk.json").read_text(
        encoding="utf-8"
    )
)
IMAGE_PREFIX = (
    "https://instamart-media-assets.swiggy.com/swiggy/image/upload/"
    "fl_lossy,f_auto,q_auto,h_544,w_504/"
)


def _items() -> list[dict]:
    items: list[dict] = []
    for card in FIXTURE["data"]["cards"]:
        items.extend(
            card["card"]["card"]["gridElements"]["infoWithStyle"]["items"]
        )
    return items


def test_parses_real_variations() -> None:
    items = _items()
    expected = sum(len(item.get("variations") or [item]) for item in items)
    offers = parse_search_response(FIXTURE)

    assert len(offers) == expected == 5

    for item in items:
        for variation in item.get("variations") or [item]:
            variation_id = variation.get("skuId") or variation.get("spinId")
            expected_url = (
                f"https://www.swiggy.com/instamart/item/{item['productId']}"
            )
            if variation_id:
                expected_url += f"?variation={variation_id}"
            offer = next(
                offer
                for offer in offers
                if offer.product_url == expected_url
                and offer.pack_size == variation.get("quantityDescription")
            )
            assert offer.platform == "instamart"
            assert offer.title == variation["displayName"]
            assert offer.price == float(variation["price"]["offerPrice"]["units"])
            assert offer.mrp == float(variation["price"]["mrp"]["units"])
            assert offer.image_url == f"{IMAGE_PREFIX}{variation['imageIds'][0]}"


def test_mrp_and_pack_size() -> None:
    offers = parse_search_response(FIXTURE)

    buffalo = next(
        offer
        for offer in offers
        if offer.title == "Country Delight Buffalo Milk"
        and offer.pack_size == "450 ml"
    )
    assert buffalo.price == 59.0
    assert buffalo.mrp == 62.0

    toned = next(
        offer
        for offer in offers
        if offer.title == "Nandini GoodLife Toned Milk"
        and offer.pack_size == "500 ml"
    )
    assert toned.price == 41.0
    assert toned.mrp == 41.0


def test_variations_emit_multiple_offers() -> None:
    multi = next(item for item in _items() if len(item.get("variations") or []) > 1)

    offers = [
        offer
        for offer in parse_search_response(FIXTURE)
        if f"/item/{multi['productId']}?variation=" in offer.product_url
    ]

    assert len(offers) == len(multi["variations"])


def test_variation_urls_identify_the_priced_pack() -> None:
    urls = {offer.product_url for offer in parse_search_response(FIXTURE)}

    assert urls == {
        "https://www.swiggy.com/instamart/item/PSHOXYIK8Y?variation=8Z6WI9SQ9B",
        "https://www.swiggy.com/instamart/item/PSHOXYIK8Y?variation=LYR6JDNJYI",
        "https://www.swiggy.com/instamart/item/CM7X2ZPHQY?variation=9TTKNNR6KU",
        "https://www.swiggy.com/instamart/item/CM7X2ZPHQY?variation=5MK5A1JJ4B",
        "https://www.swiggy.com/instamart/item/CM7X2ZPHQY?variation=CMAVS4M8VW",
    }


def test_malformed_variation_is_skipped() -> None:
    payload = copy.deepcopy(FIXTURE)
    first_item = payload["data"]["cards"][0]["card"]["card"]["gridElements"][
        "infoWithStyle"
    ]["items"][0]
    del first_item["variations"][0]["price"]

    offers = parse_search_response(payload)

    assert len(offers) == 4


def test_empty_cards_returns_empty_list() -> None:
    assert parse_search_response({"data": {"cards": []}}) == []


def test_instamart_is_registered() -> None:
    providers = registry.build_providers(SimpleNamespace())

    assert "instamart" in [provider.name for provider in providers]
