# TraderScore design

Status: build specification, version 1.2. It describes the system as it is now; what changed and why is in section 11. The builder follows this literally. Where a rule here conflicts with taste, the rule wins. Scoring constants live in one file (`config.py`) so they can be changed later.

TraderScore ranks large listed companies worldwide with one model score built from fundamentals and price momentum, publishes a daily top 10, and lets the owner open simulated £500 positions. No real money, no broker, no advice. In all user-visible text use "model score" and "screen result"; never use "buy", "sell", "recommend" (any form), "tip" or "pick".

The repository is public. **GitHub does the scoring and nothing else.** What the owner tracks is never written to the repository: the paper portfolio lives in the browser's storage on the owner's phone, the accounting runs in the page, and the only copy that leaves the phone is an optional backup to a private repository of the owner's.

## 0. Architecture and the decisions that shape it

```
Wikipedia ─► universe ─┐
Yahoo FX  ─► fx ───────┤                                  public
Yahoo prices ──────────┼─► pure logic ─► docs/data/*.json ─────────► phone (static page)
Yahoo info ─► cache ───┘      (scores, closes, rates, splits)            │
                                                                         ▼
                                              localStorage: the paper portfolio (private)
                                                                         │ optional, owner's token
                                                                         ▼
                                              api.github.com ─► the owner's PRIVATE backup repo
```

| Decision | Reason |
|---|---|
| The paper portfolio is stored only in the browser (`localStorage`) and all its accounting runs in the page. The repository holds nothing about what is tracked. | The repository is public and the owner does not want the portfolio visible. It also makes Track instant: no issue, no workflow, no waiting. |
| The daily job publishes, for every priced company, the latest completed close, its currency, the date, the name, a `stale`/`suspect` flag, the pound rates and two years of split events (`quotes.json`). | The page must value any position without contacting Yahoo (which a browser cannot do reliably, and which the content policy forbids). The checks stay on the server; the page applies their published results. |
| Backup is a file export/import plus an optional write to a **private** repo through the GitHub contents API, from the browser, with a fine-grained token that the owner creates and that is limited to that one repo. | A cleared browser or a new phone must not lose the portfolio, and no server of ours may hold it. The token never passes through the public repository or its workflows. |
| The page refuses to save a token whose target repo is not private, and checks again before every write. | The whole point is that the portfolio is not public. |
| A Content-Security-Policy limits connections to the page's own origin, `raw.githubusercontent.com` and `api.github.com`; no third-party scripts; no service worker. | The token sits in the page's storage, so nothing else may run there or be reachable from there. No service worker means no cached copy that could show old scores as new. |
| The front end reads JSON from `raw.githubusercontent.com` first, then falls back to the copy on Pages. | GitHub documents that commits pushed with `GITHUB_TOKEN` do **not** trigger a branch-based Pages build. Without this, the page would never show new data. |
| The daily workflow also requests a Pages build through the REST API, in a job of its own that holds only `pages: write` and runs no project code. | Keeps the fallback copy fresh, once a day (Pages has a soft limit of 10 builds an hour), without giving the job that runs third-party packages anything beyond `contents: write`. |
| Prices are fetched before fundamentals. | If Yahoo starts refusing requests, a complete ranking can still be published from cached fundamentals. |
| Ratios are calculated from raw totals, never taken from `trailingPE`, `trailingEps` or `enterpriseToEbitda`. | Those mix pence/pounds and reporting/trading currencies unpredictably. |
| One company's data can never stop a score run. Cached records are type-checked on load, every divisor is checked first, and an unexpected exception for one company leaves that company unscored (`data_error`). | The fundamentals cache is committed before scoring, so a record that crashed the run would crash it again every day until its weekly refresh. |
| Nothing stored on the phone, imported from a file or restored from a backup is trusted: it is validated field by field before use, and a document that fails is neither used nor overwritten. | Storage can be damaged, a file can be edited, and a backup repo could be written by someone else. |

Python 3.12. Runtime dependencies, pinned in `requirements.txt`: `yfinance==1.9.0`, `pandas` (pin the exact version the builder tests with), `requests`, `beautifulsoup4`, `lxml`. Dev: `pytest`. Nothing else. The front end has no dependencies and no build step.

## 1. Repository layout

```
DESIGN.md                       this file
README.md                       what it is, setup steps (section 9), limitations, disclaimer
requirements.txt                pinned runtime dependencies
requirements-dev.txt            -r requirements.txt plus pytest
pyproject.toml                  pytest config only (pythonpath=".", testpaths="tests")
.gitignore                      __pycache__, .pytest_cache, .venv
.gitattributes                  data/*.json and docs/data/** marked linguist-generated
.github/workflows/daily.yml     scheduled scoring, then a request for a Pages build
.github/workflows/tests.yml     pytest and node tests on code pushes
scripts/commit_push.sh          commit named paths with pull-rebase-push retry
traderscore/__init__.py         MODEL_VERSION = "1.0"
traderscore/__main__.py         command line entry point
traderscore/config.py           every constant: weights, bounds, limits, exchange table
traderscore/tickers.py          PURE exchange symbol -> Yahoo symbol
traderscore/parsers.py          PURE HTML text -> constituent lists
traderscore/universe.py         PURE merge, validation, fallback
traderscore/markets.py          PURE completed-bar and currency-unit rules
traderscore/fx.py               PURE conversion to GBP
traderscore/fundamentals.py     PURE info normalisation, refresh queue
traderscore/metrics.py          PURE per-company metrics and momentum
traderscore/scoring.py          PURE filters, percentiles, pillars, ranking
traderscore/rolling.py          PURE movement against stored history
traderscore/quotes.py           PURE the prices file for the page (closes, flags, rates, splits)
traderscore/store.py            local JSON read/write (atomic)
traderscore/net_wiki.py         NETWORK Wikipedia
traderscore/net_yahoo.py        NETWORK the only module that imports yfinance
traderscore/pipeline.py         orchestration; network clients are injected
data/universe.json              cached constituents (fallback)
data/fundamentals.json          cached fundamentals, one ticker per line
data/fx.json                    last good FX rates
docs/index.html                 page shell
docs/style.css                  styles
docs/app.js                     DOM, fetching and localStorage (ES module)
docs/logic.js                   PURE formatting, chart, loading and routing helpers, and the whole
                                paper-portfolio accounting and validation (ES module; no DOM, no
                                fetch, no storage, no clock)
docs/backup.js                  GitHub contents API for the private backup; `fetch` is passed in
docs/fonts/                     self-hosted woff2 files plus OFL.txt
docs/icon.svg                   icon (vector)
docs/icon-192.png, icon-512.png, icon-maskable-512.png   home-screen icons
docs/manifest.webmanifest       "Add to Home screen" support; no service worker
docs/.nojekyll                  serve files as they are
docs/data/latest.json           top 10 and movement (overwritten)
docs/data/scores.json           all scored companies, compact (overwritten)
docs/data/quotes.json           latest close, currency, date, name and flag of every priced company;
                                pound rates; split events for two years (overwritten)
docs/data/status.json           coverage and run health (overwritten)
docs/data/history/YYYY-MM-DD.json  top 50 of that day (one small new file per run day)
tests/                          see section 8 (`tests/js/` holds the JavaScript tests)
tests/fixtures/                 small hand-made HTML and JSON samples
```

Commit no fake data files, and embed no sample market data in the source under `docs/` or `traderscore/`. The front end must handle missing files (404) as "before the first run". `data/` and `docs/data/` are created by the first run and may only ever hold the files listed above; a test checks the file names, so it stays meaningful after real data has been committed. In particular no file about a portfolio may appear there.

Rule: a PURE module must not import `requests`, `yfinance` or any `net_*` module, and must not call `datetime.now()`. The time is always passed in as a timezone-aware UTC `now`. A test enforces this.

## 2. Python package

Types are plain dataclasses or dicts; use type hints. Percentages are stored as fractions (0.153), pillar and total scores as 0-100. "Missing" always means `None`; `NaN`, infinity, strings such as "Infinity", and booleans are converted to `None` on entry by `num(x) -> float | None` in `metrics.py`. The same conversion is applied to every record read back from the committed cache (`fundamentals.sanitise`, section 2.7), because that file can be damaged or edited by hand.

### 2.1 config.py

- `MIN_MCAP_GBP = 1e9`, `MAX_MCAP_GBP = 15e12`, `MAX_NET_DEBT_EBITDA = 3.0`
- `W_QUALITY, W_VALUE, W_MOMENTUM = .40, .35, .25`
- `MIN_SECTOR_GROUP = 20`, `NEUTRAL = 50.0`
- `PROVISIONAL_BELOW = 0.80`, `MIN_PRICE_COVERAGE = 0.70`, `MIN_SCORED_TO_PUBLISH = 30`
- `FUND_REFRESH_DAYS = 7`, `EXCLUDED_REFRESH_DAYS = 60`, `FUND_MAX_AGE_DAYS = 45`
- `REFRESH_CAP_NORMAL = 400`, `REFRESH_CAP_BOOTSTRAP = 900`, `REFRESH_TIME_BUDGET_S = 4200`
- `HISTORY_TOP_N = 50`
- `PRICE_LOOKBACK_DAYS = 760`: daily bars are downloaded this far back. Scoring needs 13 months; the rest lets `quotes.json` list split events for a little over two years. `MAX_PRICE_AGE_DAYS = 10`, `GLITCH_RATIO = 3.0`
- `FX_GAP_MIN_COMPANIES = 20`, `FX_GAP_MIN_SHARE = 0.02` (section 2.14, step 5)
- `INDEX_NAMES`: index key -> the name used in status messages
- `EXCHANGES`: suffix -> (IANA timezone, local close time):

