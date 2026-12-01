"""Configuration: defaults <- config file <- environment <- call overrides."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path

DEFAULTS = {
    "country": "CA",
    "currency": "CAD",
    "language": "en_US",
}
ENV_VARS = {
    "country": "AE_COUNTRY",
    "currency": "AE_CURRENCY",
    "language": "AE_LANGUAGE",
    "chromium_path": "AE_CHROMIUM",
}


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(base) / "aliexpress-api"


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return Path(base) / "aliexpress-api"


@dataclass(frozen=True)
class Config:
    country: str = DEFAULTS["country"]
    currency: str = DEFAULTS["currency"]
    language: str = DEFAULTS["language"]
    cache_path: Path = None  # type: ignore[assignment]
    search_ttl_s: int = 900
    product_ttl_s: int = 21600
    timeout_s: float = 30.0
    browser_timeout_s: float = 45.0
    chromium_path: str | None = None
    use_cache: bool = True

    def __post_init__(self) -> None:
        if self.cache_path is None:
            object.__setattr__(self, "cache_path", cache_dir())

    @property
    def region_cookie(self) -> str:
        """The cookie AliExpress reads for region, currency and language."""
        return (
            f"site=glo&c_tp={self.currency}&region={self.country}&b_locale={self.language}"
        )

    @property
    def accept_language(self) -> str:
        lang = self.language.split("_")[0]
        return f"{lang}-{self.country},{lang};q=0.9"


def _from_file() -> dict:
    path = config_dir() / "config.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _from_env() -> dict:
    return {key: value for key, value in ((k, os.environ.get(v)) for k, v in ENV_VARS.items()) if value}


def load_config(**overrides) -> Config:
    """Resolve configuration. ``None`` overrides are ignored, not applied."""
    merged: dict = dict(DEFAULTS)
    merged.update({k: v for k, v in _from_file().items() if k in Config.__dataclass_fields__})
    merged.update(_from_env())
    merged.update({k: v for k, v in overrides.items() if v is not None})
    if "cache_path" in merged and not isinstance(merged["cache_path"], Path):
        merged["cache_path"] = Path(merged["cache_path"])
    return Config(**merged)


def with_overrides(config: Config, **overrides) -> Config:
    return replace(config, **{k: v for k, v in overrides.items() if v is not None})
