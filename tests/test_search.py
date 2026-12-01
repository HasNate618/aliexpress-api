import json

import pytest

from aliexpress_api import search as search_module
from aliexpress_api.config import load_config
from aliexpress_api.errors import Blocked, NetworkFailure
from aliexpress_api.transports import http_search


def _config(tmp_path, **overrides):
    return load_config(cache_path=tmp_path / "cache", **overrides)


def test_search_url_maps_sort_and_filters():
    url = http_search.search_url(
        "usb-c hub", page=2, sort="orders", min_price=10, max_price=40
    )
    assert "wholesale-usb-c-hub.html" in url
    assert "page=2" in url
    assert "SortType=total_tranpro_desc" in url and "minPrice=10" in url and "maxPrice=40" in url


def test_search_url_omits_sort_when_unset():
    assert "SortType" not in http_search.search_url("x")


def test_search_url_rejects_unknown_sort():
    with pytest.raises(ValueError):
        http_search.search_url("x", sort="cheapest")


def test_limit_pages_and_truncates(tmp_path, monkeypatch):
    calls = []

    def fake_parse(html):
        page = len(calls) + 1
        calls.append(page)
        items = [_item(f"{page}-{index}") for index in range(2)]
        return items, {"page": page, "page_size": 2, "total": 10}

    monkeypatch.setattr(search_module, "parse_search", fake_parse)
    monkeypatch.setattr(search_module, "Cache", lambda config: _NullCache())
    monkeypatch.setattr(search_module.http_search, "fetch_search_page", lambda url, config: "html")
    monkeypatch.setattr(search_module.time, "sleep", lambda s: None)
    monkeypatch.setattr(search_module.http_search, "search_url", lambda *a, **k: "u")

    document = search_module.search("usb-c hub", limit=3, config=_config(tmp_path))
    assert [item["id"] for item in document["items"]] == ["1-0", "1-1", "2-0"]
    assert len(calls) == 2
    assert document["cached"] is False


def test_duplicate_ids_across_pages_are_collapsed(tmp_path, monkeypatch):
    calls = []

    def fake_parse(html):
        calls.append(1)
        return [_item("same"), _item(f"p{len(calls)}")], {"page": 1, "page_size": 2, "total": 10}

    monkeypatch.setattr(search_module, "parse_search", fake_parse)
    monkeypatch.setattr(search_module, "Cache", lambda config: _NullCache())
    monkeypatch.setattr(search_module.http_search, "fetch_search_page", lambda url, config: "html")
    monkeypatch.setattr(search_module.time, "sleep", lambda s: None)

    document = search_module.search("x", limit=3, config=_config(tmp_path))
    ids = [item["id"] for item in document["items"]]
    assert ids == ["same", "p1", "p2"]


def test_single_page_by_default(tmp_path, monkeypatch, search_html):
    calls = []
    monkeypatch.setattr(search_module, "Cache", lambda config: _NullCache())
    monkeypatch.setattr(
        search_module, "parse_search",
        lambda html: (calls.append(1), (_two_items(), {"page": 1, "page_size": 60, "total": 2}))[1],
    )
    monkeypatch.setattr(search_module.http_search, "fetch_search_page", lambda url, config: "html")
    document = search_module.search("x", config=_config(tmp_path))
    assert len(calls) == 1
    assert len(document["items"]) == 2


def test_cache_hit_marks_document_cached(tmp_path, monkeypatch):
    from aliexpress_api.cache import Cache

    cache = Cache(_config(tmp_path))
    monkeypatch.setattr(search_module, "Cache", lambda config: cache)
    monkeypatch.setattr(search_module, "parse_search", lambda html: (_two_items(), {"page": 1, "page_size": 60, "total": 2}))
    fetches = []
    monkeypatch.setattr(
        search_module.http_search, "fetch_search_page", lambda url, config: fetches.append(url) or "html"
    )
    first = search_module.search("x", config=_config(tmp_path))
    second = search_module.search("x", config=_config(tmp_path))
    assert first["cached"] is False and second["cached"] is True
    assert len(fetches) == 1