| Suffix | Timezone | Close | Suffix | Timezone | Close |
|---|---|---|---|---|---|
| (none) | America/New_York | 16:00 | .ST | Europe/Stockholm | 17:30 |
| .L | Europe/London | 16:35 | .CO | Europe/Copenhagen | 17:00 |
| .IR | Europe/Dublin | 16:30 | .HE | Europe/Helsinki | 18:30 |
| .PA | Europe/Paris | 17:35 | .OL | Europe/Oslo | 16:30 |
| .AS | Europe/Amsterdam | 17:35 | .WA | Europe/Warsaw | 17:05 |
| .BR | Europe/Brussels | 17:35 | .VI | Europe/Vienna | 17:35 |
| .LS | Europe/Lisbon | 16:35 | .AT | Europe/Athens | 17:20 |
| .MI | Europe/Rome | 17:35 | .T | Asia/Tokyo | 15:30 |
| .MC | Europe/Madrid | 17:35 | .HK | Asia/Hong_Kong | 16:10 |
| .DE | Europe/Berlin | 17:35 | .SI | Asia/Singapore | 17:16 |
| .SW | Europe/Zurich | 17:30 | .AX | Australia/Sydney | 16:12 |

### 2.2 tickers.py

`TICKER_RE = ^[A-Z0-9][A-Z0-9-]{0,11}(\.(L|IR|PA|AS|BR|LS|MI|MC|DE|SW|ST|CO|HE|OL|WA|VI|AT|T|HK|SI|AX))?$` (use `re.fullmatch`).

`clean_symbol(raw) -> str`: Unicode NFKC, remove footnote markers such as `[a]`, trim, uppercase; strip trailing dots (`AV.` -> `AV`, `RR.` -> `RR`); collapse whitespace; replace each remaining space, `.` or `/` with `-` (`BT.A` -> `BT-A`, `NOVO B` -> `NOVO-B`).

`to_yahoo(raw, exchange) -> str | None`: cleaned symbol plus suffix. Hong Kong: drop a leading `SEHK:`, digits only, zero-pad to 4. Singapore: drop `SGX:`. Return `None` if the result fails `TICKER_RE`; the caller logs it and counts it.

`stoxx_suffix(main_listing, country) -> str | None`. The table's "Main listing" says just **"Euronext"** for six countries, so country is needed:

| Main listing | Suffix |
|---|---|
| London Stock Exchange | .L |
| Borsa Italiana | .MI |
| Nasdaq Stockholm / Copenhagen / Helsinki | .ST / .CO / .HE |
| SIX Swiss Exchange | .SW |
| Bolsa de Madrid | .MC |
| Frankfurt Stock Exchange (also "Xetra") | .DE |
| Wiener Börse | .VI |
| Warsaw Stock Exchange | .WA |
| Euronext Athens (also "Athens Stock Exchange") | .AT |
| Euronext + France / Netherlands / Belgium / Portugal / Ireland / Norway | .PA / .AS / .BR / .LS / .IR / .OL |

Also accept "Euronext Paris/Amsterdam/Brussels/Lisbon/Dublin" and "Oslo Børs" if Wikipedia becomes more specific. Compare case-insensitively. Test "Euronext Athens" before plain "Euronext". Unknown pair -> `None`, logged.

`OVERRIDES: dict[str, str]`: starts empty; applied last to fix individual symbols Yahoo names differently.

### 2.3 parsers.py

Each takes HTML text and returns `list[Constituent]` with `ticker, name, region, index, wiki_sector`. Use BeautifulSoup with `lxml`. `find_table(soup, required_headers)` returns the first table whose normalised headers (lowercase, footnotes removed) include, by prefix match, all required ones; never use a fixed table position.

| Function | Rule | Accepted count |
|---|---|---|
| `parse_sp500` | headers symbol, security, gics sector | 480-520 |
| `parse_ftse100` | company, ticker, ftse industry | 95-105 |
| `parse_ftse250` | company, ticker, ftse industry | 235-260 |
| `parse_stoxx600` | company, ticker, main listing, country, supersector | 560-620 |
| `parse_nikkei` | every `<li>` whose text contains exactly one `TYO:\s*([0-9][0-9A-Z]{3})\b`; name is the text before the first `(`; normalise non-breaking spaces first | 215-235 |
| `parse_hsi` | ticker, name, sub-index | 60-110 |
| `parse_sti` | stock symbol, company | 28-32 |
| `parse_asx200` | code, company, sector | 180-210 |

Parsers only parse. The count check is in `universe.py`, so small fixtures work.

### 2.4 universe.py

`merge_universe(scraped: dict[index, list | Exception], cached: dict, now) -> Universe`

1. An index is accepted if its count is in range; otherwise use the cached list for that index and record it as `cached` with its date. No cache: record `missing` and continue.
2. De-duplicate by Yahoo ticker. Keep all index names; first region wins in the order UK, US, Europe, Asia-Pacific.
3. `pre_excluded = True` when `wiki_sector`, lowercased, contains any of: `bank`, `insurance`, `financial`, `real estate`, `investment`, `closed end`, `asset manage`, `private equity`; or a UK name contains `investment trust`. This saves hundreds of Yahoo calls.

`data/universe.json`: `{"indices": {"sp500": {"fetched": "2026-12-31", "members": [...]}, ...}}`. Scrape on every score run (8 requests). Rewrite only when members change.

### 2.5 markets.py

- `split_unit(ccy) -> (major, divisor)`: `GBp`, `GBX` -> `("GBP", 100)`; `ZAc` -> `("ZAR", 100)`; `ILA` -> `("ILS", 100)`; otherwise `(ccy, 1)`. This is case-sensitive: `GBp` is pence, `GBP` is pounds. The table (`MINOR_UNITS`) is published in `quotes.json` so that the page does not keep a copy of its own.
- `drop_incomplete(series, ticker, now)`: remove the final bar unless `now` is at least 45 minutes after that bar date's local close. **Needed because at 05:40 UTC Tokyo, Hong Kong, Singapore and Sydney are open or just closing**, and because the workflow can be run by hand in market hours. Also drop bars dated in the future.
- `on_or_before(series, date, max_gap_days=10) -> (date, value) | None`.

### 2.6 fx.py

Yahoo pair used is **`GBPxxx=X`, inverted**. Reason: `JPYGBP=X` is about 0.005 and loses precision when rounded. `Rates` holds `{"USD": gbp_per_unit, ...}` with `"GBP": 1.0` and a date.

- `build_rates(quotes: {ccy: (units_per_gbp, date)}, cached, now)`: reject non-positive or missing quotes, and quotes more than 25% away from the cached value when the cached value is under 30 days old. A rejected currency uses its cached rate if at most 7 days old, otherwise it is absent.
- `to_gbp(amount, ccy, rates) -> float | None`: applies `split_unit` first. For **prices**. Unknown currency -> `None`.
- `major_to_gbp(amount, ccy, rates)`: no pence division. For **market cap and statement totals**, which Yahoo gives in whole units even when `currency` is `GBp`.

Currencies fetched: USD EUR CHF SEK DKK NOK PLN CZK JPY HKD CNY SGD AUD NZD CAD ILS ZAR INR KRW TWD, plus any other trading or financial currency in the cache.

### 2.7 fundamentals.py

`normalise_info(ticker, info, now) -> FundRecord`. Cached fields, short keys:

| Key | yfinance `info` field | If missing |
|---|---|---|
| `name` | `longName`, then `shortName`, then the Wikipedia name | ticker |
| `country` | `country` | `None`, shown blank |
| `qt` | `quoteType` | treat as not scoreable |
| `sector`, `industry` | `sector`, `industry` | no sector -> unscored `no_sector` |
| `ccy` | `currency` | unscored `no_currency` |
| `fccy` | `financialCurrency` | unscored `no_currency` (never guess) |
| `mcap` | `marketCap` | unscored `no_market_cap`; the same if it is zero, negative or not finite |
| `shares` | `sharesOutstanding` | skip the unit check |
| `px` | `currentPrice`, then `regularMarketPrice` | skip the unit check |
| `px_date` | `regularMarketTime` as a date in the exchange timezone | day before fetch |
| `rev` | `totalRevenue` | skip the EBITDA/revenue check |
| `ebitda` | `ebitda` | unscored `no_ebitda` |
| `fcf` | `freeCashflow` | unscored `no_fcf` |
| `ni` | `netIncomeToCommon` | earnings yield and cash conversion missing |
| `debt` | `totalDebt` | unscored `no_debt_figure` (absence is not proof of zero) |
| `cash` | `totalCash` | treat as 0 (conservative) |
| `roe`, `roa`, `opm` | `returnOnEquity`, `returnOnAssets`, `operatingMargins` | that metric is missing |
| `at` | fetch date | |
| `fail`, `fail_at` | consecutive failures and last failure date | |

An `info` with neither `quoteType` nor `marketCap` counts as a failed fetch: keep the old record's data, increment `fail`. `trailingPE` and `trailingEps` are deliberately unused.

`sanitise(rec) -> dict | None`: applied to every cached record when the cache is loaded. Text fields that are not text become `None`, numeric fields go through `num`, unreadable dates become `None`, `fail` becomes a non-negative integer, and anything that is not a record is dropped (and so fetched again). A sound record is returned unchanged. After this the screen reports a damaged field with the ordinary missing-field reason.

`refresh_queue(universe, cache, now, cap) -> list[ticker]`. Skip pre-excluded tickers. Order: (1) never fetched, ordered by SHA-256 of the ticker so every region and sector fills evenly; (2) due records, oldest first. Due means age >= 7 days, or >= 60 days if Yahoo has already identified it as financial/real estate/non-equity. A failed ticker waits 1 day; after 3 consecutive failures, 14 days. Truncate to `cap`: 900 while fundamentals coverage is under 80%, else 400. With about 1,250 non-excluded tickers and 5 runs a week, weekly refresh needs about 250 a run, so 400 leaves room to catch up.

### 2.8 metrics.py

`current_mcap_gbp(rec, closes, rates)`: `mcap × close_latest / close(on or before px_date)`, converted with `major_to_gbp(..., split_unit(ccy).major)`. Both closes come from the **same** split-adjusted download, so splits cancel. If the factor is outside 0.2-5, return `None` (`price_jump`). This keeps value ratios daily although fundamentals are weekly.

A market cap that is missing, zero, negative or not finite is `no_market_cap`, here as well as in the screen, so it can never be a divisor.

Unit check: `implied = shares × px / divisor`. If `mcap / implied` is over 50 or under 0.02 -> unscored `unit_mismatch`.

