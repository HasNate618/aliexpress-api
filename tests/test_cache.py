import json
import time

from aliexpress_api.cache import Cache
from aliexpress_api.config import load_config


def _config(tmp_path):
    return load_config(cache_path=tmp_path)


def test_cache_roundtrip_within_ttl(tmp_path):
    cache = Cache(_config(tmp_path))
    cache.set("k", {"v": 1})
    assert cache.get("k", 60) == ({"v": 1}, 0)


def test_cache_miss_after_ttl(tmp_path, monkeypatch):
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    cache = Cache(_config(tmp_path))
    cache.set("k", {"v": 1})
    monkeypatch.setattr(time, "time", lambda: now + 901)
    assert cache.get("k", 900) is None


def test_cache_ignores_corrupt_files(tmp_path):
    cache = Cache(_config(tmp_path))
    cache.set("k", {"v": 1})
    cache._path("k").write_text("{not json")
    assert cache.get("k", 60) is None


def test_cache_dir_is_created_on_write(tmp_path):
    nested = tmp_path / "deep" / "cache"
    Cache(load_config(cache_path=nested)).set("k", [1, 2])
    assert json.loads(Cache(load_config(cache_path=nested))._path("k").read_text())["value"] == [1, 2]
