# AliExpress Agent CLI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship `ae`, a JSON-first CLI that searches AliExpress and reads full product records for an AI agent on a Canadian machine.

**Architecture:** Two transports behind one package. Search is one `curl_cffi` HTTP request per page whose embedded `_init_data_` JSON is parsed. Product detail loads the item page in headless Chromium (patchright, system binary) and reads the `mtop.aliexpress.pdp.pc.query` response the page makes for itself. A file cache and a config resolver sit in front of both; `cli.py` is a thin argparse shell over `search.py` and `product.py`.

**Tech Stack:** Python 3.11+ (dev on 3.14), `uv`, `curl_cffi`, `patchright` + system Chromium, `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-01-aliexpress-agent-api-design.md`

## Global Constraints

- Defaults: `country="CA"`, `currency="CAD"`, `language="en_US"`.
- Exit codes: `2` blocked, `3` not_found, `4` parse, `5` network, `64` usage. Success `0`.
- Every JSON error is `{"error":{"kind","message","hint"}}` on stdout, one document.
- Search cache TTL 900 s; product cache TTL 21600 s. Cache records carry `"cached"` and `"age_seconds"`.
- One request at a time; 400 ms between search page fetches; at most one fallback retry per search.
- No logging on stdout in `--json` mode; diagnostics to stderr only.
- No new dependency beyond `curl_cffi`, `patchright`, `pytest`.
- Money as floats with an explicit `currency`; counts as ints; never a formatted string where a number exists.

## Review Focus

- **A search card with no `prices` object.** Eight of sixty cards on a live page had none; the run must skip them and still return the rest rather than raising `KeyError`.
- **A punish page instead of results.** `_____tmd_____` in the body must produce `kind: "blocked"` and exit 2 after exactly one browser fallback, not a parse error and not a retry loop.
- **A product id that does not exist.** The pdp call returns no `pdp.pc.query` response or an empty `data.result`; result must be `kind: "not_found"` and exit 3, distinct from a block.
- **Currency/region drift.** A response quoting `USD` or ship-to `US` while config says `CAD`/`CA` must be reported with the currency the response actually carries, never relabelled.
- **Missing fields inside a present record.** Products with no rating, no seller rate, or no shipping option must yield `null` for those keys, not omit them and not zero-fill.

---

### Task 1: Scaffold, config, errors, CLI spine

**Files:**
- Create: `pyproject.toml`, `README.md`, `.gitignore`
- Create: `src/aliexpress_api/__init__.py`, `src/aliexpress_api/config.py`, `src/aliexpress_api/errors.py`, `src/aliexpress_api/cli.py`
- Test: `tests/test_config.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `Config(country, currency, language, cache_dir: Path, search_ttl_s, product_ttl_s, timeout_s, browser_timeout_s, chromium_path: str|None)`, `load_config(**overrides) -> Config`; `class AliExpressError(Exception)` with `kind: str`, `exit_code: int`, `to_dict() -> dict`; `main(argv: list[str] | None = None) -> int`.

- [x] **Step 1: Write failing tests**

```python
# tests/test_config.py
def test_defaults_are_canada(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    c = load_config()
    assert (c.country, c.currency, c.language) == ("CA", "CAD", "en_US")

def test_file_overrides_defaults_and_flags_beat_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".config/aliexpress-api").mkdir(parents=True)
    (tmp_path / ".config/aliexpress-api/config.json").write_text('{"country":"US","currency":"USD"}')
    assert load_config().country == "US"
    assert load_config(country="GB").country == "GB"
```

```python
# tests/test_cli.py
def test_unknown_command_is_usage_error(capsys):
    assert main(["frobnicate"]) == 64
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["kind"] == "usage"

def test_version_flag(capsys):
    assert main(["--version"]) == 0