**No figure may raise.** Bars whose price is not a finite number above zero are dropped before any use. Every division has a divisor already checked to be finite and above zero (`ni` for cash conversion, market cap for the yields, EV for `ebitda_ev`, the base close for the roll-forward and momentum) or not zero (`ebitda` for net debt). A rate that is missing, zero or not finite is `no_fx`. A metric that comes out as NaN or infinite counts as out of range. `evaluate` therefore returns a reason or finite numbers for any input, and a parametrised test feeds every field zero, negatives, `None`, NaN, infinities, strings, booleans, lists and dicts.

All statement totals below are first converted with `major_to_gbp(x, fccy, rates)`.

| Metric | Formula | Valid range; outside it the metric is missing |
|---|---|---|
| `roe` | as given | -1.0 to 2.0 |
| `roa` | as given | -0.5 to 0.6 |
| `op_margin` | as given | -1.0 to 0.9 |
| `cash_conv` | `fcf / ni`, only if `ni > 0` | 0 to 5; then capped at 2.0 |
| `fcf_yield` | `fcf / mcap` | up to 0.35 |
| `earn_yield` | `ni / mcap` | -1.0 to 0.35 |
| `ebitda_ev` | `ebitda / (mcap + debt - cash)`, only if EV > 0 | up to 0.60 |
| `net_debt_ebitda` | `(debt - cash) / ebitda` | filter only |
| `mom_12_1` | `A(t-1m) / A(t-12m) - 1` | -0.95 to 10 |
| `mom_6` | `A(t) / A(t-6m) - 1` | -0.95 to 10 |

One-off rules, applied before ranking:
- `ni > ebitda` -> the company is **unscored with the reason `one_off_income`**. Profit above EBITDA usually means a disposal gain; earnings feed both the quality and the value pillar, so the numbers cannot be trusted enough to rank. (Version 1 blanked four metrics and flagged the company, but that always left too little data, so the company ended as `insufficient_data` and the explanation never reached the reader.)
- `fcf > 1.5 × ebitda` -> flag `one_off_cash`; set `fcf_yield` and `cash_conv` to missing. Such a company can still be scored, with one neutral component in each pillar.

`momentum(adj_close, now)`: `A` is Yahoo `Adj Close` (dividends and splits included), completed bars only, `t` is the last bar; subtract calendar months and use `on_or_before`. If any one-day ratio in the last 13 months is above 3 or below 1/3, both values are missing and the company is **unscored with the reason `price_glitch`** (momentum requires both values, so it could never be scored anyway; the explicit reason says why). If the last bar is over 10 days before `now` -> unscored `stale_price`.

### 2.9 scoring.py

**Step 1, exclusions and filters.** `screen(...) -> reason | None`; first failure wins, in this order:

1. `excluded_financial`: pre-excluded; or Yahoo sector `Financial Services` or `Real Estate`; or industry starting `REIT`, `Asset Management`, `Banks`, `Insurance` or `Shell Companies`. (This also removes payment companies and exchanges; that is intended.)
2. `not_equity`: `quoteType` is not `EQUITY`.
3. `no_fundamentals`, or `old_fundamentals` when older than 45 days.
4. Missing-field reasons from 2.7 (a market cap of zero or less is `no_market_cap`; a text field that is not text is missing); `no_fx` if a needed rate is absent.
5. `stale_price`, `price_jump`, `unit_mismatch`, `price_glitch`.
6. `suspect_data`: market cap above £15tn; or `ebitda > rev` when `rev` is known; or three or more metrics that were present but out of range.
7. Hard filters: `small_cap` (< £1bn); `negative_ebitda` (<= 0); `negative_fcf` (<= 0); `high_debt` (net debt/EBITDA >= 3.0; net cash passes).
8. `one_off_income`: net income above EBITDA (section 2.8). It comes after the hard filters, so a company that fails one of those reports the plainer reason.
9. `insufficient_data`: see step 3.

`data_error` is not a step: it is the reason given to a company for which the code raised an unexpected exception, either while its metrics were computed (the pipeline catches it) or inside `screen` (`rank_all` catches it). The exception is logged with the ticker, the company is counted under `unscored.data_error` in `status.json`, and the run carries on. It is treated like any other unscored reason and is shown in "Data coverage".

**Step 2, percentiles.** Performed only among companies that passed every filter and the minimum-data rule. For each metric and Yahoo sector, use the sector if at least 20 of its companies have a value for that metric, otherwise all passing companies. With `n` values:
`pct = 100 × (count_lower + 0.5 × (count_equal - 1)) / (n - 1)`; if `n == 1`, 50. Higher is better for every ranked metric. `count_equal` includes the company itself. A missing metric is not in `n`.

**Step 3, components, pillars and minimum data.**
- Quality has three equal components: returns (mean of available `roe` and `roa` percentiles), `op_margin`, `cash_conv`. Need at least 2.
- Value has three equal components: `fcf_yield`, `earn_yield`, `ebitda_ev`. Need at least 2.
- Momentum: mean of `mom_12_1` and `mom_6`. Both required, so companies listed for under 12 months are unscored.
- One permitted missing component scores a **neutral 50**, not "ignore and average the rest", so missing data can never help. Add flag `missing:<component>`.

**Step 4.** `score = .40Q + .35V + .25M`, kept unrounded for ordering and rounded to 1 decimal for output.

**Step 5, one line per company.** Same company, two listings (GOOG/GOOGL, a UK and an Australian line): group by normalised name (lowercase; remove punctuation; remove trailing words `plc inc corp corporation company co ltd limited ag sa se nv spa ab asa oyj as holdings group`; remove `class a/b/c`) **and** the same Yahoo sector. Keep the line with fewest `missing:` flags, then region order UK, US, Europe, Asia-Pacific, then ticker alphabetically. Do this **before** step 2 so duplicates do not distort percentiles. Dropped lines get the reason `duplicate_listing`.

**Step 6, order.** Score descending, then market cap descending, then ticker ascending. Rank 1..n without ties.

### 2.10 rolling.py: see section 4.

### 2.11 quotes.py

PURE. `build(names, currencies, frames, rates, now, start) -> dict`, the content of `docs/data/quotes.json` (schema in section 3). `names` is `{ticker: name}` for the whole universe; `currencies` is `{ticker: quote currency}` from the fundamentals cache (`ccy`, exactly as Yahoo states it, so `GBp` for London).

For each ticker, in alphabetical order:
- `completed_closes(frame, ticker, now)`: bars with a finite price above zero, then `drop_incomplete` (section 2.5). The published close is the last of these, **never a live partial bar**.
- A company is listed only if it has at least one completed close **and** a stated currency. The currency is never guessed.
- `price_flag(closes, now)`:
  - `"stale"` if the last completed close is more than 10 days before `now` (`MAX_PRICE_AGE_DAYS`);
  - otherwise `"suspect"` if that close is more than 3 times, or less than one third of, the completed close before it in the same download (Yahoo has already restated both for splits). **Exactly 3 times is allowed.** With no earlier close there is nothing to compare and the price is accepted;
  - otherwise `""`.
- `split_events(frame, start)`: `[date, ratio]` for every split dated on or after `start` (the first day of the download window) with a finite ratio above zero other than 1. A ratio of 2 is a 2-for-1 split. They are published even for a company that has no usable price.

The close is rounded to 6 decimals. Rates are those built for this run (section 2.6), each with its own date; GBP is left out. Because the flag compares consecutive closes, a real threefold move is flagged for one day and accepted the next, when it has become the previous close.

### 2.12 store.py

`load(path, default)`: missing file -> default; corrupt JSON -> warn and use the default (every file is a cache or is written again by the next run). `save(path, obj)`: `allow_nan=False`, UTF-8, sorted keys, temporary file then `os.replace`. `save_lines` writes `data/fundamentals.json` as valid JSON with one ticker per line, so daily diffs stay small.

### 2.13 Network modules

`net_wiki.fetch(index) -> str`: `requests.get`, timeout 20 s, 3 tries with 2/5 s waits. User-Agent `TraderScore/1.0 (personal research project; python-requests)`. No personal details.

`net_yahoo.YahooClient`, with `sleep` and `clock` injectable:
- `fetch_prices(tickers, start) -> {ticker: PriceFrame}`: `yf.download(batch, start=..., interval="1d", auto_adjust=False, actions=True, group_by="ticker", threads=4, progress=False)`, batches of 50, 2 s pause, start = `now - 760 days` (`PRICE_LOOKBACK_DAYS`). Drop NaN rows per ticker (each market has different holidays). `PriceFrame` holds `close`, `adj_close`, `splits`. Retry the missing tickers once, in batches of 25, after 30 s.
- `fetch_info(ticker) -> dict`: `yf.Ticker(t).info`, sequential, 1.0 s plus 0-0.5 s random pause. Up to 3 consecutive **general** errors are per-ticker failures; 15 consecutive failures of any kind stop the refresh.
- `YFRateLimitError`: wait 60 s, 180 s, then 420 s, retrying the same ticker. If still refused, raise `RateLimited`; the pipeline stops that phase and carries on with what it has.
- `fetch_fx(currencies)`: `GBPxxx=X` through `fetch_prices`, last bar dated before today (UTC).
- Set `YfConfig.network.retries = 2`.

### 2.14 pipeline.py and the command line

`python -m traderscore score [--max-refresh N]`
1. Load caches; pass every fundamentals record through `sanitise`. Scrape and merge the universe.
2. FX. If no usable rates at all: write status with `ok: false`, exit 0.
3. Prices for every ticker not pre-excluded or known (from cache) to be excluded. In the same download, prices only (for `quotes.json`) for the remaining universe members whose quote currency is in the cache, that is, companies Yahoo has identified as financial or not an ordinary share. These extra tickers play no part in scoring, in `with_prices` or in the price coverage figure. Companies left out by their Wikipedia sector are never asked about, so their currency is unknown and they are not priced.
4. Refresh fundamentals until the queue, cap, 70-minute budget or rate limit ends it. Save the cache every 100 tickers.
5. Metrics, screen, score, rolling. Each company's metrics are computed inside a `try`: an unexpected exception is logged, the company is unscored `data_error`, and the loop continues.
   **Provisional runs.** A run is provisional if any of these holds; a provisional run is published but is never used for movement (section 4), and its history file says `provisional: true`:
   - fundamentals coverage is under 80% (section 3);
   - **an index is `missing`** (its page could not be used and there is no saved list), so part of the universe is absent;
   - **a currency with no rate is needed by many companies.** After the refresh, count for each currency without a rate the companies that depend on it, through their quote currency or their financial-statement currency (companies never scored, that is financials and non-equities, do not count). If any currency accounts for at least 20 companies or at least 2% of the universe, the run is provisional. Smaller gaps stay as per-company `no_fx`.

   For the last two, `status.message` says so in plain words, naming each missing index and each currency with the number of companies affected, and ends "These results are provisional." `ok` stays `true` because results were published. Low coverage alone leaves `message` null (the page already explains it from the coverage figure).
