"""Browser transport: headless Chromium for the pages plain HTTP cannot have.

Product detail is fetched by loading the item page and reading the
``mtop.aliexpress.pdp.pc.query`` response the page makes for itself. The
endpoint refuses plain HTTP even when correctly signed; a headless browser that
is not logged in is served normally.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
from pathlib import Path

from ..config import Config
from ..errors import Blocked, NetworkFailure, NotFound, ParseFailure, UsageError
from ..nixshim import preload_libstdcxx
from ..parse.search_html import is_punish_page

ITEM_URL = "https://www.aliexpress.com/item/{product_id}.html"
PDP_API_MARKER = "pdp.pc.query"
_CHROMIUM_GLOBS = (
    # NixOS: per-user and system profiles.
    "/etc/profiles/per-user/*/bin/chromium",
    "/run/current-system/sw/bin/chromium",
    "/nix/var/nix/profiles/default/bin/chromium",
)
_CHROMIUM_NAMES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")
_FIXED_PATHS = (
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
    "/snap/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)


def chromium_candidates(config: Config) -> list[str]:
    """Every place worth looking for a browser, in the order worth trying."""
    candidates = [config.chromium_path, os.environ.get("AE_CHROMIUM")]
    candidates += [shutil.which(name) for name in _CHROMIUM_NAMES]
    for pattern in _CHROMIUM_GLOBS:
        candidates += sorted(glob.glob(pattern))
    candidates += list(_FIXED_PATHS)
    return [candidate for candidate in candidates if candidate]


def find_chromium(config: Config) -> str:
    for candidate in chromium_candidates(config):
        if Path(candidate).exists():
            return candidate
    raise UsageError(
        "no Chromium binary found",
        hint="Pass --chromium PATH or set AE_CHROMIUM; product detail needs a real browser.",
    )


def unwrap_jsonp(body: str) -> dict:
    """``mtopjsonp2({...})`` -> parsed object."""
    text = body.strip()
    start, end = text.find("("), text.rfind(")")
    if start != -1 and end > start:
        text = text[start + 1 : end]
    try:
        return json.loads(text)
    except ValueError as exc:
        raise ParseFailure(f"product response was not JSON: {exc}") from exc


def sync_playwright_api():
    """Return ``sync_playwright`` from patchright, falling back to playwright.

    Both expose the same API for what this module uses. patchright is the
    stealth fork and is preferred; playwright is what a distro or nixpkgs is
    more likely to package.
    """
    errors = []
    for module_name in ("patchright.sync_api", "playwright.sync_api"):
        try:
            module = __import__(module_name, fromlist=["sync_playwright"])
            return module.sync_playwright
        except ImportError as exc:
            errors.append(f"{module_name}: {exc}")
    raise NetworkFailure(
        "no browser automation library available",
        hint="Install patchright (preferred) or playwright: uv pip install patchright",
    )


def no_payload_error(page_html: str, product_id: str) -> Exception:
    """Decide why a product page yielded no payload: a block, or a missing product."""
    if is_punish_page(page_html):
        return Blocked(
            f"AliExpress served an anti-bot page instead of product {product_id}",
            hint="Wait before retrying; the CLI does not solve captchas.",
        )
    return NotFound(
        f"AliExpress returned no product data for id {product_id}",
        hint=(
            "The id may be wrong, or the product removed, region-restricted or "
            "behind a wall this page did not label as a block. Retry later if the "
            "id is known good."
        ),
    )


def _close_quietly(page) -> None:
    try:
        page and page.close()
    except Exception:
        pass


class BrowserSession:
    """One headless browser reused for a whole run."""

    def __init__(self, config: Config):
        self.config = config
        self._playwright = None
        self._browser = None
        self._context = None

    def __enter__(self) -> "BrowserSession":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def start(self) -> None:
        if self._context is not None:
            return
        try:
            preload_libstdcxx()
            sync_playwright = sync_playwright_api()
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(
                headless=True,
                executable_path=find_chromium(self.config),
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            self._context = self._browser.new_context(
                locale=self.config.language,
                extra_http_headers={"accept-language": self.config.accept_language},
            )
            self._context.add_cookies(
                [
                    {
                        "name": "aep_usuc_f",
                        "value": self.config.region_cookie,
                        "domain": ".aliexpress.com",
                        "path": "/",
                    }
                ]
            )
        except Exception as exc:
            self.close()
            raise NetworkFailure(f"could not start the browser: {exc}") from exc

    def close(self) -> None:
        for closer in (self._context, self._browser):
            try:
                closer and closer.close()
            except Exception:
                pass
        self._context = self._browser = None
        try:
            self._playwright and self._playwright.stop()
        except Exception:
            pass
        self._playwright = None

    def fetch_search_page(self, url: str) -> str:
        """Load a search URL in the browser and return the rendered HTML."""
        page = None
        try:
            page = self._context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=self.config.browser_timeout_s * 1000)
            html = page.content()
        except Exception as exc:
            raise NetworkFailure(f"browser could not load the search page: {exc}") from exc
        finally:
            _close_quietly(page)
        if is_punish_page(html):
            raise Blocked(
                "AliExpress served an anti-bot page to the browser too",
                hint="Wait before retrying; the CLI does not solve captchas.",
            )
        return html

    def fetch_product_json(self, product_id: str) -> dict:
        """Load an item page and return the payload its own JS requested."""
        try:
            page = self._context.new_page()
        except Exception as exc:
            raise NetworkFailure(f"browser is not available: {exc}") from exc
        payloads: list[str] = []

        def on_response(response):
            if PDP_API_MARKER not in response.url:
                return
            try:
                body = response.text()
            except Exception:
                return
            if len(body) > 1024:
                payloads.append(body)

        page.on("response", on_response)
        try:
            page.goto(
                ITEM_URL.format(product_id=product_id),
                wait_until="domcontentloaded",
                timeout=self.config.browser_timeout_s * 1000,
            )
            deadline = self.config.browser_timeout_s
            waited = 0.0
            while not payloads and waited < deadline:
                page.wait_for_timeout(250)
                waited += 0.25
            page_html = page.content()
        except Exception as exc:
            raise NetworkFailure(f"browser could not load the product page: {exc}") from exc
        finally:
            _close_quietly(page)

        if not payloads:
            raise no_payload_error(page_html, product_id)
        return unwrap_jsonp(payloads[-1])
