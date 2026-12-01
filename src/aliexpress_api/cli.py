"""``ae`` — JSON-first AliExpress search and product reader for agents."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .config import load_config
from .errors import AliExpressError, UsageError
from .product import product
from .search import ALLOWED_SORTS, search


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--country", help="ship-to region, e.g. CA")
    common.add_argument("--currency", help="pricing currency, e.g. CAD")
    common.add_argument("--language", help="locale, e.g. en_US")
    common.add_argument("--chromium", help="path to a Chromium binary for product detail")
    common.add_argument("--no-cache", action="store_true", help="bypass the local cache")
    common.add_argument("--json", action="store_true", default=True, help="emit JSON (default)")

    parser = argparse.ArgumentParser(prog="ae", description=__doc__, parents=[common])
    parser.add_argument("--version", action="version", version=f"ae {__version__}")
    sub = parser.add_subparsers(dest="command")

    search_cmd = sub.add_parser("search", parents=[common], help="search products")
    search_cmd.add_argument("query")
    search_cmd.add_argument("--page", type=int, default=1)
    search_cmd.add_argument("--limit", type=int, default=None, help="stop after N results")
    search_cmd.add_argument("--sort", choices=list(ALLOWED_SORTS), default=None)
    search_cmd.add_argument("--min-price", type=float, default=None)
    search_cmd.add_argument("--max-price", type=float, default=None)
    search_cmd.add_argument(
        "--with-detail", type=int, default=0, metavar="N",
        help="attach the full product record to the first N results (slow: ~2s each)",
    )

    product_cmd = sub.add_parser("product", parents=[common], help="read one product")
    product_cmd.add_argument("id", help="product id or item URL")
    return parser


def _config(args):
    return load_config(
        country=args.country,
        currency=args.currency,
        language=args.language,
        chromium_path=args.chromium,
        use_cache=False if getattr(args, "no_cache", False) else None,
    )


def _validate_search_args(args) -> None:
    if args.page < 1:
        raise UsageError("--page must be 1 or greater", hint="Pages start at 1.")
    if args.limit is not None and args.limit < 1:
        raise UsageError("--limit must be 1 or greater", hint="Omit it for a single page of results.")
    if args.with_detail < 0:
        raise UsageError("--with-detail must be 0 or greater", hint="It is a count of results to enrich.")
    for flag, value in (("--min-price", args.min_price), ("--max-price", args.max_price)):
        if value is not None and value < 0:
            raise UsageError(f"{flag} must not be negative")
    if (
        args.min_price is not None
        and args.max_price is not None
        and args.min_price > args.max_price
    ):
        raise UsageError("--min-price is greater than --max-price")


def _run_search(args, config) -> dict:
    _validate_search_args(args)
    document = search(
        args.query,
        page=args.page,
        limit=args.limit,
        sort=args.sort,
        min_price=args.min_price,
        max_price=args.max_price,
        config=config,
    )
    if args.with_detail and document["items"]:
        from .transports.browser import BrowserSession

        targets = document["items"][: args.with_detail]
        with BrowserSession(config) as session:
            for item in targets:
                # One dead product must not throw away a page of good results.
                try:
                    item["detail"] = product(item["id"], config=config, browser=session)
                except AliExpressError as error:
                    item["detail"] = None
                    item["detail_error"] = error.to_dict()["error"]
    return document


def _dispatch(args) -> dict:
    config = _config(args)
    if args.command == "search":
        return _run_search(args, config)
    if args.command == "product":
        return product(args.id, config=config)
    raise UsageError(
        "no command given", hint="Try: ae search \"usb-c hub\" --limit 5 --json"
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        try:
            args = parser.parse_args(argv)
        except SystemExit as exit_request:
            if exit_request.code == 0:
                raise
            raise UsageError(
                "invalid arguments", hint="Run `ae --help` for the accepted commands and flags."
            ) from None
        document = _dispatch(args)
    except AliExpressError as error:
        print(json.dumps(error.to_dict(), ensure_ascii=False))
        return error.exit_code
    except ValueError as error:
        print(json.dumps({"error": {"kind": "usage", "message": str(error), "hint": None}}))
        return 64
    json.dump(document, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


def entry() -> None:
    sys.exit(main())
