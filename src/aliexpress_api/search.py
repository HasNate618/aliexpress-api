"""Search orchestration: paging, cache, browser fallback."""

from __future__ import annotations

import json
import time

from .cache import CACHE_VERSION, Cache
from .config import Config, load_config
from .errors import AliExpressError, Blocked, UsageError
from .parse.search_html import parse_search
from .transports import http_search

PAGE_DELAY_S = 0.4
ALLOWED_SORTS = ("price_asc", "price_desc", "orders")


def _cache_key(**parts) -> str:
    return "search:" + json.dumps({"v": CACHE_VERSION, **parts}, sort_keys=True)


def search(
    query: str,
    *,
    page: int = 1,
    limit: int | None = None,
    sort: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    config: Config | None = None,
    use_cache: bool | None = None,
    browser=None,
) -> dict:
    """Return the search document: items plus paging, cache and total metadata."""
    if not (query or "").strip():
        raise UsageError("query is empty", hint='Pass a search term: ae search "usb-c hub"')
    config = config or load_config()
    use_cache = config.use_cache if use_cache is None else use_cache
    cache = Cache(config)

    items: list[dict] = []
    total: int | None = None
    page_size: int | None = None
    network_fetches = 0
    oldest_age = 0
    current = page

    while True:
        key = _cache_key(
            query=query.strip().lower(),
            page=current,
            sort=sort,
            min_price=min_price,
            max_price=max_price,
            country=config.country,
            currency=config.currency,
            language=config.language,
        )
        hit = cache.get(key, config.search_ttl_s) if use_cache else None
        if hit is not None:
            page_items, page_info = hit[0]
            oldest_age = max(oldest_age, hit[1])
        else:
            if network_fetches:
                time.sleep(PAGE_DELAY_S)
            url = http_search.search_url(
                query, page=current, sort=sort, min_price=min_price, max_price=max_price
            )
            page_items, page_info = parse_search(_fetch(url, config, browser))
            if use_cache:
                cache.set(key, [page_items, page_info])
            network_fetches += 1

        if total is None:
            total = page_info.get("total")
        if page_size is None:
            page_size = page_info.get("page_size")

        items = _dedupe(items + page_items)
        if limit is not None and len(items) >= limit:
            items = items[:limit]
            break
        if not page_items:
            break
        if limit is None:
            break
        if total is not None and current * (page_size or 60) >= total:
            break
        current += 1

    fully_cached = network_fetches == 0
    return {
        "query": query,
        "page": page,
        "page_size": page_size,
        "total": total,
        "cached": fully_cached,
        # Age of the oldest page that came from cache, even when other pages
        # were fetched fresh: partial staleness is still staleness.
        "age_seconds": oldest_age,
        "items": items,
    }


def _dedupe(items: list[dict]) -> list[dict]:
    """Keep the first occurrence of each product id, preserving order."""
    seen: set[str] = set()
    unique = []
    for item in items:
        key = str(item.get("id"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _fetch(url: str, config: Config, browser) -> str:
    """Plain HTTP first; one browser attempt when the site pushes back."""
    try:
        return http_search.fetch_search_page(url, config)
    except Blocked as http_error:
        if browser is not None:
            return browser.fetch_search_page(url)
        from .transports.browser import BrowserSession

        session = BrowserSession(config)
        try:
            session.start()
            return session.fetch_search_page(url)
        except AliExpressError:
            raise http_error
        finally:
            session.close()