6. **Publish guard**: publish `latest.json`, `scores.json` and the history file only if price coverage >= 70% and at least 30 companies are scored. Otherwise leave the previous files untouched, and set `ok: false` with a plain message (to which any missing-index or missing-rate sentence is added). `quotes.json` depends on prices alone: it is written whenever price coverage is >= 70%, even if too few companies were scored, and is left untouched otherwise. It is always written whole; nothing is carried over from the previous file.
7. Always write `status.json` and caches.

`score` is the only command. Partial data is success (exit 0). Only programming errors or failed saves exit non-zero.

## 3. JSON schemas

All files have `"schema": 1`. Dates are `YYYY-MM-DD`; timestamps are UTC ending in `Z`. Unknown is `null`. Examples are illustrative.

### docs/data/latest.json
```json
{"schema": 1, "model_version": "1.0", "run_date": "2026-12-31",
 "generated_at": "2026-12-31T06:31:10Z", "provisional": false,
 "scored": 612, "previous_run": "2026-12-30",
 "top": [{
   "rank": 1, "ticker": "NXT.L", "name": "NEXT plc", "region": "UK",
   "country": "United Kingdom", "sector": "Consumer Cyclical", "industry": "Apparel Retail",
   "score": 76.3, "pillars": {"quality": 88.2, "value": 71.5, "momentum": 64.0},
   "metrics": {"roe": 0.41, "roa": 0.142, "op_margin": 0.178, "cash_conv": 1.08,
     "fcf_yield": 0.061, "earn_yield": 0.055, "ebitda_ev": 0.083,
     "net_debt_ebitda": 0.9, "mom_12_1": 0.184, "mom_6": 0.071},
   "peer_group": "sector", "mcap_gbp": 14500000000,
   "price": 12345.0, "currency": "GBp", "price_date": "2026-12-30",
   "fundamentals_date": "2026-12-27", "flags": [],
   "move": {"status": "up", "delta": 2, "previous_rank": 3,
     "days_in_top10": 6, "first_seen": "2026-12-23"}}],
 "left": [{"ticker": "ABC", "name": "Example Corp", "previous_rank": 9, "rank": 14}]}
```
`peer_group` is `sector` if at least half of the metrics used sector percentiles, else `all`. `left[].rank` is `null` if now unscored. `region` is one of `UK`, `US`, `Europe`, `Asia-Pacific`.

### docs/data/scores.json (all scored, rank order, arrays to stay small)
```json
{"schema": 1, "run_date": "2026-12-31",
 "columns": ["rank","ticker","name","region","sector","score","quality","value","momentum"],
 "rows": [[1,"NXT.L","NEXT plc","UK","Consumer Cyclical",76.3,88.2,71.5,64.0]]}
```

### docs/data/history/YYYY-MM-DD.json (top 50)
```json
{"schema": 1, "date": "2026-12-31", "model_version": "1.0", "provisional": false,
 "scored": 612, "top": [["NXT.L", 76.3], ["ABC", 75.9]]}
```
Rank is position + 1.

### docs/data/status.json
```json
{"schema": 1, "attempted_at": "2026-12-31T06:31:10Z", "ok": true, "message": null,
 "last_published": "2026-12-31",
 "universe": {"total": 1705, "excluded": 450, "with_fundamentals": 1190, "with_prices": 1231,
   "scored": 612, "coverage": 0.948},
 "fundamentals": {"refreshed": 260, "failed": 9, "oldest_used": "2026-12-19",
   "median_age_days": 3, "rate_limited": false},
 "indices": {"sp500": {"source": "live", "date": "2026-12-31", "count": 503},
   "nikkei225": {"source": "cached", "date": "2026-12-30", "count": 225}},
 "unscored": {"small_cap": 41, "negative_fcf": 120, "high_debt": 210},
 "fx_date": "2026-12-30"}
```
`excluded` includes wiki and Yahoo exclusions. `coverage = with_fundamentals / (total - excluded)`, where `with_fundamentals` counts non-excluded companies with a record no older than 45 days. `provisional = coverage < 0.80, or an index is missing, or a widely needed currency has no rate` (section 2.14, step 5).

`message` is null on a complete run. With `ok: true` it is non-null only for a provisional run caused by a missing index or exchange rate, for example `"No exchange rate for USD was available, so 487 companies that need it could not be scored. These results are provisional."`. With `ok: false` it says why nothing was published. `unscored` may hold any reason from section 2.9, including `one_off_income`, `price_glitch` and `data_error`.

### docs/data/quotes.json (every priced company; overwritten whole)
```json
{"schema": 1, "run_date": "2026-12-31", "generated_at": "2026-12-31T06:31:10Z",
 "fx": {"JPY": [0.0052, "2026-12-30"], "USD": [0.79, "2026-12-30"]},
 "minor_units": {"GBX": ["GBP", 100], "GBp": ["GBP", 100], "ILA": ["ILS", 100], "ZAc": ["ZAR", 100]},
 "columns": ["ticker", "name", "currency", "close", "date", "flag"],
 "rows": [["ABC", "Example Corp", "USD", 220.0, "2026-12-30", ""],
          ["NXT.L", "NEXT plc", "GBp", 12600.0, "2026-12-30", ""]],
 "splits_from": "2024-12-01",
 "splits": {"ABC": [["2026-09-07", 2.0]]}}
```
`fx` is pounds per one **major** unit, with the date of that rate. `close` is in the currency as quoted (pence for `GBp`); `minor_units` says which quoted currencies are a hundredth of which major one. `flag` is `""`, `"stale"` or `"suspect"` (section 2.11). `splits` lists events from `splits_from` onwards. About 1,300 rows and 90 KB.

### The portfolio document (on the phone, never in this repository)

One JSON document under the `localStorage` key `traderscore.portfolio`. The same text is what Export downloads and what the backup writes.
```json
{"app": "traderscore", "schema": 1, "id": "pf-3f9c0a61d2e47b85a0c1", "rev": 3,
 "updated_at": "2026-12-31T14:02:00Z", "data_date": "2026-12-31",
 "open": [{
   "id": "NXT.L-1798725720000", "ticker": "NXT.L", "name": "NEXT plc",
   "currency": "GBp", "major": "GBP", "divisor": 100,
   "opened_at": "2026-12-29T14:02:00Z",
   "entry_price": 12345.0, "entry_price_date": "2026-12-28", "entry_fx": 1.0,
   "units": 4.05022276, "cost_gbp": 500,
   "price": 12600.0, "price_date": "2026-12-30", "fx": 1.0, "price_state": "ok",
   "splits_through": "2026-12-31", "splits": [], "split_gap": false}],
 "closed": [{
   "id": "ABC-1793613600000", "ticker": "ABC", "name": "Example Corp",
   "currency": "USD", "major": "USD", "divisor": 1,
   "opened_at": "2026-11-02T10:00:00Z",
   "entry_price": 200.0, "entry_price_date": "2026-10-30", "entry_fx": 0.75,
   "units": 3.33333333, "cost_gbp": 500,
   "closed_at": "2026-12-15T09:10:00Z",
   "exit_price": 220.0, "exit_price_date": "2026-12-14", "exit_fx": 0.74, "used_mark": false,
   "splits_through": "2026-12-15", "splits": [], "split_gap": false}],
 "history": [["2026-12-30", 1047.21, 1000, 1], ["2026-12-31", 1053.0, 1000, 1]]}
```
- `schema` is the document version. `validateDoc` refuses a higher one ("saved by a newer version") and passes a lower one through `migrateDoc`, a table of one-step upgrades that is empty while there is only version 1.
- `id` identifies the portfolio (random, made on the first Track; a restored or imported document keeps its own). `rev` counts changes made by the owner (Track, Stop tracking); revaluation does not change it. Both are used only by the backup guard (section 7).
- `data_date` is the newest `quotes.json` run date the document has been valued with.
- `price_state` is `ok`, `stale`, `suspect`, `no_price` or `no_fx`. `fx` is pounds per one major unit.
- `history` rows are `[data date, total value, amount put in, open positions]`, one per data date (section 5).
- **Only facts are stored.** Value, proceeds, profit, the two effects and every total are derived each time by `positionFigures` and `summarise`, in whole pence, so nothing stored can disagree with what is shown.

The figures of this example add up as displayed: NXT.L is worth 510.33 and ABC returned 542.67; 510.33 + 542.67 = 1053.00; 1053.00 − 1000.00 = 53.00 = 42.67 + 10.33; for ABC, share price +50.00 and currency −7.33 make 42.67.

Beside it, under `traderscore.backup`, the backup settings: `{"schema": 1, "repo": "owner/name", "token": "...", "last_success": stamp or null, "last_attempt": stamp or null, "last_result": code or null}`. This is the only place the token is kept. It is never part of the portfolio document.

### Repo growth
Overwritten: everything except the daily history file (about 1.5 KB). About 260 run days a year gives under 1 MB of visible growth. Git history also keeps compressed changes to the caches and to `quotes.json` (one close per company, about 90 KB rewritten daily); expect some tens of MB a year, well below GitHub's recommended 1 GB. Never commit raw price series: `quotes.json` holds one close per company and is overwritten, never added to.

## 4. Rolling top 10

`movement(ranked, history, run_date)`. `history` holds the last 60 snapshots dated **before** `run_date`, so re-running on the same day gives the same answer and overwrites that day's file.

