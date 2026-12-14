import copy
import json
from pathlib import Path

from app.providers.zepto import IMAGE_PREFIX, PRODUCT_URL_PREFIX, parse_search_response

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "zepto_milk.json").read_text(
        encoding="utf-8"
    )
)


def _products(payload: dict) -> list[dict]:
    return payload["layout"][0]["data"]["resolver"]["data"]["items"]


def test_parses_real_products() -> None:
    offers = parse_search_response(FIXTURE)
    products = [item["productResponse"] for item in _products(FIXTURE)]

    assert len(offers) == len(products) == 2
    assert all(offer.platform == "zepto" for offer in offers)
    assert all(offer.in_stock for offer in offers)

    expected = {
        "25eb526c-9c26-48cd-95a3-8e4058910f8a": (27.0, 27.0),
        "0cfdcd21-abb4-4151-bd80-f833942fa524": (32.0, 32.0),
    }
    by_variant = {offer.product_url.rsplit("/", 1)[-1]: offer for offer in offers}
    for product in products:
        variant = product["productVariant"]
        offer = by_variant[variant["id"]]
        price, mrp = expected[variant["id"]]
        assert offer.title == product["product"]["name"]
        assert offer.price == price
        assert offer.mrp == mrp
        assert offer.pack_size == variant["formattedPacksize"]
        assert offer.image_url == f"{IMAGE_PREFIX}{variant['images'][0]['path']}"


def test_product_url_uses_name_slug_and_variant_id() -> None:
    offers = parse_search_response(FIXTURE)
    product = _products(FIXTURE)[0]["productResponse"]
    variant = product["productVariant"]

    offer = next(
        offer for offer in offers if offer.product_url.endswith(variant["id"])
    )

    assert offer.product_url == (
        f"{PRODUCT_URL_PREFIX}nandini-toned-fresh-milk-pouch/pvid/{variant['id']}"
    )


def test_numeric_string_price_is_parsed() -> None:
    payload = copy.deepcopy(FIXTURE)
    product = _products(payload)[0]["productResponse"]
    product["sellingPrice"] = "₹2,500 "
    product["discountedSellingPrice"] = "₹2,500 "
    variant_id = product["productVariant"]["id"]

    offers = parse_search_response(payload)

    offer = next(offer for offer in offers if offer.product_url.endswith(variant_id))
    assert offer.price == 25.0


def test_missing_or_non_positive_mrp_is_none() -> None:
    payload = copy.deepcopy(FIXTURE)
    products = _products(payload)
    del products[0]["productResponse"]["mrp"]
    del products[0]["productResponse"]["productVariant"]["mrp"]
    products[1]["productResponse"]["mrp"] = 0
    del products[1]["productResponse"]["productVariant"]["mrp"]

    offers = parse_search_response(payload)

    assert len(offers) == 2
    assert all(offer.mrp is None for offer in offers)


def test_malformed_items_are_skipped() -> None:
    payload = copy.deepcopy(FIXTURE)
    items = _products(payload)
    del items[0]["productResponse"]["productVariant"]["id"]
    items.append("not-an-object")
    items.append({})

    offers = parse_search_response(payload)

    assert len(offers) == 1
    assert offers[0].product_url.endswith(
        _products(payload)[1]["productResponse"]["productVariant"]["id"]
    )


def test_deduplicates_by_product_url_keeping_lowest_price() -> None:
    payload = copy.deepcopy(FIXTURE)
    items = _products(payload)
    duplicate = copy.deepcopy(items[0])
    duplicate["productResponse"]["sellingPrice"] = 2500
    duplicate["productResponse"]["discountedSellingPrice"] = 2500
    items.append(duplicate)
    url_suffix = items[0]["productResponse"]["productVariant"]["id"]

    offers = parse_search_response(payload)

    assert len(offers) == 2
    deduped = next(offer for offer in offers if offer.product_url.endswith(url_suffix))
    assert deduped.price == 25.0


def test_empty_layout_returns_empty_list() -> None:
    assert parse_search_response({"layout": []}) == []
