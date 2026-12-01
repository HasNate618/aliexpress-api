# aliexpress-api

JSON-first AliExpress search and product detail for AI agents. One command
answers "find the best <thing>" with data an agent can reason over: prices in
your currency, variants, stock, shipping to your country, seller reputation.

Built for a Canadian buyer, run by a machine. Output is JSON on stdout, errors
are JSON on stdout with a distinct exit code, and nothing prompts.

The problem worth solving was not the scraping: it is that an agent judging
"best" needs prices, variants, stock, shipping to a specific country and seller
reputation, and needs to know when a number is stale or missing rather than
being handed a plausible zero. AliExpress's detail endpoint is the part that
made it interesting — it refuses correctly signed plain HTTP and only answers a
real browser.

## Install

With uv:

```bash
uv tool install --editable .
ae --version
```

With Nix (flake includes Chromium and puts it on the wrapper's `PATH`):

```bash
nix run . -- search "usb-c hub" --limit 3 --json
nix profile install .#          # then: ae search ...
nix develop                     # dev shell with python, uv, chromium, jq
```

Product detail needs a Chromium binary. The CLI looks at `--chromium`, then
`AE_CHROMIUM`, then `PATH`, then the usual NixOS, Linux, macOS and Snap
locations. Either `patchright` (preferred, stealth fork) or `playwright` drives
it; whichever is installed is used. On NixOS with a uv/pip install, the CLI
preloads a store `libstdc++.so.6` so `greenlet` can import.

## Use

```bash
ae search "usb-c hub 7-in-1" --limit 20 --sort orders --json
ae search "usb-c hub" --limit 5 --min-price 20 --max-price 60 --json
ae search "mechanical keyboard" --limit 3 --with-detail 3 --json
ae product 1005001398867186 --json
ae product https://www.aliexpress.com/item/1005001398867186.html --json
```

`--limit` beyond 60 pages through results and counts unique products (AliExpress
repeats some between pages; duplicates are collapsed). `--sort` is `price_asc`,
`price_desc` or `orders`. `--with-detail N` attaches the full product record to
the first N results and costs about two seconds each, so it is off by default.
If one product cannot be read, that item gets `"detail": null` plus a
`detail_error` object and the rest of the page still comes back.

### Search output

```json
{"query":"usb-c hub","page":1,"page_size":60,"total":12668,
 "cached":false,"age_seconds":0,
 "items":[{"id":"1005012743136162","title":"Hagibis Knob USB C Hub …",
  "url":"https://www.aliexpress.com/item/1005012743136162.html",
  "price":{"sale":59.95,"original":150.25,"currency":"CAD","discount_percent":60},
  "rating":4.9,"sold":"3,000+ sold","sold_count":3000,
  "sponsored":false,"image":"https://ae-pic-a1.aliexpress-media.com/kf/…jpg"}]}
```

### Product output

```json
{"id":"1005001398867186","title":"TOMZN Main Switch Residual Current …",
 "url":"https://www.aliexpress.com/item/1005001398867186.html",
 "images":["https://…"],
 "price":{"sale":13.85,"original":21.21,"currency":"CAD","min":13.85,"max":15.14},
 "skus":[{"id":"12000023029538060","name":"16A","price":15.14,
          "original_price":22.5,"currency":"CAD","stock":9985,"salable":true}],
 "stock_total":49917,
 "shipping":[{"method":"CAINIAO_FULFILLMENT_STD","ship_from":"China","ship_to":"CA",
              "cost":2.91,"currency":"CAD","eta_min":"Dec. 09","eta_max":"Dec. 15",
              "days_min":9,"days_max":15}],
 "store":{"name":"TOMZN Official Store","id":300086,"seller_id":200422816,
          "country":"China","positive_rate":98.9,"sold_180d":"100,000+","rating":4.9},
 "rating":4.7,"reviews":80,"sold":"471 sold","category_path":"13/5/141914",
 "specs":{"Brand Name":"TOMZN"},"cached":false,"age_seconds":0}
```

Money is a number with an explicit `currency` on every price and shipping cost;
counts are numbers; `sold` keeps AliExpress's own string so nothing is invented.
Absent data is `null`, never zero-filled, and a real `0.0` price stays `0.0`.

Paging and staleness: `cached` is true only when *every* page in the document
came from the cache. `age_seconds` is the age of the oldest cached page even
when other pages were fetched fresh, so a partially stale document still says so.

## Errors and exit codes

Errors are one JSON document on stdout:

```json
{"error":{"kind":"blocked","message":"AliExpress refused the search request (HTTP 200)","hint":"Retry later or from another connection; the CLI does not solve captchas."}}
```

| Exit | `kind` | Meaning |
|------|--------|---------|
| 2 | `blocked` | anti-bot page, both transports refused |
| 3 | `not_found` | product id returned no data |
| 4 | `parse` | page arrived but its shape changed |
| 5 | `network` | connection or browser failure |
| 64 | `usage` | bad arguments |

## Configuration

Defaults are `country=CA`, `currency=CAD`, `language=en_US`. Precedence:
defaults → `~/.config/aliexpress-api/config.json` → env (`AE_COUNTRY`,
`AE_CURRENCY`, `AE_LANGUAGE`, `AE_CHROMIUM`) → CLI flags.

```json
{"country": "CA", "currency": "CAD", "language": "en_US"}
```

Response cache lives in `~/.cache/aliexpress-api` (15 minutes for searches, 6
hours for products). `--no-cache` neither reads nor writes it. Numeric flags are
validated: `--page`, `--limit` and prices must be positive, `--with-detail` must
be zero or more, and `--min-price` may not exceed `--max-price`.

## How it works, and why

- **Search** is server-rendered. One `curl_cffi` request per page with a Chrome
  TLS fingerprint; the product list comes out of the page's own hydration data
  (`window._dida_config_._init_data_`). If AliExpress serves its anti-bot page,
  the same URL is loaded once in the browser and the rendered HTML is parsed
  instead.
- **Product detail** cannot be had over plain HTTP: the page is client-rendered
  and its data endpoint refuses signed plain requests. So a headless Chromium
  loads the item page and the CLI reads the `mtop.aliexpress.pdp.pc.query`
  response the page makes for itself.
- **Politeness:** one request at a time, 400 ms between search pages, at most
  one fallback retry, no captcha solving, no proxies.

## What this is not

Unofficial and unaffiliated with AliExpress or Alibaba. It reads the same
responses the public storefront reads; it does not use the official Open
Platform API, any affiliate credentials, or a login.

AliExpress's terms prohibit automated access, so using this is your call and
your risk. It is built for one person's occasional lookups, not for bulk
crawling: one request at a time, a small delay between pages, one fallback
retry, no proxies, no IP rotation, and no captcha solving. When the site pushes
back, the CLI stops and says `blocked` rather than trying harder.

It also breaks when AliExpress changes its markup, which it does. The fix lives
in the two parser files named under "When it breaks".

Full design: `docs/superpowers/specs/2026-12-01-aliexpress-agent-api-design.md`.
Plan: `docs/superpowers/plans/2026-12-01-aliexpress-agent-cli.md`.

## When it breaks

AliExpress changes its markup and gating. The field paths this code depends on
are listed in the spec, and they live in exactly two files:

- `src/aliexpress_api/parse/search_html.py` — search card paths
- `src/aliexpress_api/parse/product_json.py` — detail module paths

If `kind` is `parse`, that is where to look. If it is `blocked`, the site is
refusing; wait rather than retry in a loop.

## Tests

```bash
uv run pytest -q
```

Fixtures in `tests/fixtures` are real AliExpress responses trimmed to the fields
the parsers read, so tests need no network.