```

- [x] **Step 2: Run to confirm failure.** `uv run pytest tests/test_config.py tests/test_cli.py -v` → FAIL, `ModuleNotFoundError`.

- [x] **Step 3: Implement.** `pyproject.toml` with `[project.scripts] ae = "aliexpress_api.cli:entry"`, hatchling build, deps pinned to `curl_cffi>=0.17` and `patchright`. `config.py`: layering defaults ← JSON file ← env (`AE_COUNTRY`, `AE_CURRENCY`, `AE_LANGUAGE`) ← kwargs; cache dir `$XDG_CACHE_HOME/aliexpress-api` else `~/.cache/aliexpress-api`. `errors.py`: subclasses `Blocked, NotFound, ParseFailure, NetworkFailure, UsageError` setting `kind` and `exit_code`. `cli.py`: argparse with subcommands `search`, `product`, `--version`, `--json` default on; catches `AliExpressError`, prints `json.dumps(err.to_dict())`, returns `exit_code`.

- [x] **Step 4: Verify.** `uv run pytest -q` passes; `uv run ae --version` prints a version.

- [x] **Step 5: Commit.** `git add -A && git commit -m "feat: package scaffold, config layering, error kinds, CLI spine"`

---

### Task 2: Search HTML parsing (pure, fixture-driven)

**Files:**
- Create: `src/aliexpress_api/parse/__init__.py`, `src/aliexpress_api/parse/search_html.py`, `tests/fixtures/search_usb_c_hub.html` (a saved live page)
- Test: `tests/test_parse_search.py`

**Interfaces:**
- Produces: `extract_init_data(html: str) -> dict` (raises `ParseFailure` when the marker is missing); `parse_search(html: str) -> tuple[list[dict], dict]` returning `(items, page_info)` where each item matches the search-item JSON in the spec and `page_info = {"page": int, "page_size": int, "total": int}`.

- [x] **Step 1: Write failing tests**

```python
def test_extracts_sixty_cards_and_total(fixture_html):
    items, info = parse_search(fixture_html)
    assert len(items) >= 50
    assert info["total"] > 1000 and info["page"] == 1

def test_item_shape(fixture_html):
    items, _ = parse_search(fixture_html)
    it = items[0]
    assert set(it) == {"id","title","url","price","rating","sold","sold_count","sponsored","image"}
    assert it["id"].isdigit() and it["url"].endswith(f"/item/{it['id']}.html")
    assert it["price"]["currency"] == "CAD" and it["price"]["sale"] > 0
    assert it["image"].startswith("https://") and not it["image"].startswith("//")

def test_cards_without_prices_are_skipped(fixture_html_with_pricefree_card):
    items, _ = parse_search(fixture_html_with_pricefree_card)
    assert all(it["price"] is not None for it in items)
    assert len(items) == 2  # three cards in the fixture, one without prices

def test_punish_page_raises_blocked():
    with pytest.raises(Blocked):
        parse_search('<script>location.href="/_____tmd_____/punish?x5secdata=1"</script>')
