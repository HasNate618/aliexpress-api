"""Product orchestration: id parsing, cache, browser fetch."""

from __future__ import annotations

import json
import re
import urllib.parse

from .cache import CACHE_VERSION, Cache
from .config import Config, load_config
from .errors import NotFound, UsageError
from .parse.product_json import parse_product

_PRODUCT_ID = re.compile(r"/item/(\d{6,})(?:\.html)?(?:[?#/].*)?$")
_ALIEXPRESS_HOST = re.compile(r"(^|\.)aliexpress\.(com|us|ru|es|fr|de|it|nl|pl|pt|com\.br|com\.mx)$")


def product_id_from(value: str) -> str:
    """Accept a bare id, ``https://www.aliexpress.com/item/<id>.html``, or a path."""
    text = (value or "").strip()
    if not text:
        raise UsageError("no product id given", hint="Pass an AliExpress product id or item URL.")
    if text.isdigit():
        return text
    host = urllib.parse.urlparse(text).netloc.lower().split(":")[0]
    if not _ALIEXPRESS_HOST.search(host):
        raise UsageError(
            f"{value!r} is not an AliExpress product id or item URL",
            hint="Expected 1005001398867186 or https://www.aliexpress.com/item/1005001398867186.html",
        )
    match = _PRODUCT_ID.search(text)
    if match is None:
        raise UsageError(
            f"{value!r} is not an AliExpress product id or item URL",
            hint="Expected 1005001398867186 or https://www.aliexpress.com/item/1005001398867186.html",
        )
    return match.group(1)


def product(
    value: str,
    *,
    config: Config | None = None,
    use_cache: bool | None = None,
    browser=None,
) -> dict:
    config = config or load_config()
    use_cache = config.use_cache if use_cache is None else use_cache
    product_id = product_id_from(value)
    cache = Cache(config)
    key = "product:" + json.dumps(
        {
            "v": CACHE_VERSION,
            "id": product_id,
            "country": config.country,
            "currency": config.currency,
            "language": config.language,
        },
        sort_keys=True,
    )

    cached = cache.get(key, config.product_ttl_s) if use_cache else None
    if cached is not None:
        record, age = cached[0], cached[1]
        record = dict(record, cached=True, age_seconds=age)
        return record

    payload = _fetch_payload(product_id, config, browser)
    record = parse_product(payload)
    record["shipping"] = _prefer_region(record.get("shipping") or [], config.country)
    if not record.get("id"):
        record["id"] = product_id
    if not record.get("url"):
        record["url"] = f"https://www.aliexpress.com/item/{product_id}.html"
    record["cached"] = False
    record["age_seconds"] = 0
    if use_cache:
        cache.set(key, {k: v for k, v in record.items() if k not in ("cached", "age_seconds")})
    return record


def _prefer_region(options: list[dict], country: str) -> list[dict]:
    """Order the configured region's options first without dropping the rest."""
    matching = [o for o in options if (o.get("ship_to") or "").upper() == country.upper()]
    if not matching:
        return options
    return matching + [o for o in options if o not in matching]


def _fetch_payload(product_id: str, config: Config, browser) -> dict:
    if browser is not None:
        return browser.fetch_product_json(product_id)
    from .transports.browser import BrowserSession

    with BrowserSession(config) as session:
        return session.fetch_product_json(product_id)
