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