- Use only snapshots with `provisional: false` and the same `model_version`. A partial universe or changed formula would produce false movement.
- Previous = the newest usable snapshot. None, or today's run is provisional (for any of the three reasons in section 2.14, step 5): `status: "first"`, `delta: null`, `days_in_top10: null`, and `left: []`. So a day on which, say, every US company was missing for want of a USD rate creates no false "new" and "left" entries, neither that day nor the day after.
- Previously in the top 10: `up`, `down` or `same`; `delta = previous_rank - rank` (positive means up).
- Not previously in the top 10: `new`; `previous_rank` is given if it was 11-50.
- `days_in_top10`: consecutive usable **run days** in the top 10, counting today. A missing run neither adds nor breaks the streak. Capped at 61; the UI shows "60+".
- `first_seen`: first date of the current streak.
- `left`: in the previous top 10, not in today's.

"Days" means days on which the model ran.

## 5. Paper-portfolio accounting

All of it runs in the page, in pure functions in `docs/logic.js`: `quoteBook`, `priceOf`, `trackPosition`, `revalueDoc`, `untrackPosition`, `positionFigures`, `summarise`, `recordPoint`, `validateDoc`. They take the time as an argument and return new documents; `app.js` stores them. Prices, rates, flags and splits come from `quotes.json` (the "book"). Nothing is fetched from Yahoo by the page.

Definitions: `p` = price ÷ unit divisor (pounds, not pence); `fx` = pounds per major unit. Money is counted in whole pence.

**Track (open).** One tap. Allowed for any company with a usable published price; the buttons are on the companies in TABLE and ALL. Price is the published close (the last **completed** close at the daily run). `units = 500 / (p × fx)`, fractional, 8 decimals. Cost is exactly £500. The quoted currency's major unit and divisor are taken from the published `minor_units` table and stored with the position; a mixed-case currency that is not in the table is not guessed at (`no_fx`). `splits_through` is set to the newest of the file's run date, the close date and the ticker's last split date, because the published close is already restated for every split in that file. Refused, with the reason shown, when:

| Reason | When |
|---|---|
| `duplicate` | the company is already open. Nothing changes |
| `no_data` | `quotes.json` has not loaded, or is older than the document's `data_date` |
| `old_data` | the file's run date is more than 10 days before the phone's date |
| `no_price` | the company is not in the file |
| `stale`, `suspect` | the published flag (section 2.11): a suspect or stale price never opens a position |
| `no_fx` | no rate for its currency |

**Value.** `value = units × p × fx`, rounded to whole pence. Displayed figures must add up to the penny, so each is derived from the rounded ones:
- `pnl = value − 500`;
- `price effect = round(500 × (p / p_entry − 1))`, in pence;
- `fx effect = pnl − price effect` (it includes the small cross term, and absorbs at most half a penny of rounding);
- `pnl_pct = pnl / 500`, 4 decimals.

The same holds for a closed position, with proceeds in place of value.

**Revaluation.** Whenever `quotes.json` loads, every open position is marked to it (`revalueDoc`), after splits. A position never closes by itself.

**Splits.** The published closes are already restated for splits, so stored units would be wrong. For each published event for the ticker dated after the position's `splits_through` **and not already in the position's own `splits` list**: `units ×= ratio`, `entry_price ÷= ratio`, `price ÷= ratio`, and the event is appended to `splits`. Then `splits_through` moves to the newest of itself, the file's run date, the close date and the last event date. So an event is applied exactly once however often the same file is seen, and value is unchanged by the split itself. This is done before valuation and before closing. Events are published for a little over two years, so a split during a long gap in opening the app is still found (last opened 3 August, 2-for-1 on 7 September, opened again 31 December: the position is worth £500, not £250). If a position's `splits_through` is older than the file's `splits_from` (more than two years unopened), `split_gap` is set and the position says a split may have been missed.

**An older file is never used.** The Pages copy of the data can lag behind raw.githubusercontent.com. A `quotes.json` whose run date is before the document's `data_date` is ignored for valuation, Track and closing (`usableBook`): it could hold prices from before a split that has already been applied.

**Problems on the day.** The last value is kept and `price_state` says why; the position stays in the totals.
- `no_price`: the company is not in the file (it has left the lists, or has no completed close, or its quote currency changed).
- `stale`: published flag, no completed close in the last 10 days. A market holiday is not stale.
- `suspect`: published flag, a one-day move beyond threefold. The price is **not used for entry, for marking or for exit**. Exactly threefold is allowed.
- `no_fx`: no rate for its currency.

If the stored price is more than 30 days older than the file's run date, the position also says the shares may be suspended or delisted.

**Stop tracking (close).** Asked first, then instant. Works for any open position. Exit at the published close and rate if they are usable (state `ok`, same currency); otherwise at the last stored price and rate, with `used_mark: true`, and the position says so. The closed position keeps its entry and exit details; its realised result stays in the totals. Proceeds are held as simulated cash and never reinvested. Tracking the same company again later opens a new £500 position beside the closed one.

**Totals.** Sums, in pence, of the position figures, so the summary is exactly the sum of what the rows show: `open_value` = Σ value; `closed_proceeds` = Σ proceeds; `total_value` = `open_value + closed_proceeds`; `contributed` = 500 × positions ever opened; `unrealised = open_value −` cost of open positions; `realised = closed_proceeds −` cost of closed positions; `pnl = realised + unrealised = total_value − contributed` = Σ of every position's profit. `pnl_pct = pnl / contributed`, null if nothing contributed.

**History.** There is no server-side history. `recordPoint(doc, data date)` adds one row for a `quotes.json` run date **the first time the page sees that date**; a date that already has a row is left alone. So opening the app twice in a day adds one point, and a day on which the app is not opened has none. Track and Stop tracking call it with `replace`, so the row for the current data date always shows the portfolio after the change, and the chart is not empty on day one.

**Ignored, and stated in the Portfolio view:** dividends, dealing costs, bid-offer spread, stamp duty, tax.

**Validation.** `validateDoc` builds a fresh object from the known fields only and refuses the whole document if anything is wrong: wrong types, numbers that are not finite or are outside wide bounds (price up to 1e9, units up to 1e12, rates up to 1e4), a stake other than 500, a ticker that does not match the ticker pattern, impossible dates, two open positions in one company, duplicate identities, more than 500 open or 5,000 closed positions, an unknown newer `schema`, or any key named `__proto__`, `constructor` or `prototype` at any depth. One damaged position invalidates the document: quietly dropping part of the owner's record would be worse than saying so. `serialiseDoc` validates before writing, so a damaged document is never stored, exported or backed up, and the text can hold nothing but these fields.

## 6. GitHub Actions

Use `actions/checkout@v7` and `actions/setup-python@v7` (current majors when this was written; pin to full commit SHAs with the version in a comment). Every workflow starts with `permissions: {}` and grants rights per job. Python 3.12, `cache: pip`.

### scripts/commit_push.sh MESSAGE PATH...
`set -euo pipefail`. Set the bot identity (`github-actions[bot]`). `git add -- PATHS` for those that exist; exit 0 if nothing is staged. Commit. Up to 5 attempts: `git pull --rebase origin main`, `git push origin HEAD:main`; wait 3, 6, 12, 24 s between attempts. On a rebase conflict: `git rebase --abort`, exit 1. Never force-push.

### daily.yml
```yaml
on:
  schedule: [{cron: "40 5 * * 2-6"}]
  workflow_dispatch:
    inputs:
      max_refresh: {description: "Maximum companies to refresh (blank = automatic)", required: false, default: ""}
```
Job `score`: timeout 150 minutes; `permissions: contents: write` only; concurrency `group: traderscore-score`, `cancel-in-progress: false`.
1. Checkout `ref: main`; set up Python; `pip install -r requirements.txt`.
2. Run `score`. Pass `max_refresh` through an environment variable; Python accepts only an integer from 0 to 2000, blank meaning automatic.
3. Commit (`if: ${{ !cancelled() }}`) `data docs/data/latest.json docs/data/scores.json docs/data/quotes.json docs/data/status.json docs/data/history`, so partial cache progress survives a crash.

Job `pages`: `needs: score`, `if: ${{ !cancelled() }}`; timeout 5; `permissions: pages: write` only. One step, with no checkout and no project code: `gh api -X POST "repos/$GITHUB_REPOSITORY/pages/builds"`, `continue-on-error: true`.

There is no other workflow that writes. Nothing is triggered by issues, comments or pull requests from other people, and no job holds `issues` or any other permission.

### Security rules
- Never put a `${{ ... }}` expression in a `run:` block; values reach the shell through `env:` only.
- Never check out code from anything but `main`. No `pull_request_target`, no secrets beyond the workflow's own token.
- The backup token is the owner's own, typed into the page on the phone. It is never a repository secret and never appears in a workflow.

### tests.yml
On `push` (paths-ignore `data/**`, `docs/data/**`) and `pull_request`; `permissions: contents: read`; run `pytest -q` and `node --test tests/js/`.

## 7. Front end

