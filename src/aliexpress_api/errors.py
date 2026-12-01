"""Error kinds and the exit code each maps to.

An agent consuming this CLI distinguishes outcomes by exit code and by the
``error.kind`` field, so both are part of the contract and change only together.
"""

from __future__ import annotations

EXIT_CODES = {
    "blocked": 2,
    "not_found": 3,
    "parse": 4,
    "network": 5,
    "usage": 64,
}


class AliExpressError(Exception):
    """Base error carrying a machine-readable kind, hint and exit code."""

    kind = "network"

    def __init__(self, message: str, *, hint: str | None = None, kind: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        if kind is not None:
            self.kind = kind

    @property
    def exit_code(self) -> int:
        return EXIT_CODES.get(self.kind, 1)

    def to_dict(self) -> dict:
        return {"error": {"kind": self.kind, "message": self.message, "hint": self.hint}}


class Blocked(AliExpressError):
    kind = "blocked"


class NotFound(AliExpressError):
    kind = "not_found"


class ParseFailure(AliExpressError):
    kind = "parse"


class NetworkFailure(AliExpressError):
    kind = "network"


class UsageError(AliExpressError):
    kind = "usage"
