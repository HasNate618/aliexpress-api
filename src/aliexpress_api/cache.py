"""Small file cache so repeated agent calls do not re-hit AliExpress."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .config import Config

# Bump when the cached document shape changes, so old entries stop being served.
CACHE_VERSION = 2


class Cache:
    def __init__(self, config: Config):
        self.dir: Path = Path(config.cache_path)

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode()).hexdigest()[:32]
        return self.dir / f"{digest}.json"

    def get(self, key: str, ttl_s: int) -> tuple[Any, int] | None:
        """Return ``(value, age_seconds)`` when present and fresh, else None."""
        path = self._path(key)
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        stored_at = raw.get("stored_at")
        if not isinstance(stored_at, (int, float)) or "value" not in raw:
            return None
        age = int(time.time() - stored_at)
        if age < 0 or age > ttl_s:
            return None
        return raw["value"], age

    def set(self, key: str, value: Any) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._path(key).write_text(
                json.dumps({"stored_at": time.time(), "value": value}, ensure_ascii=False)
            )
        except OSError:
            pass
