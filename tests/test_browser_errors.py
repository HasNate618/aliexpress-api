import pytest

from aliexpress_api.errors import Blocked, NotFound
from aliexpress_api.transports.browser import no_payload_error, unwrap_jsonp


def test_punish_page_is_reported_as_blocked():
    error = no_payload_error('<a href="/_____tmd_____/punish?x5secdata=1">', "1005001398867186")
    assert isinstance(error, Blocked)
    assert error.exit_code == 2


def test_plain_empty_page_is_reported_as_not_found():
    error = no_payload_error("<html><body>nothing</body></html>", "1005001398867186")
    assert isinstance(error, NotFound)
    assert error.exit_code == 3


def test_jsonp_wrapper_is_unwrapped():
    assert unwrap_jsonp('mtopjsonp2({"ret":["SUCCESS::ok"]})') == {"ret": ["SUCCESS::ok"]}
    assert unwrap_jsonp('{"ret":["SUCCESS::ok"]}') == {"ret": ["SUCCESS::ok"]}


def test_patchright_is_preferred_and_playwright_is_the_fallback(monkeypatch):
    import sys
    import types

    from aliexpress_api.transports.browser import sync_playwright_api

    chosen = []

    def fake(name):
        module = types.ModuleType(name)
        module.sync_playwright = lambda: chosen.append(name)
        return module

    monkeypatch.setitem(sys.modules, "patchright.sync_api", fake("patchright.sync_api"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake("playwright.sync_api"))

    sync_playwright_api()()
    assert chosen == ["patchright.sync_api"]

    monkeypatch.setitem(sys.modules, "patchright.sync_api", None)
    sync_playwright_api()()
    assert chosen[-1] == "playwright.sync_api"


def test_no_browser_library_is_a_network_failure(monkeypatch):
    import sys

    from aliexpress_api.errors import NetworkFailure
    from aliexpress_api.transports.browser import sync_playwright_api

    monkeypatch.setitem(sys.modules, "patchright.sync_api", None)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    with pytest.raises(NetworkFailure):
        sync_playwright_api()
