"""Parse the product list out of an AliExpress search page.

The page is server-rendered and carries its own hydration data in a script tag:

    window._dida_config_._init_data_= { data: {...} };

The ``{ data: ... }`` wrapper is not valid JSON (bare key), so the value after
``data:`` is decoded with ``raw_decode`` and the product list is read from
``.root.fields.mods.itemList.content``.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..errors import Blocked, ParseFailure

INIT_MARKER = re.compile(r"window\._dida_config_\._init_data_\s*=\s*\{\s*data:\s*")
PUNISH_MARKER = "_____tmd_____"


def is_punish_page(html: str) -> bool:
    return PUNISH_MARKER in html


def extract_init_data(html: str) -> dict:
    match = INIT_MARKER.search(html)
    if match is None:
        if is_punish_page(html):
            raise Blocked(
                "AliExpress served an anti-bot page instead of search results",
                hint="Retry later or from another connection; the CLI does not solve captchas.",
            )
        raise ParseFailure(
            "search page carried no _init_data_ payload",
            hint="AliExpress may have changed its markup; see the spec's field paths.",
        )
    try:
        return json.JSONDecoder().raw_decode(html, match.end())[0]
    except ValueError as exc:
        raise ParseFailure(f"could not decode search payload: {exc}") from exc


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def _absolute(url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http"):
        return url
    return "https://www.aliexpress.com" + (url if url.startswith("/") else "/" + url)


def build_item(card: dict) -> dict | None:
    """Normalise one search card. Returns None for cards with no price block."""
    prices = card.get("prices")
    product_id = card.get("productId")
    if not isinstance(prices, dict) or not product_id:
        return None
    sale = prices.get("salePrice") or {}
    original = prices.get("originalPrice") or {}
    sale_value = _as_float(sale.get("minPrice"))
    if sale_value is None:
        return None
    ut = (card.get("trace") or {}).get("utLogMap") or {}
    return {
        "id": str(product_id),
        "title": (card.get("title") or {}).get("displayTitle"),
        "url": f"https://www.aliexpress.com/item/{product_id}.html",
        "price": {
            "sale": sale_value,
            "original": _as_float(original.get("minPrice")),
            "currency": sale.get("currencyCode") or original.get("currencyCode"),
            "discount_percent": _as_int(
                sale.get("discount") if sale.get("discount") is not None else sale.get("minPriceDiscount")
            ),
        },
        "rating": _as_float((card.get("evaluation") or {}).get("starRating")),
        "sold": (card.get("trade") or {}).get("tradeDesc"),
        "sold_count": _as_int(ut.get("real_trade_count")),
        "sponsored": card.get("productType") not in (None, "natural"),
        "image": _absolute((card.get("image") or {}).get("imgUrl")),
    }


def parse_search(html: str) -> tuple[list[dict], dict]:
    """Return ``(items, page_info)`` for one search results page."""
    payload = extract_init_data(html)
    try:
        fields = payload["data"]["root"]["fields"]
        cards = fields["mods"]["itemList"]["content"]
    except (KeyError, TypeError) as exc:
        raise ParseFailure(
            f"search payload had no item list ({exc})",
            hint="AliExpress may have changed its markup; see the spec's field paths.",
        ) from exc
    if not isinstance(cards, list):
        raise ParseFailure("search item list was not a list")

    items = [item for item in (build_item(c) for c in cards if isinstance(c, dict)) if item]
    page_info = fields.get("pageInfo") or {}
    return items, {
        "page": _as_int(page_info.get("page")),
        "page_size": _as_int(page_info.get("pageSize")),
        "total": _as_int(page_info.get("totalResults")),
    }
