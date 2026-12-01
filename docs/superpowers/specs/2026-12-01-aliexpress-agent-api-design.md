# AliExpress search + product CLI for agents — design

## Intent and why

An AI agent needs to answer "find the best <product>" on AliExpress. The person
who runs it is one human in Canada, shopping personally; the *consumer* is an
LLM, not a human. That shapes everything below: machine-readable output, stable
field names, honest staleness and error signals, and no interactive prompts.

AliExpress has no public storefront API. The official Open Platform needs
developer/affiliate credentials and signing, and it exposes a narrower
catalogue than the site. So this reads what the site itself reads.

## Goals

- One command that returns structured search results for a query, priced in the
  user's currency and region.
- One command that returns the full product record: variants, stock, shipping
  options to Canada with cost and delivery window, seller reputation, specs.
- Output that an agent can reason over without further parsing: stable JSON,
  numbers as numbers, units and currency stated.
- Honest failure: a block, a missing product, and an empty result are three
  distinguishable outcomes with distinct exit codes.

## Non-goals

- MCP server, HTTP daemon, or any long-running service.
- Review text, Q&A, order history, cart, login, wishlists.
- Proxies, captcha solving, IP rotation, headless-detection evasion beyond what
  the transports below already do.
- Multi-region fan-out. One configured region per call.

## Anti-goals

- Returning stale data without marking it stale.
- Silently falling back to a lower-fidelity source without saying so.
- Retrying against a block until the IP is burnt.
- Taking more than ~2s per result without the caller asking for it.

## Constraints (verified live on 2026-12-01 from a Canadian residential IP)

**Search** is server-rendered. `GET https://www.aliexpress.com/w/wholesale-<slug>.html`
returns ~830 KB of HTML whose product list lives in
`window._dida_config_._init_data_.data.root.fields.mods.itemList.content`
(a JSON array of 60 cards), with pagination and total in
`.data.root.fields.pageInfo`. The script tag is `{ data: ... }` — not valid
JSON, so the value after `data:` is decoded with `raw_decode`.

Plain HTTP works when the client presents a Chrome TLS fingerprint
(`curl_cffi`, `impersonate="chrome"`); an honest `curl` gets Alibaba's
`_____tmd_____/punish` page instead.

Working query parameters, each confirmed by fetching and reading the result
list: `page` (1-based), `SortType=price_asc|price_desc|total_tranpro_desc`,
`minPrice`, `maxPrice`. Region and currency come from the `aep_usuc_f` cookie
(`site=glo&c_tp=CAD&region=CA&b_locale=en_US`).

Card fields in use: `productId`, `title.displayTitle`, `image.imgUrl` (scheme
relative), `prices.salePrice.{minPrice,currencyCode,discount}`,
`prices.originalPrice.minPrice`, `evaluation.starRating`, `trade.tradeDesc`
("3,000+ sold"), `trace.utLogMap.real_trade_count`, `productType`
(`"natural"` for organic; anything else is an ad). Some cards in a page carry no
`prices` object at all and must be skipped.

**Product detail** is client-rendered and gated. `/item/<id>.html` is a shell;
the record comes from `mtop.aliexpress.pdp.pc.query` on `acs.aliexpress.com`.
That endpoint refuses plain HTTP with `FAIL_SYS_USER_VALIDATE` even when
correctly signed (`md5(token & t & appKey & data)` from the `_m_h5_tk` cookie),
from residential and datacenter IPs alike — it wants JavaScript executed. A
headless Chromium that is not logged in gets `SUCCESS` from the same endpoint on
the same IP. Therefore detail is fetched by loading the page in a headless
browser and reading the response the page makes for itself: the first call
returns `FAIL_SYS_TOKEN_EMPTY` (151 bytes), the second returns ~74 KB of JSONP.
Both are captured by URL match on `pdp.pc.query`; the last one wins.

Detail modules in use: `PRODUCT_TITLE.text`, `PRICE.skuIdStrPriceInfoMap`
(per-SKU `salePriceString` + `originalPrice.value`),
`PRICE.targetSkuPriceInfo`, `SKU.skuPaths[]` (`skuIdStr`, `skuStock`,
`salable`, `skuAttr`) with `SKU.skuProperties[]` for option names,
`QUANTITY_PC.totalAvailableInventory`, `SHIPPING.deliveryLayoutInfo[].bizData`
(`displayAmount`, `shipFrom`, `shipToCode`, `displayEtaMinDate`,
`displayEtaMaxDate`, `deliveryDayMin/Max`, `deliveryOptionCode`),
`SHOP_CARD_PC` (`storeName`, `sellerInfo.countryCompleteName`,
`sellerPositiveRate`, `benefitInfoList` for sold-in-180-days and store rating),
`PC_RATING` (`rating`, `totalValidNum` reviews, `otherText` sold),
`HEADER_IMAGE_PC.imagePathList[]`, `PRODUCT_PROP_PC.showedProps[]` for specs,
`GLOBAL_DATA.globalData.categoryPath`.

