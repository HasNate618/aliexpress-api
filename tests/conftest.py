import json
import sys
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def search_html():
    return (FIXTURES / "search_3cards.html").read_text()


@pytest.fixture
def pdp_payload():
    return json.loads((FIXTURES / "pdp_1005001398867186.json").read_text())
