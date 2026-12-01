import json

import pytest

from aliexpress_api import cli
from aliexpress_api.errors import NotFound


def test_unknown_command_is_usage_error(capsys):
    assert cli.main(["frobnicate"]) == 64
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["kind"] == "usage"


def test_no_command_is_usage_error(capsys):
    assert cli.main([]) == 64
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "usage"


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])
    assert excinfo.value.code == 0
    assert "ae 0.1.0" in capsys.readouterr().out


def test_search_is_json_on_stdout(monkeypatch, capsys):
    monkeypatch.setattr(
        cli, "search",
        lambda *a, **k: {"query": "x", "page": 1, "page_size": 60, "total": 0, "cached": False, "age_seconds": 0, "items": []},
    )
    assert cli.main(["search", "x"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["query"] == "x"


def test_error_exit_code_surfaces(monkeypatch, capsys):
    def not_found(value, **kwargs):
        raise NotFound("no such product")

    monkeypatch.setattr(cli, "product", not_found)
    assert cli.main(["product", "1005001398867186"]) == 3
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "not_found"


def test_with_detail_enriches_first_n(monkeypatch, capsys):
    items = [
        {"id": str(i), "title": "t", "url": "u", "price": {}, "rating": None, "sold": None,
         "sold_count": None, "sponsored": False, "image": None}
        for i in range(3)
    ]
    monkeypatch.setattr(
        cli, "search",
        lambda *a, **k: {"query": "x", "page": 1, "page_size": 60, "total": 3, "cached": False,
                         "age_seconds": 0, "items": items},
    )
    monkeypatch.setattr(cli, "product", lambda value, **kwargs: {"id": value, "title": "detail"})

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("aliexpress_api.transports.browser.BrowserSession", lambda config: FakeSession())

    assert cli.main(["search", "x", "--with-detail", "2"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "detail" in payload["items"][0]
    assert "detail" in payload["items"][1]
    assert "detail" not in payload["items"][2]
    assert payload["items"][0]["detail"]["id"] == "0"


def test_negative_limit_is_a_usage_error(capsys):
    assert cli.main(["search", "x", "--limit", "-1"]) == 64
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "usage"


def test_min_price_above_max_price_is_a_usage_error(capsys):
    assert cli.main(["search", "x", "--min-price", "50", "--max-price", "10"]) == 64


def test_with_detail_tolerates_one_dead_product(monkeypatch, capsys):
    items = [
        {"id": "1", "title": "t", "url": "u", "price": {}, "rating": None, "sold": None,
         "sold_count": None, "sponsored": False, "image": None},
        {"id": "2", "title": "t", "url": "u", "price": {}, "rating": None, "sold": None,
         "sold_count": None, "sponsored": False, "image": None},
    ]
    monkeypatch.setattr(
        cli, "search",
        lambda *a, **k: {"query": "x", "page": 1, "page_size": 60, "total": 2, "cached": False,
                         "age_seconds": 0, "items": items},
    )

    def flaky(value, **kwargs):
        if value == "1":
            raise NotFound("gone")
        return {"id": value}

    monkeypatch.setattr(cli, "product", flaky)

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("aliexpress_api.transports.browser.BrowserSession", lambda config: FakeSession())

    assert cli.main(["search", "x", "--with-detail", "2"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["items"][0]["detail"] is None
    assert payload["items"][0]["detail_error"]["kind"] == "not_found"
    assert payload["items"][1]["detail"] == {"id": "2"}