## Environment constraints

NixOS. `patchright`'s `greenlet` wheel needs `libstdc++.so.6` from an FHS path
that NixOS does not have; preloading a store `libstdc++.so.6` with
`ctypes.CDLL(..., RTLD_GLOBAL)` before importing `patchright` fixes it (verified).
A system Chromium from the Nix profile (151.0.7922.108) launches under
patchright when passed as `executable_path` (verified), so no browser download
is needed; the CLI globs the usual profile paths and falls back to `PATH`.

## Approaches considered

1. **RAE-generated client.** Run `reverse-api-engineer` against AliExpress and
   keep whatever `api_client.py` it produces. Rejected as the primary path: it
   captures a snapshot of requests that detail the browser made, and the pdp
   call is refused over plain HTTP, so the generated client ships dead on
   arrival unless it re-implements the browser. Reclassified: RAE is a fallback
   discovery tool if live capture ever contradicts this document.
2. **Thin hand-written client, discovered with the browser we keep.** Chosen.
   Two transports, each minimal, each replaceable without touching the other.
3. **Local HTTP service + OpenAPI.** Rejected: no network boundary is needed,
   and a daemon is more moving parts for an agent to get wrong.

Interface, also decided: **CLI with `--json`** over MCP or HTTP, since the
harness already runs shell commands and a CLI is debuggable by hand. MCP was
deemed a good later addition over the same functions; it is a non-goal here.

## Design

Package `aliexpress_api`, Python 3.11+, managed with `uv`, installed as the
`ae` console script. Dependencies: `curl_cffi` and `patchright`; tests need
`pytest`.

```
ae search "<query>" [--page N] [--limit N] [--sort price_asc|price_desc|orders]
                    [--min-price X] [--max-price X] [--with-detail N] [--no-cache] --json
ae product "<id|url>" [--no-cache] --json
```

Search is one HTTP request per page; `--limit` beyond 60 pages through the
needed number of pages and stops. `--with-detail N` enriches the first N
results with detail records, reusing one browser for the whole run; a single
unreadable product yields `"detail": null` plus `detail_error` rather than
discarding the whole search document. Shipping cost currency comes from the
response's `displayCurrency`, the one the amount is actually shown in. `--sort
orders` maps to `SortType=total_tranpro_desc`.

Config resolution, lowest to highest precedence: built-in defaults
(`CA`, `CAD`, `en_US`), `~/.config/aliexpress-api/config.json`, environment,
CLI flags. Cache under `~/.cache/aliexpress-api/`: search 15 minutes by
(query, page, sort, price bounds, region, currency), product 6 hours by
(product id, region, currency). `--no-cache` neither reads nor writes. `cached`
is true only when every page came from cache; `age_seconds` is the age of the
oldest cached page even when other pages were fetched fresh.

Output shapes:

```json
{"query":"usb-c hub","page":1,"page_size":60,"total":12668,"cached":false,
 "age_seconds":0,"items":[{"id":"...","title":"...",
 "url":"https://www.aliexpress.com/item/....html",
 "price":{"sale":59.95,"original":150.25,"currency":"CAD","discount_percent":60},
 "rating":4.9,"sold":"3,000+ sold","sold_count":3000,"sponsored":false,
 "image":"https://..."}]}
```

```json
{"id":"...","title":"...","url":"...","images":["..."],
 "price":{"sale":13.85,"original":21.21,"currency":"CAD","min":13.85,"max":15.14},
 "skus":[{"id":"...","name":"16A","price":15.14,"original_price":22.5,
          "currency":"CAD","stock":9985,"salable":true}],
 "stock_total":49917,
 "shipping":[{"method":"CAINIAO_FULFILLMENT_STD","ship_from":"China","ship_to":"CA",
              "cost":2.91,"currency":"CAD","eta_min":"Dec. 09","eta_max":"Dec. 15",
              "days_min":9,"days_max":15}],
 "store":{"name":"TOMZN Official Store","id":300086,"seller_id":200422816,
          "country":"China","positive_rate":98.9,"sold_180d":"100,000+","rating":4.9},
 "rating":4.7,"reviews":80,"sold":"471 sold","category_path":"13/5/141914",
 "specs":{"Brand Name":"TOMZN"},
 "cached":false,"age_seconds":0}
```

Errors print a JSON object on stdout and choose the exit code:
`{"error":{"kind":"blocked|not_found|parse|network|usage","message":"...","hint":"..."}}`
with `2` blocked, `3` not_found, `4` parse, `5` network, `64` usage.

**Politeness:** one request at a time, 400 ms between page fetches, a single
retry through the browser transport when search hits a punish page, and no
retry at all beyond that.

## What's left to the builder

Sort-key naming and every field-extraction path, the exact regexes, cache file
naming, log/noise policy, and the README. Any change to the field paths above
is a change to this document, because those paths are the contract with
AliExpress's current markup.
