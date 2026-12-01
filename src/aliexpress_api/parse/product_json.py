"""Parse the MTOP ``pdp.pc.query`` payload into one product record.

Every path below was read off a live response on 2026-12-01 and is part of the
contract with AliExpress's current markup; when the site reorganises its
modules, this file is where the fix goes.
"""

from __future__ import annotations

import re
from typing import Any

from ..errors import ParseFailure

_MONEY_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)")


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _as_int(value: Any) -> int | None:
    number = _as_float(value)
    return int(number) if number is not None and number == int(number) else None


def _local_price(value: Any) -> float | None:
    """``"C$15.14|15|14"`` -> ``15.14``; falls back to the first number in a string."""
    if not isinstance(value, str):
        return None
    parts = value.split("|")
    if len(parts) >= 3:
        whole, cents = parts[1].strip(), parts[2].strip()
        if whole.isdigit():
            cents = (cents + "00")[:2] if cents else "00"
            if cents.isdigit():
                return float(f"{whole}.{cents}")
    match = _MONEY_RE.search(value)
    return float(match.group(1).replace(",", "")) if match else None


def _first_number(*candidates: float | None) -> float | None:
    """First candidate that is not None, so a genuine 0.0 survives."""
    for candidate in candidates:
        if candidate is not None:
            return candidate
    return None


def _skus(result: dict) -> tuple[list[dict], str | None]:
    sku_module = result.get("SKU") or {}
    price_map = (result.get("PRICE") or {}).get("skuIdStrPriceInfoMap") or {}
    target = (result.get("PRICE") or {}).get("targetSkuPriceInfo") or {}

    names: dict[int, dict[int, str]] = {}
    for prop in sku_module.get("skuProperties") or []:
        prop_id = prop.get("skuPropertyId")
        values = {}
        for value in prop.get("skuPropertyValues") or []:
            label = value.get("propertyValueDisplayName") or value.get("propertyValueName")
            if value.get("propertyValueIdLong") is not None and label:
                values[int(value["propertyValueIdLong"])] = label
        if prop_id is not None:
            names[int(prop_id)] = values

    def label_for(attr: str) -> str | None:
        labels = []
        for part in re.split(r"[;,]", attr or ""):
            prop_id, _, value_id = part.partition(":")
            value_id = value_id.split("#")[0]
            try:
                label = names.get(int(prop_id), {}).get(int(value_id))
            except ValueError:
                label = None
            if label:
                labels.append(label)
        return ", ".join(labels) or (attr or None)

    skus = []
    for path in sku_module.get("skuPaths") or []:
        sku_id = path.get("skuIdStr") or path.get("skuId")
        if sku_id is None:
            continue
        entry = price_map.get(str(sku_id)) or {}
        original = entry.get("originalPrice") or {}
        skus.append(
            {
                "id": str(sku_id),
                "name": label_for(path.get("skuAttr") or path.get("path") or ""),
                "price": _first_number(
                    _local_price(entry.get("salePriceLocal")),
                    _local_price(entry.get("salePriceString")),
                ),
                "original_price": _as_float(original.get("value")),
                "currency": original.get("currency"),
                "stock": _as_int(path.get("skuStock")),
                "salable": bool(path.get("salable")),
            }
        )

    currency = target.get("originalPrice", {}).get("currency")
    if currency is None:
        currency = next((s["currency"] for s in skus if s.get("currency")), None)
    return skus, currency


def _shipping(result: dict) -> list[dict]:
    options = []
    seen: set[str] = set()
    for layout in ((result.get("SHIPPING") or {}).get("deliveryLayoutInfo") or []):
        data = layout.get("bizData") or {}
        code = data.get("deliveryOptionCode")
        if code in seen:
            continue
        seen.add(code)
        options.append(
            {
                "method": code,
                "ship_from": data.get("shipFrom"),
                "ship_to": data.get("shipToCode"),
                "cost": _as_float(data.get("displayAmount")),
                "currency": data.get("displayCurrency") or data.get("currency"),
                "eta_min": data.get("displayEtaMinDate"),
                "eta_max": data.get("displayEtaMaxDate"),
                "days_min": _as_int(data.get("deliveryDayMin")),
                "days_max": _as_int(data.get("deliveryDayMax")),
            }
        )
    return options


def _store(result: dict) -> dict:
    card = result.get("SHOP_CARD_PC") or {}
    seller = card.get("sellerInfo") or {}
    benefits = {b.get("title", "").strip().lower(): b.get("value") for b in card.get("benefitInfoList") or []}
    return {
        "name": card.get("storeName"),
        "id": seller.get("storeNum"),
        "seller_id": seller.get("adminSeq"),
        "country": seller.get("countryCompleteName"),
        "positive_rate": _as_float(card.get("sellerPositiveRate")),
        "sold_180d": benefits.get("# sold in 180 days"),
        "rating": _as_float(benefits.get("store rating")),
    }


def _specs(result: dict) -> dict:
    props = ((result.get("PRODUCT_PROP_PC") or {}).get("showedProps")) or []
    return {p.get("attrName"): p.get("attrValue") for p in props if p.get("attrName")}


def parse_product(payload: dict) -> dict:
    """Normalise a decoded ``pdp.pc.query`` payload (JSONP already unwrapped)."""
    if not isinstance(payload, dict):
        raise ParseFailure("product payload was not an object")
    result = payload
    if "PRODUCT_TITLE" not in result:
        result = ((payload.get("data") or {}).get("result")) or {}
    if not isinstance(result, dict) or "PRODUCT_TITLE" not in result:
        ret = payload.get("ret")
        raise ParseFailure(
            f"product payload had no modules (ret={ret!r})",
            hint="AliExpress may have changed its markup; see the spec's field paths.",
        )

    skus, currency = _skus(result)
    target = (result.get("PRICE") or {}).get("targetSkuPriceInfo") or {}
    target_original = target.get("originalPrice") or {}
    if currency is None:
        currency = target_original.get("currency")

    sku_prices = [s["price"] for s in skus if s.get("price") is not None]
    rating_module = result.get("PC_RATING") or {}
    global_data = (result.get("GLOBAL_DATA") or {}).get("globalData") or {}
    product_id = global_data.get("productId") or (result.get("PRICE") or {}).get("productId")

    return {
        "id": str(product_id) if product_id is not None else None,
        "title": (result.get("PRODUCT_TITLE") or {}).get("text"),
        "url": f"https://www.aliexpress.com/item/{product_id}.html" if product_id else None,
        "images": (result.get("HEADER_IMAGE_PC") or {}).get("imagePathList") or [],
        "price": {
            "sale": _first_number(
                _local_price(target.get("salePriceLocal")),
                _local_price(target.get("salePriceString")),
            ),
            "original": _as_float(target_original.get("value")),
            "currency": currency,
            "min": min(sku_prices) if sku_prices else None,
            "max": max(sku_prices) if sku_prices else None,
        },
        "skus": skus,
        "stock_total": _as_int((result.get("QUANTITY_PC") or {}).get("totalAvailableInventory")),
        "shipping": _shipping(result),
        "store": _store(result),
        "rating": _as_float(rating_module.get("rating")),
        "reviews": _as_int(rating_module.get("totalValidNum")),
        "sold": rating_module.get("otherText"),
        "category_path": global_data.get("categoryPath"),
        "specs": _specs(result),
    }
