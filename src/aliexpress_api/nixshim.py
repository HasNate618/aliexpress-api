"""NixOS shim: make compiled wheels that expect an FHS ``libstdc++`` importable.

``greenlet`` (pulled in by patchright/playwright) links against
``libstdc++.so.6`` by soname and has no rpath, which a plain NixOS system does
not provide. Preloading a store copy with ``RTLD_GLOBAL`` before the import
satisfies the loader. On non-Nix systems this is a no-op.
"""

from __future__ import annotations

import ctypes
import glob


def preload_libstdcxx() -> bool:
    """Preload ``libstdc++.so.6`` if importing greenlet would otherwise fail."""
    try:
        import greenlet  # noqa: F401

        return True
    except ImportError:
        pass
    for path in sorted(glob.glob("/nix/store/*-gcc-*-lib/lib/libstdc++.so.6")):
        try:
            ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            continue
        try:
            import greenlet  # noqa: F401

            return True
        except ImportError:
            continue
    return False
