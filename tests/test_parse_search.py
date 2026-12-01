import pytest

from aliexpress_api.errors import Blocked, ParseFailure
from aliexpress_api.parse.search_html import extract_init_data, parse_search


def test_extracts_cards_and_total(search_html):
    items, info = parse_search(search_html)
    assert len(items) == 2
    assert info["total"] > 1000
    assert info["page"] == 1
    assert info["page_size"] == 60


def test_item_shape(search_html):
    items, _ = parse_search(search_html)
    item = items[0]
    assert set(item) == {
        "id", "title", "url", "price", "rating", "sold", "sold_count", "sponsored", "image",
    }
    assert item["id"].isdigit()
    assert item["url"].endswith(f"/item/{item['id']}.html")
    assert item["price"]["currency"] == "CAD"
    assert item["price"]["sale"] > 0
    assert item["image"].startswith("https://")
    assert item["title"]


def test_cards_without_prices_are_skipped(search_html):
    items, _ = parse_search(search_html)
    assert all(item["price"] for item in items)
    assert "1005000000000001" not in [item["id"] for item in items]


def test_sold_count_is_numeric_and_sponsored_is_boolean(search_html):
    items, _ = parse_search(search_html)
    for item in items:
        assert item["sold_count"] is None or isinstance(item["sold_count"], int)
        assert isinstance(item["sponsored"], bool)


def test_punish_page_raises_blocked():
    with pytest.raises(Blocked):
        parse_search('<script>location.href="/_____tmd_____/punish?x5secdata=1"</script>')


def test_missing_marker_is_a_parse_failure():
    with pytest.raises(ParseFailure):
        extract_init_data("<html><body>nothing here</body></html>")