def test_punish_falls_back_once_to_browser(tmp_path, monkeypatch):
    monkeypatch.setattr(search_module, "Cache", lambda config: _NullCache())
    monkeypatch.setattr(
        search_module.http_search, "fetch_search_page",
        lambda url, config: (_ for _ in ()).throw(Blocked("punish")),
    )
    monkeypatch.setattr(search_module, "parse_search", lambda html: (_two_items(), {"page": 1, "page_size": 60, "total": 2}))

    class FakeBrowser:
        def __init__(self):
            self.calls = 0

        def fetch_search_page(self, url):
            self.calls += 1
            return "<html>rendered</html>"

    browser = FakeBrowser()
    document = search_module.search("x", config=_config(tmp_path), browser=browser)
    assert len(document["items"]) == 2
    assert browser.calls == 1


def test_blocked_when_both_transports_refuse(tmp_path, monkeypatch):
    monkeypatch.setattr(search_module, "Cache", lambda config: _NullCache())
    monkeypatch.setattr(
        search_module.http_search, "fetch_search_page",
        lambda url, config: (_ for _ in ()).throw(Blocked("punish")),
    )

    class FakeBrowser:
        def fetch_search_page(self, url):
            raise Blocked("punish again")

    with pytest.raises(Blocked):
        search_module.search("x", config=_config(tmp_path), browser=FakeBrowser())


def test_network_error_is_wrapped(tmp_path, monkeypatch):
    monkeypatch.setattr(search_module, "Cache", lambda config: _NullCache())

    def boom(url, config, session=None):
        raise NetworkFailure("connection reset")

    monkeypatch.setattr(search_module.http_search, "fetch_search_page", boom)
    with pytest.raises(NetworkFailure):
        search_module.search("x", config=_config(tmp_path))


class _NullCache:
    def get(self, key, ttl_s):
        return None

    def set(self, key, value):
        pass


def _item(identifier: str) -> dict:
    return {
        "id": identifier,
        "title": identifier,
        "url": "u",
        "price": {"sale": 1.0, "original": None, "currency": "CAD", "discount_percent": None},
        "rating": None,
        "sold": None,
        "sold_count": None,
        "sponsored": False,
        "image": None,
    }


def _two_items():
    return [_item("1"), _item("2")]


def test_empty_query_is_a_usage_error(tmp_path):
    from aliexpress_api.errors import UsageError

    with pytest.raises(UsageError):
        search_module.search("   ", config=_config(tmp_path))


def test_no_cache_does_not_write(tmp_path, monkeypatch):
    from aliexpress_api.cache import Cache

    config = _config(tmp_path)
    cache = Cache(config)
    written = []
    monkeypatch.setattr(search_module, "Cache", lambda config: cache)
    monkeypatch.setattr(cache, "set", lambda key, value: written.append(key))
    monkeypatch.setattr(search_module, "parse_search", lambda html: (_two_items(), {"page": 1, "page_size": 60, "total": 2}))
    monkeypatch.setattr(search_module.http_search, "fetch_search_page", lambda url, config: "html")

    search_module.search("x", config=config, use_cache=False)
    assert written == []


def test_partial_cache_reports_the_age_of_the_cached_page(tmp_path, monkeypatch):
    from aliexpress_api.cache import Cache

    config = _config(tmp_path)
    cache = Cache(config)
    calls = []

    def fake_get(key, ttl_s):
        # First page cached 120s ago, second page never seen.
        if "1" in key.rsplit('"page": ', 1)[-1][:2] and not calls:
            calls.append(key)
            return ([_item("cached-1")], {"page": 1, "page_size": 2, "total": 10}), 120
        return None

    monkeypatch.setattr(search_module, "Cache", lambda config: cache)
    monkeypatch.setattr(cache, "get", fake_get)
    monkeypatch.setattr(cache, "set", lambda key, value: None)
    monkeypatch.setattr(
        search_module,
        "parse_search",
        lambda html: ([_item("fresh-2")], {"page": 2, "page_size": 2, "total": 10}),
    )
    monkeypatch.setattr(search_module.http_search, "fetch_search_page", lambda url, config: "html")

    document = search_module.search("x", limit=3, config=config)
    assert [item["id"] for item in document["items"]] == ["cached-1", "fresh-2"]
    assert document["cached"] is False
    assert document["age_seconds"] == 120
