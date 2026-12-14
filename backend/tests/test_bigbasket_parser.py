import copy
import json
from pathlib import Path

from app.models.search import Offer
from app.providers.bigbasket import parse_search_response

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "bigbasket_milk.json").read_text(
        encoding="utf-8"
    )
)


def _products(payload: dict) -> list[dict]:
    return payload["tabs"][0]["product_info"]["products"]


def test_parses_real_products() -> None:
    offers = parse_search_response(FIXTURE)
    raw = {product["id"]: product for product in _products(FIXTURE)}

    assert len(offers) == len(raw) == 2
    assert all(isinstance(offer, Offer) for offer in offers)
    assert all(offer.platform == "bigbasket" for offer in offers)

    expected = {
        "40147618": (39.0, 40.0),
        "40147616": (28.0, 30.0),
    }
    for offer in offers:
        product_id = offer.product_url.split("/pd/", 1)[1].split("/", 1)[0]
        product = raw[product_id]
        price, mrp = expected[product_id]
        assert offer.title == product["desc"]
        assert offer.price == price
        assert offer.mrp == mrp
        assert offer.pack_size == product["w"]
        assert offer.image_url == product["images"][0]["m"]
        assert offer.product_url == f"https://www.bigbasket.com{product['absolute_url']}"


def test_mrp_missing_is_none() -> None:
    payload = copy.deepcopy(FIXTURE)
    del _products(payload)[0]["pricing"]["discount"]["mrp"]

    offers = parse_search_response(payload)

    assert offers[0].mrp is None
    assert offers[0].price == 39.0


def test_mrp_zero_or_empty_is_none() -> None:
    payload = copy.deepcopy(FIXTURE)
    _products(payload)[0]["pricing"]["discount"]["mrp"] = ""

    offers = parse_search_response(payload)

    assert offers[0].mrp is None


def test_pack_size_falls_back_to_magnitude_unit_and_pack_desc() -> None:
    payload = copy.deepcopy(FIXTURE)
    product = _products(payload)[0]
    del product["w"]

    offers = parse_search_response(payload)

    assert offers[0].pack_size == "500 ml Pouch"


def test_malformed_product_is_skipped() -> None:
    payload = copy.deepcopy(FIXTURE)
    _products(payload).append({"id": "broken", "desc": "No pricing"})

    offers = parse_search_response(payload)

    assert len(offers) == 2


def test_deduplicates_by_id_keeping_lowest_price() -> None:
    payload = copy.deepcopy(FIXTURE)
    products = _products(payload)
    duplicate = copy.deepcopy(products[0])
    duplicate["pricing"]["discount"]["prim_price"]["sp"] = "45"
    products.append(duplicate)
    cheaper = copy.deepcopy(products[0])
    cheaper["pricing"]["discount"]["prim_price"]["sp"] = "35"
    products.append(cheaper)

    offers = parse_search_response(payload)

    assert len(offers) == 2
    assert offers[0].price == 35.0


def test_empty_products_returns_empty_list() -> None:
    payload = {"tabs": [{"product_info": {"products": []}}]}

    assert parse_search_response(payload) == []


def test_missing_tabs_returns_empty_list() -> None:
    assert parse_search_response({}) == []
