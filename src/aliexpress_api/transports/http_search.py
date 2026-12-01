"""Search transport: plain HTTP with a Chrome TLS fingerprint."""

from __future__ import annotations

import urllib.parse

from ..config import Config
from ..errors import NetworkFailure
from ..parse.search_html import is_punish_page
from ..errors import Blocked

BASE = "https://www.aliexpress.com/w/wholesale-{slug}.html"
SORT_PARAMS = {
    "price_asc": "price_asc",
    "price_desc": "price_desc",
    "orders": "total_tranpro_desc",
}


def search_url(
    query: str,
    *,
    page: int = 1,
    sort: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
) -> str:
    slug = urllib.parse.quote(query.strip().lower().replace(" ", "-"), safe="")
    params: list[tuple[str, str]] = [("page", str(page))]
    if sort:
        try:
            params.append(("SortType", SORT_PARAMS[sort]))
        except KeyError:
            raise ValueError(f"unknown sort {sort!r}") from None
    if min_price is not None:
        params.append(("minPrice", str(min_price)))
    if max_price is not None:
        params.append(("maxPrice", str(max_price)))
    return BASE.format(slug=slug) + "?" + urllib.parse.urlencode(params)


def fetch_search_page(url: str, config: Config, *, session=None) -> str:
    """Fetch one search page. Raises Blocked on an anti-bot page."""
    if session is None:
        from curl_cffi import requests as cffi

        session = cffi.Session(impersonate="chrome")
        session.cookies.set("aep_usuc_f", config.region_cookie, domain=".aliexpress.com")
    try:
        response = session.get(
            url,
            timeout=config.timeout_s,
            headers={"accept-language": config.accept_language},
        )
    except Exception as exc:  # curl_cffi raises its own exception types
        raise NetworkFailure(f"search request failed: {exc}") from exc
    html = response.text or ""
    if response.status_code != 200 or is_punish_page(html):
        raise Blocked(
            f"AliExpress refused the search request (HTTP {response.status_code})",
            hint="Retry later or from another connection; the CLI does not solve captchas.",
        )
    return html
