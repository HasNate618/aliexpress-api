import json

from aliexpress_api.config import load_config


def test_defaults_are_canada(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("AE_COUNTRY", raising=False)
    config = load_config()
    assert (config.country, config.currency, config.language) == ("CA", "CAD", "en_US")


def test_file_overrides_defaults_and_flags_beat_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("AE_COUNTRY", raising=False)
    directory = tmp_path / ".config" / "aliexpress-api"
    directory.mkdir(parents=True)
    (directory / "config.json").write_text(json.dumps({"country": "US", "currency": "USD"}))
    assert load_config().country == "US"
    assert load_config(country="GB").country == "GB"


def test_region_cookie_matches_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    config = load_config(country="CA", currency="CAD", language="en_US")
    assert config.region_cookie == "site=glo&c_tp=CAD&region=CA&b_locale=en_US"
    assert config.accept_language.startswith("en-CA")


def test_none_override_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert load_config(country=None).country == "CA"