> **Note, 31 December 2026: visual direction replaced.** The owner rejected the dark "night
> chart" look and the score beam described below and chose **"League table"**: white ground
> (#FFFFFF), black text and rules (#111111), square edges, no cards, shadows or gradients,
> light theme only; a black header band; a grey POS | COMPANY | PTS | TRACK strip; one 58 px
> row per company with a movement marker (▲n, ▼n, N, –) and the pillar scores as
> "Q 94 V 78 T 88"; a 44 px square Track button ("+", or solid black "£" when tracked); a
> three-tab bottom bar TABLE | MY £500s | ALL; Barlow Condensed 600/700 for headings,
> numbers and tabs (uppercase allowed) and Barlow 400/500/600 for text. The whole top 10
> fits one 390 x 844 screen, so the table shows whole-number scores and the detail panel
> shows one decimal. "All scored companies" is its own tab. Everything else in this
> section still applies: views, states, data loading, accessibility, the content policy
> and the disclaimer. Where the tokens, type, beam and wireframe below
> disagree with this note, this note wins.

Vanilla ES modules; no build, CDN, analytics, cookies or service worker. A CSP meta tag: `default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; manifest-src 'self'; connect-src 'self' https://raw.githubusercontent.com https://api.github.com; form-action 'none'; base-uri 'none'`. The page can therefore connect only to its own origin, to raw.githubusercontent.com (the data files) and to api.github.com (the owner's backup); a form can never be submitted anywhere. Consequently no inline styles in HTML; set bar widths through SVG attributes. All external text goes in with `textContent`, never `innerHTML`. Nothing is written to the console.

**Installable.** `manifest.webmanifest` has `name`, `start_url: "./"` and `scope: "./"` (relative, so they resolve inside the Pages path `/TraderScore/`), `display: standalone`, and PNG icons of 192 and 512 px plus a 512 px maskable one. Android Chrome offers "Add to Home screen" from that alone. There is deliberately no service worker: one that cached data could show yesterday's scores as today's, and one is not needed for the home-screen shortcut. The page needs a connection.

### Visual direction: "night chart"
A nautical chart seen in night mode: deep blue-green water, pale ink, thin rules, and colour used only where it encodes something. It is a dense ranked list, not a stack of identical floating cards.

| Token | Value | Use |
|---|---|---|
| `--deep` | #10242E | page |
| `--shelf` | #18323E | expanded row, summary band, bottom bar |
| `--rule` | #2F5160 | hairlines, empty track of bars |
| `--ink` | #EAF0F2 | text (13.9:1 on deep) |
| `--ink-2` | #9FB4BD | secondary text (7.4:1) |
| `--quality` | #6FB7E9 | quality |
| `--value` | #F2C14E | value |
| `--momentum` | #E58FB1 | momentum |
| `--gain` / `--loss` | #7ED0B3 / #FF9B85 | profit / loss, always with a + or − sign as well |

Type: Barlow 400 and 500 for text; Barlow Semi Condensed 600 for scores, ranks and money. Take latin woff2 files from the npm `@fontsource` packages (OFL), `font-display: swap`, fallback `system-ui`. Sizes 13, 15 (body), 18, 24, 40 px. Numbers right-aligned with `font-variant-numeric: tabular-nums`. Sentence case everywhere: no all-caps labels, emoji, gradients or shadows.

Spacing on a 4 px grid; 16 px side margins; max width 560 px, centred on larger screens, contents left-aligned. Radius 4 px on buttons only. Touch targets at least 48 px. Visible focus ring in `--ink`. Respect `prefers-reduced-motion`; the only motion is a 150 ms row expansion. No horizontal scrolling at 320 px.

**The signature element is the score beam**: one bar, 100 units wide, divided into tracks of 40, 35 and 25 for Quality, Value and Momentum, with 2-unit gaps in addition. Each track is filled by its pillar score, so the filled length adds up to the score. It shows both what the score is and why. Spend the visual effort here and keep all else quiet.

```
┌──────────────────────────────────┐
│ TraderScore                      │
│ Screen result for 31 Dec 2026    │
│ 612 companies scored             │
├──────────────────────────────────┤
│  1  NEXT plc                76.3 │
│     NXT.L, UK, retail            │
│     ███████████░ ██████░░ ████░░ │
│     Up 2, day 6 in the top 10    │
│                          [Track] │
├──────────────────────────────────┤
│  2  ...                          │
├──────────────────────────────────┤
│    Top 10     │    Portfolio     │  fixed, thumb reach
└──────────────────────────────────┘
```

### Top 10 view (`#top`, default)
Header: run date, scored count and a "Data coverage" disclosure showing: companies in the universe, excluded as financial or property, with current fundamentals, scored, median age of fundamentals, indices using a saved list, and the main reasons for not scoring in plain words.

Beneath it, one legend line for the three pillar colours and weights.

Each row: rank, name (max 2 lines), score, "ticker, region, industry", beam, movement, Track button. Movement text: "New today", "Up 2", "Down 1", "No change", plus "day 6 in the top 10"; nothing for `first`. Do not rely on colour or arrows alone.

Tap the row's name area (a real `<button aria-expanded>`) to open details: three pillar scores with weights; the metrics as labelled values in groups ("Free cash flow yield 6.1%"); net debt / EBITDA ("Net cash" if negative); market cap in GBP; last close with date; fundamentals date; whether compared with its sector or all companies; flags in plain words (`one_off_cash` -> "Cash flow looks distorted by a one-off, so cash measures were left out"); link "Look up on Yahoo Finance". Only one row open at a time. The flags a scored company can carry are `one_off_cash` and `missing:<component>`. `one_off_income` and `price_glitch` are not flags: such companies are unscored, and the two appear among the reasons in "Data coverage" ("profit above EBITDA, which points to a one-off gain", "a one-day price move of more than threefold"), as does `data_error` ("figures could not be processed").

After the list: "Left the top 10" when not empty. **All scored companies** is the ALL tab: it loads `scores.json` on demand, with a search box for name or ticker; 25 results at a time, each with rank, score and the Track button. This lets any scored company be tracked, not just ten.

### Track and Stop tracking
The control is a real `<button>`, 44 px square, in every row of TABLE and ALL: **"+"** when the company is not tracked, a **solid black "£"** when it is.

- Tapping "+" calls `trackPosition` with the published prices. The new document is written to `localStorage` first and the screen changes only if that worked. The result is announced in the notice area ("Tracking NEXT plc: a simulated £500 at 12,345p, the close on 30 Dec 2026."), or the reason it was refused (section 5). There is no waiting state: nothing leaves the phone.
- Tapping "£", or **Stop tracking** in an open position's detail, opens a question first, because the close is instant and cannot be undone: "Stop tracking NEXT plc?", what it will do, "This cannot be undone.", with **Keep tracking** (focused first) and **Stop tracking**. It is a modal `<dialog>` (falling back to `window.confirm` where `showModal` is missing); Escape keeps the position; focus returns to the control that opened it.
- Before every change the stored document is read again, so a change made in another tab of the site is not overwritten; a `storage` event refreshes the other tab.

Refetch when the page becomes visible again if the data is over 60 s old, and offer a "Refresh" button. Raw GitHub content can be cached for about 5 minutes.

### Storage
One versioned JSON document (section 3) under `traderscore.portfolio`. Every read and write is inside `try`/`catch`.
- At start, and before every change, storage is probed with a test write. If it is unavailable (private browsing, site data blocked) or full, a notice says so plainly ("This browser is not letting TraderScore save on this phone ... so tracking is switched off."), every Track button is disabled, and the table still works.
- The stored text is validated on load (`parseDoc`). If it fails, the page says the stored portfolio could not be read and switches tracking off; **the stored text is left exactly as it is** (a revaluation never overwrites it), and Backup still offers Import and Restore to replace it.
- If a write fails after a tap, the change is not shown: "That could not be saved on this phone, so nothing was changed."

### Portfolio view (`#portfolio`)
1. Summary band: total paper value (44 px); profit or loss in £ and %; "£1,000.00 put in"; open and closed profit.
2. Inline SVG line chart from the document's `history`: total value as a 2 px black line, amount put in as a 1 px dashed grey step line, both directly labelled at the right end. Two or three y labels in pounds, first and last dates on x. The y range covers both lines with 5% padding and need not start at zero. Minimum range £10. **It draws honestly with gaps**: points are placed by calendar date and joined in date order, each recorded day has a small square marker (up to 90 points), and the caption says "The line joins the days the app was opened; other days have no point." One point draws a dot and "One day recorded so far. The line grows on the days you open the app." Tap or drag shows date and value. `role="img"` with a text summary that gives the number of days recorded. Range buttons: 1 month, 3 months, All.
3. Open positions, newest first: name, ticker, value, profit in £ and %. Expanded: entry price and date, latest price and date, units, "Share price +£50.00, currency −£7.33", current rank and score if known, Stop tracking, a link to Yahoo Finance. A position whose price is not being used says why, in words, in the row ("No price today", "Price not used", "No new price", "No exchange rate") and in full in the detail.
4. Closed positions, in a fold that is collapsed by default: each row shows name, ticker and closing date, proceeds, profit in £ and %. A row expands exactly like an open position to show the dates it was tracked, entry price and date, exit price and date, units, amount put in, proceeds, profit, and the share-price and currency effects; it says if the last stored value was used. Nothing is cut off with no way to read it.
5. Note: "Paper values only, at the latest published close. Dividends, dealing costs, spreads and tax are not included. Currency changes are."
6. **Backup** (below), always shown, also when nothing is tracked, so that a new phone can restore.

The two money columns size to their content. The heading and all rows of a list share one CSS grid (`subgrid`), so the columns are as wide as the widest figure and stay aligned; the percentage sits under the pound figure; the name takes the remaining width and shortens with an ellipsis (the full name is in the expanded row). Required to hold at least "+£99,999.99" and "+999.90%" at 320 px and 390 px with no overflow or truncation of a figure. Browsers without `subgrid` get fixed columns wide enough for the same figures in smaller type.

**Folds keep their state.** "Data coverage" and "Closed positions" stay open or closed as the reader left them when the view is built again (tapping a row, changing the chart period, a refresh, changing tab and coming back). The state is held in the page's state object, not in the DOM.

Display `GBp` prices as `12,345p`; other currencies through `Intl.NumberFormat` with a try/catch fallback to "123.45 XYZ". Use a true minus sign (−). Dates like "31 Dec 2026".

### Backup
A section headed "Backup" at the bottom of the Portfolio view, in the same visual language. It begins: "Your simulated positions are kept only in this browser on this phone. Clearing the browser's data, or changing phone, loses them unless you have a backup."

**File.** *Export file* downloads `traderscore-portfolio-YYYY-MM-DD.json`, the validated document and nothing else. *Import file* reads a chosen file (at most 2 MB), validates it, and then asks: "Replace what is on this phone? The file holds 2 open positions and 1 closed position, first tracked 2 Nov 2026, last changed 31 Dec 2026. This phone holds ... Replacing cannot be undone." A file that fails validation is refused with the reason and changes nothing.

**Private GitHub repo.** The owner creates a separate **private** repo and a fine-grained personal access token limited to that one repo with "Contents: read and write". The form takes the repo as `owner/name` and the token (`<input type="password" autocomplete="off">`), and has one button, **Check and save**.
- `parseRepo` accepts only `owner/name` in GitHub's own character set; `isTokenShaped` accepts only letters, digits and underscores, 20 to 255 long. Anything else is refused before any request is made.
- **Before the token is saved** it is checked with one read, `GET /repos/{owner}/{name}`: 401 -> wrong token; 403 or 404 -> no access; and **unless the answer says `"private": true` the save is refused** ("That repo is public, so anyone could read the backup. The backup repo must be private. Nothing was sent."). A token that can read but not push is refused too. Only then are repo and token written to `localStorage` (`traderscore.backup`).
- **The token is used in exactly one place**: the `Authorization: Bearer` header of a request to `https://api.github.com` built by `backup.js`. It is never put in a URL, a request body, an exported file, a backup file, the page's text or the console. Requests are sent with `credentials: "omit"`, `redirect: "error"`, `cache: "no-store"` and no referrer.
- **Write** (`writeBackup`): `GET /repos/{o}/{n}` again (the repo must still be private); `GET .../contents/traderscore-portfolio.json` for the current `sha` (404 means no file yet); `PUT` the same path with `{message, content (base64 of the document), sha}`. A 409 or 422 (the file changed in between) refetches the sha and retries **once**.
- **Guard.** An automatic backup does not replace the file in the repo when it holds a different portfolio (`id` differs and it is not empty), one with later changes (same `id`, higher `rev`), any positions while the phone has none, or something that cannot be read as a portfolio. It reports that instead. **Back up now** then asks "Replace the backup in the repo?" and, if confirmed, writes regardless.
- **Restore from backup** reads the file, validates it, shows what it holds and asks before replacing, exactly as Import does. Right after a token is saved on a phone with nothing tracked, a backup found in the repo is offered in the same way.
- **Remove token from this phone** asks, then deletes `traderscore.backup`.

**"Weekly".** A web page cannot run in the background on a schedule, so it is implemented, and described in the UI, as "Backs up weekly when you open the app, and after each change":
- when the app is opened (after the first load), if a token is configured, something is tracked, and the last successful backup is 7 or more days old or there has never been one, it backs up once, without blocking the page (`backupDue`; a last backup dated in the future, that is, a clock moved backwards, also counts as due);
- 2.5 s after each Track or Stop tracking, debounced, so several taps make one backup;
- on **Back up now**.

The section shows "Last backup: <date>" (or "Never"), a "Last attempt" line when the last one did not work, and the result in words. One backup runs at a time; a change made meanwhile starts another afterwards.

**Failures** are explained and never lose or block local data: wrong token (401), no access (403/404), public repo, conflict (after the one retry), rate limit, GitHub's own errors, and no connection ("GitHub could not be reached. Check your connection. Nothing on this phone has changed.").

### States
| State | Text |
|---|---|
| No `latest.json` or `status.json` | "No results yet. In the repository, open Actions, choose Daily scores, and press Run workflow. The first run can take about an hour." with a link to Actions |
| `provisional` | "Early results: 46% of companies have data so far. Ranks will shift until this passes 80%." |
| `status.ok` false | "Today's update did not finish. Showing results from 30 Dec 2026." |
| Results over 4 days old | "These results are 6 days old. Check the Actions page." |
| Empty portfolio | "Nothing tracked yet. Use + on any company to start a simulated £500 position. It is kept on this phone only." |
| Network failure | "Could not load the data. Check your connection and refresh." Keep the last rendered data. |
| Provisional because an index or exchange rate is missing | the text of `status.message`, when `status.ok` is true and `status.last_published` is the run on screen. The "Early results" line is shown as well only if coverage is under 80%. |
| Storage unavailable or full | "This browser is not letting TraderScore save on this phone (private browsing, or site storage switched off), so tracking is switched off." Track buttons disabled |
| Stored portfolio fails validation | "The portfolio saved on this phone could not be read, so tracking is switched off. Nothing has been changed. Under Backup in My £500s you can import a file or restore a backup to replace it." |
| After Track or Stop tracking | one line saying what was done, with an OK button; cleared on changing tab |

Load each file independently (`latest.json`, `status.json`, `quotes.json`, and `scores.json` on demand): a missing prices file must not break the Top 10. Loader: raw URL with `cache: "no-store"`, 8 s timeout, then relative `data/...`; on localhost, relative only. When raw succeeds, use it.

Each source answers ok, missing (HTTP 404) or error (anything else, including a timeout or bad JSON). The first ok wins. **A file is treated as absent only if every source answered 404.** If any source errored and none succeeded, the result is an error: the data held for that file is kept exactly as it was and the network notice is shown. (Otherwise a failed read of raw.githubusercontent.com followed by a 404 from a Pages copy that has not been built yet would blank the table with no warning.) The decision is `mergeLoads` and `applyLoad` in `logic.js`.

**Routing.** `#top`, `#portfolio` and `#all` are the only hashes that select a view. Any other hash keeps the view that is showing (`viewFromHash` in `logic.js`). The skip link reads "Skip to the main content", which is true on every tab; it moves focus to `<main>` for the current view and does not change the hash.

Disclaimer, visible on both views above the bottom bar: "TraderScore is a personal research tool. Scores are the output of a simple model using data that may be wrong or late. This is not financial advice." Include `<noscript>` text.

## 8. Test plan

No test may use the network. Block sockets in `conftest.py`. Clients are replaced with fakes. Use fixed `now` values. Fixtures are 3-6 rows, include a decoy table, and mimic real quirks.

| File | Must cover |
|---|---|
| `test_tickers.py` | `BRK.B`->`BRK-B`; `BT.A`->`BT-A.L`; `AV.`->`AV.L`; `NOVO B`->`NOVO-B.CO`; `SEHK: 5`->`0005.HK`; `SEHK: 9988`; `SGX: D05`; `543A`->`543A.T`; Euronext for all six countries; "Euronext Athens" is `.AT`; unknown exchange -> None; footnotes and non-breaking spaces; regex rejects `A;ls`, `$(x)`, newline, 30 characters |
| `test_parsers.py` | each of the 8 parsers: right table chosen past a decoy; reordered columns; Nikkei list with alphanumeric code and nested list; empty page -> empty list |
| `test_universe.py` | accepted; count out of range -> cached; exception -> cached; no cache -> missing; FTSE/STOXX overlap de-duplicated with UK region; pre-exclusion keeps "Industrial Goods and Services" |
| `test_markets.py` | at 05:40 UTC a Tokyo bar for today is dropped and the previous kept; New York previous close kept; winter and summer time; `GBp` versus `GBP`; `on_or_before` gap limit |
| `test_fx.py` | GBPJPY inverted; pence price ÷100 but market cap not ÷100; unknown currency; stale cache at 7 and 8 days; 25% jump rejected |
| `test_fundamentals.py` | NaN, "Infinity" and None; missing `financialCurrency`; empty info keeps old data; queue order, cap, 7/60-day rules, failure waits; queue is deterministic |
| `test_metrics.py` | HKD price with CNY statements; GBp price with USD statements; market cap rolled forward; a 2:1 split since fetch does not change market cap; EV <= 0; NI <= 0; both one-off rules; each bound just inside and outside; momentum on month ends; glitch; short history; stale price; **market cap of 0, negative, NaN, infinite, text -> `no_market_cap`; every field fed zero, negatives, None, NaN, infinities, strings, booleans, lists and dicts without an exception or a non-finite result; bad bars ignored; zero rate -> `no_fx`** |
| `test_scoring.py` | every exclusion reason and precedence; exactly 3.0 debt fails; net cash passes; exactly £1bn passes; percentile extremes 0 and 100, ties, n=1; group of 19 falls back and 20 does not; missing component = 50; two missing -> insufficient; Q 88.2, V 71.5, M 64.0 -> 76.3; duplicate listings; tie-breaks; result independent of input order; **`one_off_income` and `price_glitch` reported by name and after the hard filters; a company whose screen raises is `data_error` and the rest are ranked** |
| `test_rolling.py` | first run; new, up, down, same; previous rank 11-50; streak across a missing day; same-day re-run is identical; provisional and older-model snapshots ignored; left list |
| `test_quotes.py` | **schema; one row per company with a completed close and a currency, and no others; an incomplete Tokyo bar at 05:40 UTC is not published; `suspect` just inside and outside 3x and one third, exactly 3x allowed, nothing to compare; `stale` at 10 and 11 days; split events inside the window with date and ratio, bad ratios dropped; rates with their own dates; the pence table; the download window covers two years** |
| `test_pipeline.py` | complete run with fakes and valid schemas; rate limit part-way still publishes; low price coverage leaves old files byte-identical; no NaN in any output; **`quotes.json` lists every priced company, scored or not, including Yahoo-identified financials, which are priced without affecting coverage; it is overwritten whole, never added to; it is untouched on low price coverage and still written when too few companies are scored; no file about a portfolio is written; `score` is the only command**. Its universe is one index, so that the missing-index rule does not make every run provisional |
| `test_pipeline_guards.py` | **bad market caps, a damaged committed cache and an exception for one company do not stop the run; a missing rate for many companies -> provisional, named in the message, no false movement that day or the next; a small gap stays `no_fx`; the 20-company and 2% thresholds; a missing index with no saved list -> provisional and named** |
| `test_net.py` | fake session/yfinance: back-off order 60/180/420, batching, missing tickers retried, info pause, split events read from the download, Wikipedia retries |
| `test_policy.py` | pure modules import no network code or `datetime.now`; **only the schedule, a manual run and code pushes trigger a workflow, and the word "issue" appears in none**; no expression in a `run:`; user-visible files contain none of the prohibited words; **the daily workflow is `score` (contents: write) then `pages` (pages: write, one `gh api` step, no project code); each job holds a permission only if one of its steps uses it, and no scope other than contents and pages exists; the exact CSP; every absolute address in the page's code is one of the two fetch hosts or a plain link; `logic.js` and `backup.js` touch no storage, DOM or clock; the token field is a password field and the token is never used while building text or an address; no service worker; the manifest's paths are relative and its PNG icons have the stated sizes; the data folders hold only the file names in section 1, and a portfolio file there is reported; the hand-written source under `docs/` and `traderscore/` embeds no sample market data** |
| `js/logic.test.mjs` | owner/repo from Pages URL and fallback; links out; pillar points sum to the score; money, pence, minus and null formatting; chart with 0, 1 and many points and a flat line; **a file is absent only if every source said 404; a failed load keeps the held data; only a view name in the hash changes the view (so `#main` does not); fold state per fold; the provisional message** |
| `js/portfolio.test.mjs` | **units and entry in a foreign currency; London pence, and `GBP` is not pence; a minor unit missing from the table is not guessed; the section 3 example gives 542.67, +50.00, −7.33 and totals of 1053.00; effects sum to the profit to the penny over 5,000 random cases and totals over 200 random portfolios; duplicate; stop then track again; missing price keeps the last value and comes back; no rate; stale; suspect not used for entry, marking or exit; exactly 3x passes as published; an unknown flag is treated as suspect; close with no price uses the stored value; prices over 10 days old; changed quote currency; an older file is ignored; split once only, also with a tampered marker, after a long gap, before entry, a consolidation, two in one gap, and the two-year gap flag; one history point per data date, replaced by Track and Stop tracking; validation of wrong types, huge, zero, negative, NaN and infinite numbers, `__proto__`/`constructor`/`prototype` keys at any depth, deep nesting, an unknown schema version, self-contradictions; only known fields survive; a damaged document is never serialised; the prices file is checked row by row; backup due: never, 6 days, 7 days, clock moved backwards; settings validation; repo and token shapes; the backup guard** |
| `js/backup.test.mjs` | **with `fetch` injected: the token appears only in the Authorization header of requests to api.github.com, never in a URL, body, backup content or result; a public repo is refused at the check and stops a backup before any read or write; a read-only token is refused; 401, 403, 404, rate limit, server error and offline each have their own answer; a malformed repo or token makes no request; first backup is check, GET (404), PUT without sha; later ones carry the sha; a 409 refetches and retries once, a second 409 gives up; an automatic backup leaves a different, later, fuller or unreadable backup alone and a forced one replaces it; a damaged document is never sent; the backup holds only the document's own fields; restore validates and refuses missing, unreadable and hostile files; only api.github.com is ever asked** |

Browser checks by the tester, in a headless browser at 390×844 and 320×800, with `docs/` copied to a temporary folder outside the repository and throwaway JSON beside it, and every request to api.github.com intercepted: track from TABLE and from ALL; confirm and stop; reload and see the portfolio persist; values above £1,000 and in five figures without overflow; export then import; the backup form (success, 401, 403/404, public repo refused, 409 retried, offline); the weekly backup firing once at 8 days and not at 3; storage blocked, full and corrupt; the real Pages address layout with data from raw.githubusercontent.com and the CSP in force; and that no request goes to any host but the page's own, raw.githubusercontent.com and api.github.com. A company called `<img src=x onerror=alert(1)>` appears as text; keyboard use; no console or CSP errors. Run `actionlint` if available.

## 9. One-time setup

1. Make the repo **public** (free Pages). The code and the scores become visible to anyone; the paper portfolio is not in it.
2. Settings > Pages > Source "Deploy from a branch" > branch **main**, folder **/docs**, Save.
3. Settings > Actions > General > Workflow permissions > **Read and write permissions**, Save.
4. Actions > **Daily scores** > Run workflow, leaving the box blank. Roughly 45-90 minutes. If the page then says "Early results", run it again once the first has finished. Usually two or three runs are enough.
5. On the phone, open `https://dstark0011.github.io/TraderScore/` in Chrome, then menu > Add to Home screen.
6. Optional backup: create a separate **private** repo; create a fine-grained personal access token limited to that repo with "Contents: read and write"; enter both under MY £500s > Backup.

After this it runs at about 05:40 UTC, Tuesday to Saturday. Issues need not be enabled; nothing uses them.

## 10. Known limitations

- Yahoo data is unofficial and free. It may be wrong, late or blocked, especially from GitHub's shared machines. The app shows gaps but cannot fix them.
- The checks catch impossible values, not plausible wrong ones. The top of any ranking attracts data errors, so check a company's accounts before relying on its place.
- The formula and weights are judgement, not fitted or back-tested. There is no evidence here that a high score leads to a higher return.
- It uses today's index members, and trailing results only. It knows nothing of forecasts, news, management or accounting problems.
- Banks, insurers, other financials (including payment firms and exchanges) and property are left out. Companies whose debt figure Yahoo omits are left out too, as are companies whose profit is above EBITDA (a likely one-off gain) and companies with a one-day price move of more than threefold in the last 13 months, even if that move was real.
- On a day when an index list or a widely used exchange rate is unavailable, the table is published as provisional with those companies missing, and that day is left out of the movement arrows.
- "Asia-Pacific" means Japan, Hong Kong, Singapore and Australia. South Korea, Taiwan, India and most of mainland China are not covered; neither are Canada and Latin America.
- Return on capital is approximated by return on equity and assets. Enterprise value ignores minority interests, preference shares and pensions. Debt normally includes leases.
- Percentiles are relative: a good score in a weak sector means better than its peers, not good outright.
- Fundamentals can be about a week old, or up to 45 days if refreshes fail.
- Paper positions use the last completed close, a price that could not have been dealt at afterwards, and omit dividends and all costs. Real results would differ. Prices are published once a day, so a position opened in the afternoon still starts at the previous close.
- **The paper portfolio exists only in one browser on one phone** unless it is exported or backed up. Private browsing, a browser set to clear site data, or a different browser on the same phone will not have it.
- **The backup token is stored on the phone in `localStorage`, unencrypted.** Anyone with the unlocked phone and developer tools, or any script that ran on the site's origin, could read it. The mitigations are the content policy, no third-party code, and a token that reaches one private repository with Contents access only. `dstark0011.github.io` is shared by all of the owner's Pages sites: another project published there would share the same storage.
- The chart has points only for days on which the app was opened; it is not a daily record.
- Two phones backing up the same portfolio overwrite each other; the guard catches a different or later portfolio, not two that changed in parallel.
- Companies the model never scores (banks, insurers, property) are not listed in the app and cannot be tracked. A tracked company that Yahoo later files under financials is still priced; one that leaves every index is not, and keeps its last value.
- The suspect flag compares the last two closes, so a wrong price that persists for two days is accepted on the second.
- A split is found only if the app is opened within about two years of it; after a longer gap the position says a split may have been missed.
- A repository that is renamed or moved makes the backup fail with the "could not be reached" message, because redirects are refused.
- GitHub may start scheduled runs late or occasionally skip one. GitHub can also turn schedules off in public repos that have been inactive for about 60 days; the daily commits should prevent that.
- Wikipedia lists can be out of date or change layout; the app then uses its last good list.

## 11. Change log

### Version 1.2, 31 December 2026: the paper portfolio moves to the phone

**Why.** The repository is to be public, and the owner does not want his paper portfolio visible to anyone. In version 1.1 it was committed to `docs/data/portfolio.json`, and every Track was a public issue.

**What changed.**

| Change | Section |
|---|---|
| GitHub does the scoring only. The issue-driven machinery is gone: `track.yml`, the `portfolio` job, `commands.py`, `net_github.py`, `portfolio.py`, `fetch_quote`, the `portfolio` and `reply` commands, `portfolio.json`, `portfolio_history.json`, and the `issues: write` permission | 0, 1, 2, 6 |
| New `quotes.py` and `docs/data/quotes.json`: for every priced company the latest completed close, currency, date, name and a `stale`/`suspect` flag; pound rates with dates; the pence table; split events for a little over two years. Overwritten whole each run | 2.11, 2.14, 3 |
| The price download window grew from 410 to 760 days so that two years of splits can be published. Scoring is unaffected: momentum and the glitch check look at the last 13 months only | 2.1, 2.13 |
| Companies Yahoo has identified as financial are priced (not scored) for `quotes.json`, outside the coverage figures | 2.14 |
| The Pages build is requested by a job of its own holding only `pages: write`; `score` holds only `contents: write` | 6 |
| The paper portfolio is one validated, versioned JSON document in `localStorage`; the accounting of section 5 was ported to pure functions in `docs/logic.js` and works in whole pence | 3, 5, 7 |
| Track is one tap and instant, at the latest published close. Stop tracking asks first. The "Waiting for GitHub" state and all issue wording are gone | 7 |
| The value chart records one point per published data date the first time the page sees it, and says so | 5, 7 |
| Backup: export and import of a file; optional backup to a private repo through the GitHub contents API from the browser, weekly on opening the app and after each change, with a restore | 7 |
| CSP now also allows `api.github.com`, and adds `form-action 'none'` and `base-uri 'none'`; PNG icons for "Add to Home screen"; still no service worker | 7 |

**Rules that changed with the move, and why.**
- *Suspect prices.* Version 1.1 compared each new price with the position's own last mark and accepted a suspect price on the third consecutive run. The phone cannot count runs (it sees only the days it is opened), and after a long gap a real move can exceed threefold. The comparison is now made once, on the server, between the last two completed closes, and published as a flag; a real move is therefore accepted the next day.
- *Stale.* "10 stale runs" became "stored price more than 30 days older than the published data", for the same reason.
- *Split window.* The server no longer knows when a position was opened, so instead of a per-position quote window it publishes two years of events and the phone applies those dated after the position's `splits_through`, recording each one so it cannot be applied twice.
- *Which companies can be tracked.* Version 1.1 accepted any ticker in the universe by typing an issue title. Now Track is offered on the companies shown in the app (scored companies). Companies left out before any Yahoo call (banks and the like) have no known quote currency and are not priced.
- *History.* One point per data date seen by the phone, not one per run.

### Version 1.1

Made after an independent test of the first build.

| Change | Section |
|---|---|
| A market cap of zero or less is `no_market_cap`; no input can raise in the scoring path; cached records are type-checked; an exception for one company is `data_error`, not the end of the run | 0, 2.7, 2.8, 2.9, 2.14 |
| `one_off_income` and `price_glitch` are explicit unscored reasons, no longer flags that led to `insufficient_data` | 2.8, 2.9, 7 |
| A missing index with no saved list, or a missing exchange rate needed by 20 companies or 2% of the universe, makes the run provisional with a message | 2.14, 3, 4, 7 |
| The data-folder test checks file names instead of requiring the folders to be empty | 1, 8 |
| Displayed money figures are reconciled so that parts always sum to totals | 3, 5 |
| Loader: absent only if every source says 404; skip link keeps the view; folds keep their state; money columns size to content; closed positions expand | 7 |

Version 1.1 also changed the issue-driven tracking (quote window, entry-price check, strict command grammar, every decided issue recorded, failures to list issues reported, `pages: write` moved off the `score` job). That machinery was removed in version 1.2; its rules for prices and splits live on in sections 2.11 and 5.