```

- [x] **Step 2: Run to confirm failure.** `uv run pytest tests/test_parse_search.py -v` → FAIL.

- [x] **Step 3: Implement `search_html.py`.** Marker regex `window\._dida_config_\._init_data_\s*=\s*\{\s*data:\s*`, then `json.JSONDecoder().raw_decode` from the match end. Items at `obj["data"]["root"]["fields"]["mods"]["itemList"]["content"]`; info from the same `fields["pageInfo"]` (`totalResults`, `page`, `pageSize`). Per card: skip when `"prices"` absent or `productId` missing; `sold_count` from `trace.utLogMap.real_trade_count` as `int(x)` when the string is all digits else `None`; `sponsored = item.get("productType") != "natural"`; `rating` from `evaluation.starRating` else `None`; prefix `https:` to scheme-relative image URLs.

- [x] **Step 4: Verify.** `uv run pytest tests/test_parse_search.py -q` passes; add a `--update-fixture` note to the README rather than a test that hits the network.

- [x] **Step 5: Commit.** `git add -A && git commit -m "feat: parse AliExpress search SSR payload"`

---

### Task 3: Search transport, cache, live `ae search`

**Files:**
- Create: `src/aliexpress_api/transports/__init__.py`, `src/aliexpress_api/transports/http_search.py`, `src/aliexpress_api/cache.py`, `src/aliexpress_api/search.py`
- Test: `tests/test_search.py`, `tests/test_cache.py`

**Interfaces:**
- Produces: `fetch_search_page(query, *, page, sort, min_price, max_price, config) -> str`; `search(query, *, page=1, limit=None, sort=None, min_price=None, max_price=None, config, use_cache=True) -> dict` returning the search document from the spec minus `items` enrichment; `Cache(config)` with `.get(key: str, ttl_s: int) -> tuple[Any, float] | None` and `.set(key: str, value: Any) -> None`.

- [x] **Step 1: Write failing tests** — cache: `test_cache_roundtrip_within_ttl`, `test_cache_miss_after_ttl` (monkeypatch `time.time`); search: `test_sort_orders_maps_to_total_tranpro_desc` (assert the URL the fake session received), `test_limit_pages_and_truncates` (fake two pages of 60, `limit=70` → 70 items, two fetches), `test_punish_falls_back_once_to_browser` (fake HTTP returns punish, fake browser returns the fixture → items returned, `"cached": False`), `test_blocked_when_both_transports_punish` (raises `Blocked`).

- [x] **Step 2: Run to confirm failure.** `uv run pytest tests/test_search.py -q` → FAIL.

- [x] **Step 3: Implement.** `http_search.py`: `curl_cffi.requests.Session(impersonate="chrome")`, set `aep_usuc_f` from config, `accept-language` from language, params `{page, SortType, minPrice, maxPrice}` with `SortType` omitted when `sort is None`; query slug via `urllib.parse.quote(query.replace(" ", "-"))`. `search.py`: cache key from a sorted tuple serialised to JSON; loop pages with `time.sleep(0.4)` between them; on `Blocked` from HTTP, one attempt through `transports.browser.fetch_search_page`; wrap `curl_cffi` exceptions as `NetworkFailure`.

- [x] **Step 4: Verify live.** `uv run ae search "usb-c hub" --limit 5 --json | head -c 600`; then `uv run ae search "usb-c hub" --limit 70 --sort price_asc --json | jq '.items|length'` → `70`.

- [x] **Step 5: Commit.** `git add -A && git commit -m "feat: search transport with cache and browser fallback"`

---

### Task 4: Browser transport and product parsing

**Files:**
- Create: `src/aliexpress_api/nixshim.py`, `src/aliexpress_api/transports/browser.py`, `src/aliexpress_api/parse/product_json.py`, `src/aliexpress_api/product.py`, `tests/fixtures/pdp_1005001398867186.json`
- Test: `tests/test_parse_product.py`, `tests/test_product.py`

**Interfaces:**
- Produces: `nixshim.preload_libstdcxx() -> None`; `class BrowserSession` (context manager) with `.fetch_search_page(url) -> str` and `.fetch_product_json(product_id, config) -> dict`; `parse_product(payload: dict) -> dict` returning the product document from the spec; `product(product_id_or_url, *, config, use_cache=True) -> dict`; `product_id_from(value: str) -> str`.

- [x] **Step 1: Write failing tests**

```python
def test_url_and_bare_id_both_parse():
    assert product_id_from("https://www.aliexpress.com/item/1005001398867186.html?x=1") == "1005001398867186"
    assert product_id_from("1005001398867186") == "1005001398867186"
    with pytest.raises(UsageError):
        product_id_from("https://example.com/item/1.html")

def test_product_fixture_shape(pdp_payload):
    p = parse_product(pdp_payload)
    assert p["title"].startswith("TOMZN")
    assert p["price"]["currency"] == "CAD" and p["price"]["min"] <= p["price"]["max"]
    assert len(p["skus"]) >= 5 and all({"id","name","price","stock","salable"} == set(s) for s in p["skus"])
    assert p["shipping"][0]["ship_to"] == "CA"
    assert p["shipping"][0]["cost"] > 0 and p["store"]["positive_rate"] > 0
    assert p["specs"]["Brand Name"] == "TOMZN"

def test_missing_rating_is_null_not_zero(minimal_payload):
    assert parse_product(minimal_payload)["rating"] is None

def test_currency_comes_from_the_response(pdp_payload):
    payload = json.loads(json.dumps(pdp_payload).replace('"CAD"', '"USD"'))
    assert parse_product(payload)["price"]["currency"] == "USD"
```

- [x] **Step 2: Run to confirm failure.** `uv run pytest tests/test_parse_product.py -v` → FAIL.

- [x] **Step 3: Implement.** `nixshim.preload_libstdcxx()`: `import greenlet` in a try/except; on `ImportError`, glob `/nix/store/*-gcc-*-lib/lib/libstdc++.so.6`, `ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)`, retry. Must be called before `from patchright.sync_api import sync_playwright`, so `browser.py` does the import inside the class's lazy start. `BrowserSession.__enter__` launches `chromium.launch(headless=True, executable_path=config.chromium_path or first-hit-of(env ae, `$AE_CHROMIUM`, `/etc/profiles/per-user/nate/bin/chromium`, `shutil.which("chromium")`), args=["--no-sandbox"])` with a `new_context(locale=..., extra_http_headers={"accept-language": ...})` and the `aep_usuc_f` cookie. `fetch_product_json` attaches a `response` listener filtering `"pdp.pc.query" in url`, navigates with `wait_until="domcontentloaded"` and a `browser_timeout_s` budget, waits until a payload longer than 1 kB arrives, strips the JSONP wrapper (`body[body.index("(")+1:body.rindex(")")]`), and raises `NotFound` when only the 151-byte token response ever arrives. `fetch_search_page` navigates and returns `page.content()`.

- [x] **Step 4: Verify live.** `uv run ae product 1005001398867186 --json | jq '{title,price,skus:(.skus|length),ship:.shipping[0]}'` returns CAD prices, ≥5 SKUs, and a CA shipping option.

- [x] **Step 5: Commit.** `git add -A && git commit -m "feat: product detail via headless browser transport"`

---

### Task 5: `--with-detail`, agent README, final wiring

**Files:**
- Modify: `src/aliexpress_api/cli.py`, `src/aliexpress_api/search.py`
- Create: `README.md`
- Test: `tests/test_cli.py` (extend)

**Interfaces:**
- Consumes: `search()`, `product()`, `BrowserSession`.

- [x] **Step 1: Write failing test.** `test_with_detail_enriches_first_n` — monkeypatch `search_module.search` and `product_module.product`; assert `main(["search","x","--with-detail","2","--json"])` returns items where the first two carry a `"detail"` key and the third does not.

- [x] **Step 2: Run to confirm failure.** `uv run pytest tests/test_cli.py -v` → FAIL.

- [x] **Step 3: Implement.** `--with-detail N` opens one `BrowserSession` for the run, calls `product()` per id into item["detail"], closes it. README documents: install (`uv tool install --editable .`), the two commands with real sample output, the exit-code table, the config file, how the two transports work and why, and a "when it breaks" section naming the field paths from the spec as the place to update.

- [x] **Step 4: Verify.** `uv run ae search "usb-c hub" --limit 3 --with-detail 2 --json | jq '[.items[]|{id,has_detail:(.detail!=null)}]'`; full `uv run pytest -q` green.

- [x] **Step 5: Commit.** `git add -A && git commit -m "feat: --with-detail enrichment and agent-facing README"`

---

## Self-Review

- Spec coverage: every goal maps to Tasks 1–5; non-goals absent from the plan by construction; politeness constraints in Global Constraints and Task 3.
- Each Review Focus line has an owning test: price-free card → Task 2; punish → Task 2 and 3; missing product → Task 4; currency drift → Task 4; missing fields → Task 4.
- Types: `Config` fields used by Tasks 3–4 are the ones defined in Task 1; `BrowserSession` methods named in Task 3 match Task 4's definition.

---

## Execution notes (2026-12-01, native)

Implemented in this session on Python 3.14 / NixOS with system Chromium 151.

- Search over plain HTTP needed no browser fallback in any live run; the fallback
  path is covered by tests only, so it is unproven against a real punish page.
- `patchright` + system Chromium launches only after preloading a store
  `libstdc++.so.6` (the `nixshim` module), which the plan anticipated.
- Live timings: `search --limit 3` 1.3 s; `product <id>` 1.8 s including browser
  start; `search --limit 3 --with-detail 2` 4.2 s.
- Added beyond the plan: duplicate product ids are collapsed across pages
  (AliExpress repeats items between pages), and an empty query is a `usage`
  error rather than a `parse` error.
- Fixtures are trimmed real responses (search page: 3 cards, one deliberately
  stripped of its price block; product: only the modules the parser reads).
