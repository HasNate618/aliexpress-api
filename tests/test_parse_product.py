import copy
import json

import pytest

from aliexpress_api.errors import ParseFailure, UsageError
from aliexpress_api.parse.product_json import parse_product
from aliexpress_api.product import product_id_from


def test_url_and_bare_id_both_parse():
    assert product_id_from("1005001398867186") == "1005001398867186"
    assert product_id_from("https://www.aliexpress.com/item/1005001398867186.html") == "1005001398867186"
    assert (
        product_id_from("https://www.aliexpress.com/item/1005001398867186.html?gatewayAdapt=4itemAdapt")
        == "1005001398867186"
    )


def test_foreign_url_is_a_usage_error():
    with pytest.raises(UsageError):
        product_id_from("https://example.com/item/1005001398867186.html")


def test_product_shape(pdp_payload):
    record = parse_product(pdp_payload)
    assert record["title"].startswith("TOMZN")
    assert record["id"] == "1005001398867186"
    assert record["price"]["currency"] == "CAD"
    assert record["price"]["min"] <= record["price"]["max"]
    assert record["price"]["sale"] > 0
    assert record["images"] and record["images"][0].startswith("https://")
    assert len(record["skus"]) >= 5
    for sku in record["skus"]:
        assert set(sku) >= {"id", "name", "price", "stock", "salable"}
        assert sku["price"] and sku["price"] > 0
    assert record["stock_total"] > 0
    assert record["shipping"][0]["ship_to"] == "CA"
    assert record["shipping"][0]["cost"] > 0
    assert record["store"]["positive_rate"] > 0
    assert record["store"]["name"]
    assert record["specs"]["Brand Name"] == "TOMZN"
    assert record["category_path"] == "13/5/141914"
    assert record["rating"] == 4.7 and record["reviews"] == 80


def test_sku_names_are_option_labels(pdp_payload):
    names = [sku["name"] for sku in parse_product(pdp_payload)["skus"]]
    assert all(names), names
    assert "16A" in names


def test_missing_rating_is_null_not_zero(pdp_payload):
    payload = copy.deepcopy(pdp_payload)
    del payload["data"]["result"]["PC_RATING"]
    record = parse_product(payload)
    assert record["rating"] is None
    assert record["reviews"] is None


def test_currency_comes_from_the_response(pdp_payload):
    payload = json.loads(json.dumps(pdp_payload).replace('"CAD"', '"USD"'))
    assert parse_product(payload)["price"]["currency"] == "USD"


def test_empty_result_is_a_parse_failure():
    with pytest.raises(ParseFailure):
        parse_product({"data": {"result": {}}, "ret": ["FAIL_SYS_USER_VALIDATE::x"]})


def test_long_local_price_keeps_cents(pdp_payload):
    record = parse_product(pdp_payload)
    rounded = [sku["price"] for sku in record["skus"]]
    assert all(round(price, 2) == price for price in rounded)


def test_shipping_carries_the_displayed_currency(pdp_payload):
    shipping = parse_product(pdp_payload)["shipping"][0]
    assert shipping["currency"] == "CAD"
    assert shipping["cost"] == 2.91


def test_zero_price_is_zero_not_null(pdp_payload):
    payload = copy.deepcopy(pdp_payload)
    prices = payload["data"]["result"]["PRICE"]["skuIdStrPriceInfoMap"]
    first = next(iter(prices.values()))
    first["salePriceLocal"] = "C$0.00|0|0"
    first["salePriceString"] = "C$0.00"
    record = parse_product(payload)
    assert 0.0 in [sku["price"] for sku in record["skus"]]
